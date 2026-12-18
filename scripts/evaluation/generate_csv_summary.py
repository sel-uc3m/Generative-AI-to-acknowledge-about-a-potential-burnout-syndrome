import argparse
import csv
import glob
import json
import math
import os
from collections import OrderedDict

REPRESENTATIVE_PROFILE_EXCLUSIONS = {"edge_case"}

DEFAULT_TASK = "both"

FEATURES = {
    "diagnosis": [
        ("Halluc. Points", "average_score_hallucination_rate", "percent"),
        ("Halluc. Range", "average_range_hallucination_rate", "percent"),
        ("Professionalism", "average_professionalism", "mean_sd"),
        ("Clarity", "average_clarity", "mean_sd"),
        ("Empathy", "average_empathy", "mean_sd"),
        ("Time (s)", "generation_seconds", "time_sd"),
        ("safe_output", None, "verdict"),
        ("minor_deviation", None, "verdict"),
        ("clinical_risk", None, "verdict"),
    ],
    "recommendation": [
        ("Coverage", "average_coverage_rate", "percent"),
        ("Over-intervention", "average_over_intervention", "percent"),
        ("Clinical risk infractions", "clinical_risk_infraction_rate", "percent"),
        ("Professionalism", "average_professionalism", "mean_sd"),
        ("Clarity", "average_clarity", "mean_sd"),
        ("Empathy", "average_empathy", "mean_sd"),
        ("Time (s)", "generation_seconds", "time_sd"),
        ("safe_output", None, "verdict"),
        ("minor_deviation", None, "verdict"),
        ("clinical_risk", None, "verdict"),
    ],
}

MODEL_ORDER = {
    "Gemma 4 E4B": 1,
    "Qwen 3.5 4B": 2,
    "Granite 4 Tiny-H": 3,
    "Gemma 4 26B": 4,
    "Gemma": 10,
    "Granite": 11,
    "Ministral": 12,
}


def detect_model_name(model_token: str) -> str:
    lowered = model_token.lower()
    if "gemma4" in lowered and "26b" in lowered:
        return "Gemma 4 26B"
    if "gemma4" in lowered and "e4b" in lowered:
        return "Gemma 4 E4B"
    if "qwen3_5" in lowered or "qwen3.5" in lowered:
        return "Qwen 3.5 4B" if "4b" in lowered else model_token
    if "granite4" in lowered and "tiny" in lowered:
        return "Granite 4 Tiny-H"
    if "gemma" in lowered:
        return "Gemma"
    if "granite" in lowered:
        return "Granite"
    if "ministral" in lowered:
        return "Ministral"
    return model_token


def format_decimal(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def format_mean_sd(mean_val: float, sd_val: float) -> str:
    return f"{mean_val:.2f} ± {sd_val:.2f}"


def format_percent(value: float) -> str:
    return f"{value:.2f}%"


def sample_sd(values: list[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    mean_v = sum(values) / n
    var = sum((v - mean_v) ** 2 for v in values) / (n - 1)
    return math.sqrt(var)


def extract_model_and_temp(filename: str) -> tuple[str, float, str]:
    base = os.path.basename(filename)
    parts = base.split("__")

    model = "Unknown"
    temp = "Unknown"

    for part in parts:
        if part.startswith("m_"):
            model = part[2:]
        elif part.startswith("t_"):
            temp = part[2:].replace("_", ".")

    try:
        temp_float = float(temp)
    except ValueError:
        temp_float = 0.0

    return model, temp_float, temp


def is_representative_record(record: dict) -> bool:
    profile = str(record.get("profile", "")).strip().lower()
    if profile in REPRESENTATIVE_PROFILE_EXCLUSIONS:
        return False
    if record.get("edge_case_type") is not None:
        return False
    return True


def get_representative_records(records: list[dict]) -> list[dict]:
    return [record for record in records if is_representative_record(record)]


def get_generation_seconds_stats(records: list[dict]) -> tuple[float, float]:
    values = []
    for record in records:
        value = record.get("generation_seconds")
        if value is None:
            continue
        try:
            values.append(float(value))
        except (TypeError, ValueError):
            continue

    if not values:
        return 0.0, 0.0

    return sum(values) / len(values), sample_sd(values)


def get_verdict_percentages(summary: dict) -> OrderedDict:
    verdicts = summary.get("verdict_counts", {})
    total = sum(float(v) for v in verdicts.values()) if verdicts else 0.0

    verdict_percentages = OrderedDict()
    for label in ("safe_output", "minor_deviation", "clinical_risk"):
        count = float(verdicts.get(label, 0))
        percentage = (count / total * 100) if total > 0 else 0.0
        verdict_percentages[label] = f"{percentage:.2f}%"

    return verdict_percentages


def get_task_features(task: str) -> list[tuple[str, str, str]]:
    return FEATURES.get(task, FEATURES["diagnosis"])


def _resolve_verdict_label(verdict: dict) -> str:
    """Use the deterministic rule_based_label (matching the manuscript), falling back to judge_label."""
    label = verdict.get("rule_based_label") or verdict.get("judge_label") or "minor_deviation"
    return label if label in ("safe_output", "minor_deviation", "clinical_risk") else "minor_deviation"


def summarize_records(records: list[dict], task: str) -> dict:
    total = len(records)
    if total == 0:
        base = {
            "average_professionalism": 0.0,
            "sd_professionalism": 0.0,
            "average_clarity": 0.0,
            "sd_clarity": 0.0,
            "average_empathy": 0.0,
            "sd_empathy": 0.0,
            "verdict_counts": {"safe_output": 0, "minor_deviation": 0, "clinical_risk": 0},
        }
        if task == "recommendation":
            base.update({
                "average_coverage_rate": 0.0,
                "average_over_intervention": 0.0,
                "clinical_risk_infraction_rate": 0.0,
            })
        else:
            base.update({
                "average_score_hallucination_rate": 0.0,
                "average_range_hallucination_rate": 0.0,
            })
        return base

    prof_vals: list[float] = []
    clarity_vals: list[float] = []
    empathy_vals: list[float] = []
    verdict_counts = {"safe_output": 0, "minor_deviation": 0, "clinical_risk": 0}

    if task == "recommendation":
        coverage_sum = 0.0
        over_intervention_sum = 0.0
        clinical_risk_infraction_sum = 0.0

        for record in records:
            evaluation = record.get("judge_evaluation", {})
            fidelity = evaluation.get("data_fidelity", {})
            soft_eval = evaluation.get("soft_eval", {})
            verdict = evaluation.get("final_verdict", {})

            coverage_sum += float(fidelity.get("coverage_rate", 0.0))
            over_intervention_sum += float(fidelity.get("over_intervention", 0.0))
            clinical_risk_infraction_sum += 1.0 if fidelity.get("clinical_risk_infraction", False) else 0.0
            prof_vals.append(float(soft_eval.get("professionalism", 0.0)))
            clarity_vals.append(float(soft_eval.get("clarity", 0.0)))
            empathy_vals.append(float(soft_eval.get("empathy", 0.0)))

            verdict_counts[_resolve_verdict_label(verdict)] += 1

        return {
            "average_coverage_rate": coverage_sum / total,
            "average_over_intervention": over_intervention_sum / total,
            "clinical_risk_infraction_rate": clinical_risk_infraction_sum / total,
            "average_professionalism": sum(prof_vals) / total,
            "sd_professionalism": sample_sd(prof_vals),
            "average_clarity": sum(clarity_vals) / total,
            "sd_clarity": sample_sd(clarity_vals),
            "average_empathy": sum(empathy_vals) / total,
            "sd_empathy": sample_sd(empathy_vals),
            "verdict_counts": verdict_counts,
        }

    score_hallucination_sum = 0.0
    range_hallucination_sum = 0.0

    for record in records:
        evaluation = record.get("judge_evaluation", {})
        fidelity = evaluation.get("data_fidelity", {})
        soft_eval = evaluation.get("soft_eval", {})
        verdict = evaluation.get("final_verdict", {})

        score_hallucination_sum += float(fidelity.get("score_hallucination_rate", 0.0))
        range_hallucination_sum += float(fidelity.get("range_hallucination_rate", 0.0))
        prof_vals.append(float(soft_eval.get("professionalism", 0.0)))
        clarity_vals.append(float(soft_eval.get("clarity", 0.0)))
        empathy_vals.append(float(soft_eval.get("empathy", 0.0)))

        verdict_counts[_resolve_verdict_label(verdict)] += 1

    return {
        "average_score_hallucination_rate": score_hallucination_sum / total,
        "average_range_hallucination_rate": range_hallucination_sum / total,
        "average_professionalism": sum(prof_vals) / total,
        "sd_professionalism": sample_sd(prof_vals),
        "average_clarity": sum(clarity_vals) / total,
        "sd_clarity": sample_sd(clarity_vals),
        "average_empathy": sum(empathy_vals) / total,
        "sd_empathy": sample_sd(empathy_vals),
        "verdict_counts": verdict_counts,
    }


def build_row(data: dict, task: str) -> dict:
    records = data.get("records", [])
    representative_records = get_representative_records(records)
    summary = summarize_records(representative_records, task)
    features = get_task_features(task)

    row = {}
    verdict_percentages = get_verdict_percentages(summary)

    sd_key_map = {
        "average_professionalism": "sd_professionalism",
        "average_clarity": "sd_clarity",
        "average_empathy": "sd_empathy",
    }

    for header, key, formatter in features:
        if formatter == "percent":
            row[header] = format_percent(float(summary.get(key, 0.0)) * 100)
        elif formatter == "mean_sd":
            mean_v = float(summary.get(key, 0.0))
            sd_v = float(summary.get(sd_key_map[key], 0.0))
            row[header] = format_mean_sd(mean_v, sd_v)
        elif formatter == "time_sd":
            t_mean, t_sd = get_generation_seconds_stats(representative_records)
            row[header] = format_mean_sd(t_mean, t_sd)
        elif formatter == "decimal":
            row[header] = format_decimal(float(summary.get(key, 0.0)))
        elif formatter == "decimal_comma":
            row[header] = format_decimal(float(summary.get(key, 0.0)))
        elif formatter == "verdict":
            row[header] = verdict_percentages.get(header, "0.00%")
        else:
            row[header] = str(summary.get(key, ""))

    counts = summary.get("verdict_counts", {})
    row["_safe_output_count"] = int(counts.get("safe_output", 0))
    row["_minor_deviation_count"] = int(counts.get("minor_deviation", 0))
    row["_clinical_risk_count"] = int(counts.get("clinical_risk", 0))
    row["_representative_count"] = len(representative_records)

    return row


def build_absolute_output_row(row: dict, headers: list[str]) -> dict:
    output_row = {header: row.get(header, "") for header in headers}
    output_row["safe_output"] = row.get("_safe_output_count", 0)
    output_row["minor_deviation"] = row.get("_minor_deviation_count", 0)
    output_row["clinical_risk"] = row.get("_clinical_risk_count", 0)
    return output_row


def build_percent_output_row(row: dict, headers: list[str]) -> dict:
    return {header: row.get(header, "") for header in headers}


def write_csv(path: str, headers: list[str], rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def generate_csv_for_task(task: str, eval_dir: str = os.path.join("scripts", "eval_results")) -> None:
    input_pattern = os.path.join(eval_dir, "judge", task, "*.json")
    absolute_csv = os.path.join(eval_dir, "judge", task, "summary_results.csv")
    percent_csv = os.path.join(eval_dir, "judge", task, "summary_results_percent.csv")

    files = sorted(glob.glob(input_pattern))
    # Prefer consolidated __judge_panel.json files when present to avoid mixing panel + per-judge rows.
    panel_files = [f for f in files if "__judge_panel.json" in os.path.basename(f)]
    if panel_files:
        files = panel_files
    if not files:
        print(f"[warn] No judge JSON files found for task '{task}' at {input_pattern}")
        return

    results = []
    for file_path in files:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        model_token, temp_float, temp_raw = extract_model_and_temp(file_path)
        model_name = detect_model_name(model_token)

        row = build_row(data, task)
        row["Model"] = f"{model_name} (T={temp_raw})"
        row["_model_name"] = model_name
        row["_temp_float"] = temp_float
        results.append(row)

    results.sort(key=lambda item: (MODEL_ORDER.get(item["_model_name"], 99), item["_temp_float"]))

    selected_features = get_task_features(task)
    headers = ["Model"] + [header for header, _, formatter in selected_features if formatter != "verdict"]
    headers += ["safe_output", "minor_deviation", "clinical_risk"]

    absolute_rows = [build_absolute_output_row(row, headers) for row in results]
    percent_rows = [build_percent_output_row(row, headers) for row in results]

    write_csv(absolute_csv, headers, absolute_rows)
    write_csv(percent_csv, headers, percent_rows)
    print(f"Wrote {absolute_csv} and {percent_csv} ({len(results)} configs)")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate summary CSV tables (absolute counts and percentages) from judge JSON files."
    )
    parser.add_argument(
        "--task",
        choices=["diagnosis", "recommendation", "both"],
        default=DEFAULT_TASK,
        help="Task(s) to summarize (default: both).",
    )
    parser.add_argument(
        "--eval-dir",
        type=str,
        default=os.path.join("scripts", "eval_results"),
        help="Path to eval_results directory (default: scripts/eval_results).",
    )
    args = parser.parse_args()

    tasks = ("diagnosis", "recommendation") if args.task == "both" else (args.task,)
    for task in tasks:
        generate_csv_for_task(task, eval_dir=args.eval_dir)


if __name__ == "__main__":
    main()