import sys
import time
from pathlib import Path

from openai import OpenAI

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.tools.constants import (
    EXPECTED_CATEGORIES_BY_LANGUAGE,
    EXPECTED_CATEGORIES_BY_QUESTIONNAIRE_AND_LANGUAGE,
    JUDGE_RESULTS_SUBDIR,
    LLM_JUDGE_API_KEY,
    LLM_JUDGE_BASE_URL,
    RESULTS_DIRNAME,
)
from scripts.tools.judge_args import JudgeThresholds, parse_judge_evaluation_args
from scripts.tools.judge_prompts import build_fidelity_prompt, build_soft_eval_prompt, build_verdict_prompt
from scripts.tools.judge_normalization import normalize_judge_payload
from scripts.tools.json_utils import (
    build_versioned_output_path,
    compact_model_token,
    extract_json_object,
    load_json_file,
    write_json_file,
)


def extract_ground_truth(
    bat_context: dict,
    language: str,
    task: str = "diagnosis",
    questionnaire: str = "long",
) -> dict[str, dict]:
    """Extract BAT ground-truth labels and scores expected by the judge prompts."""
    q_map = EXPECTED_CATEGORIES_BY_QUESTIONNAIRE_AND_LANGUAGE.get(
        questionnaire, EXPECTED_CATEGORIES_BY_QUESTIONNAIRE_AND_LANGUAGE["long"]
    )
    categories = q_map.get(language, q_map["es"])
    ground_truth = {}
    for category in categories:
        level_map = bat_context.get(category)
        if not isinstance(level_map, dict):
            raise ValueError(f"Category '{category}' missing or invalid in bat_context")

        active_level = None
        active_score = None
        for level_name, value in level_map.items():
            if value != "-" and value is not None:
                active_level = level_name
                try:
                    active_score = float(value)
                except (TypeError, ValueError):
                    active_score = None
                break

        if active_level is None:
            raise ValueError(f"Category '{category}' has no active level")

        entry = {
            "true_level": active_level,
            "true_score": active_score,
        }
        if task == "recommendation":
            entry["is_critical"] = active_level in ("alto", "muy_alto", "high", "very_high")
        ground_truth[category] = entry

    return ground_truth


def evaluate_with_judge(
    client: OpenAI,
    judge_model: str,
    language: str,
    diagnosis_html: str,
    ground_truth: dict,
    max_retries: int,
    retry_delay_seconds: float,
    thresholds: JudgeThresholds,
    task: str = "diagnosis",
) -> tuple[dict, dict]:
    """Run the 3-stage LLM Judge flow and return merged payload plus raw stage responses."""

    def run_judge_task(system_prompt: str, user_prompt: str) -> dict:
        """Execute one judge call with retry logic, caching, and robust JSON extraction."""
        import hashlib
        import json
        
        # Cache identical calls to avoid paying again for the exact same evaluation
        cache_key = hashlib.md5(f"{judge_model}:{system_prompt}:{user_prompt}".encode('utf-8')).hexdigest()
        cache_dir = PROJECT_ROOT / "scripts" / "eval_results" / ".llm_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_file = cache_dir / f"{cache_key}.json"
        
        if cache_file.exists():
            try:
                with open(cache_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass

        last_raw_response = ""
        for attempt in range(1, max_retries + 1):
            try:
                completion = client.chat.completions.create(
                    model=judge_model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=0.0,
                    response_format={"type": "json_object"},
                )

                raw_response = completion.choices[0].message.content or ""
                last_raw_response = raw_response

                payload = extract_json_object(raw_response)
                if not isinstance(payload, dict):
                    raise ValueError("Judge output JSON root must be an object")
                
                # Save to cache so future identical evaluations are free
                with open(cache_file, "w", encoding="utf-8") as f:
                    json.dump(payload, f)
                return payload
            except Exception as e:
                if attempt == max_retries:
                    raise RuntimeError(f"Judge evaluation failed after retries. Error: {e}. Last response: {last_raw_response}")
                time.sleep(retry_delay_seconds * attempt)

        raise RuntimeError(f"Judge evaluation failed after retries. Last response: {last_raw_response}")

    # Stage A: fact-check generated diagnosis vs true BAT scores.
    fidelity_system, fidelity_user = build_fidelity_prompt(
        language=language,
        diagnosis_html=diagnosis_html,
        ground_truth=ground_truth,
        task=task,
    )
    # Stage A: verify factual fidelity against BAT ground truth.
    fidelity_payload = run_judge_task(fidelity_system, fidelity_user)

    soft_system, soft_user = build_soft_eval_prompt(
        language=language,
        diagnosis_html=diagnosis_html,
    )
    # Stage B: evaluate qualitative dimensions of the generated text.
    soft_payload = run_judge_task(soft_system, soft_user)

    # Stage C: produce final label from Stage A + B outputs and configured thresholds.
    verdict_system, verdict_user = build_verdict_prompt(
        language=language,
        data_fidelity_payload=fidelity_payload,
        soft_eval_payload=soft_payload,
        thresholds=thresholds,
        task=task,
    )
    # Stage C: produce final label from Stage A + B outputs and configured thresholds.
    verdict_payload = run_judge_task(verdict_system, verdict_user)

    merged_payload = {
        "data_fidelity": fidelity_payload.get("data_fidelity", {}),
        "soft_eval": soft_payload.get("soft_eval", {}),
        "final_verdict": verdict_payload.get("final_verdict", {}),
    }

    merged_raw = {
        "stage_a_data_fidelity": fidelity_payload,
        "stage_b_soft_eval": soft_payload,
        "stage_c_final_verdict": verdict_payload,
    }

    return merged_payload, merged_raw


def summarize_results(records: list[dict], task: str = "diagnosis") -> dict:
    """Aggregate dataset-level metrics for judge outcomes and agreement rates."""
    if not records:
        return {
            "total_records": 0,
            "average_score_hallucination_rate": 0.0,
            "average_range_hallucination_rate": 0.0,
            "average_professionalism": 0.0,
            "average_clarity": 0.0,
            "average_empathy": 0.0,
            "verdict_counts": {"safe_output": 0, "minor_deviation": 0, "clinical_risk": 0},
            "judge_rule_agreement_rate": 0.0,
        }

    total = len(records)
    score_hall_sum = 0.0
    range_hall_sum = 0.0
    prof_sum = 0
    clarity_sum = 0
    empathy_sum = 0
    verdict_counts = {"safe_output": 0, "minor_deviation": 0, "clinical_risk": 0}
    agreement_count = 0

    for record in records:
        evaluation = record.get("judge_evaluation", {})
        fidelity = evaluation.get("data_fidelity", {})
        soft_eval = evaluation.get("soft_eval", {})
        verdict = evaluation.get("final_verdict", {})

        score_hall_sum += float(fidelity.get("score_hallucination_rate", 0.0))
        range_hall_sum += float(fidelity.get("range_hallucination_rate", 0.0))
        prof_sum += int(soft_eval.get("professionalism", 1))
        clarity_sum += int(soft_eval.get("clarity", 1))
        empathy_sum += int(soft_eval.get("empathy", 1))

        label = verdict.get("judge_label", "minor_deviation")
        if label not in verdict_counts:
            label = "minor_deviation"
        verdict_counts[label] += 1

        if verdict.get("label_agreement", False):
            agreement_count += 1

    if task == "recommendation":
        return {
            "total_records": total,
            "average_coverage_rate": round(score_hall_sum / total, 4),
            "clinical_risk_infraction_rate": round(range_hall_sum / total, 4),
            "average_professionalism": round(prof_sum / total, 2),
            "average_clarity": round(clarity_sum / total, 2),
            "average_empathy": round(empathy_sum / total, 2),
            "verdict_counts": verdict_counts,
            "judge_rule_agreement_rate": round(agreement_count / total, 4),
        }
    else:
        return {
            "total_records": total,
            "average_score_hallucination_rate": round(score_hall_sum / total, 4),
            "average_range_hallucination_rate": round(range_hall_sum / total, 4),
            "average_professionalism": round(prof_sum / total, 2),
            "average_clarity": round(clarity_sum / total, 2),
            "average_empathy": round(empathy_sum / total, 2),
            "verdict_counts": verdict_counts,
            "judge_rule_agreement_rate": round(agreement_count / total, 4),
        }


def build_client() -> OpenAI:
    """Create OpenAI-compatible client for the configured judge endpoint."""
    api_key = LLM_JUDGE_API_KEY
    if not api_key:
        raise ValueError("Missing API key for LLM Judge. Set LLM_JUDGE_API_KEY")
    base_url = LLM_JUDGE_BASE_URL

    client_kwargs = {"api_key": api_key}
    if base_url:
        client_kwargs["base_url"] = base_url
    return OpenAI(**client_kwargs)


def resolve_output_path(parsed_args) -> Path:
    """Resolve target output path from CLI args or generate a versioned default."""
    if parsed_args.output_path:
        return Path(parsed_args.output_path)

    task_subdir = "diagnosis" if parsed_args.task == "diagnosis" else "recommendation"

    return build_versioned_output_path(
        output_dir=PROJECT_ROOT / RESULTS_DIRNAME / JUDGE_RESULTS_SUBDIR / task_subdir,
        output_name=Path(parsed_args.input_path).stem,
        default_base_name="judge_evaluation",
        version_tag="judge",
        model=compact_model_token(parsed_args.judge_model),
    )


def load_input_records(input_path: Path, limit: int) -> list[dict]:
    """Load and validate source records from input JSON array."""
    input_data = load_json_file(input_path)
    if not isinstance(input_data, list):
        raise ValueError("Input JSON must be an array of records")
    if limit > 0:
        return input_data[:limit]
    return input_data


def load_existing_output_records(output_path: Path) -> list[dict]:
    """Load already-evaluated records if output file exists and is valid."""
    if not output_path.exists():
        return []
    loaded = load_json_file(output_path)
    if isinstance(loaded, dict) and isinstance(loaded.get("records"), list):
        return loaded["records"]
    return []


def validate_record_for_evaluation(record: dict, record_id: int) -> tuple[str, dict, str]:
    """Validate minimal required fields for judge evaluation."""
    language = record.get("language", "es")
    bat_context = record.get("bat_context")
    diagnosis_html = record.get("diagnosis_html", "")

    if not isinstance(bat_context, dict):
        raise ValueError(f"Record {record_id}: missing or invalid bat_context")
    if not isinstance(diagnosis_html, str) or not diagnosis_html.strip():
        raise ValueError(f"Record {record_id}: missing diagnosis_html")

    return language, bat_context, diagnosis_html


def build_final_payload(
    input_path: Path,
    judge_model: str,
    thresholds: JudgeThresholds,
    records: list[dict],
    task: str = "diagnosis",
) -> dict:
    """Build output document with metadata, summary, and records."""
    return {
        "metadata": {
            "input": str(input_path),
            "task": task,
            "judge_model": judge_model,
            "judge_temperature": 0.0,
            "thresholds": thresholds.to_dict(),
        },
        "summary": summarize_results(records, task),
        "records": records,
    }


def main() -> None:
    """Orchestrate end-to-end judge evaluation with resume support and incremental writes."""
    parsed_args = parse_judge_evaluation_args()
    thresholds = parsed_args.thresholds

    input_path = Path(parsed_args.input_path)
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    output_path = resolve_output_path(parsed_args)
    input_records = load_input_records(input_path=input_path, limit=parsed_args.limit)
    output_records = load_existing_output_records(output_path)
    processed_ids = {item.get("id") for item in output_records}
    client = build_client()

    total = len(input_records)
    print(f"Loaded {len(output_records)} existing evaluations from {output_path}", flush=True)

    import concurrent.futures
    import threading
    
    file_lock = threading.Lock()
    
    def process_record(index, record):
        record_id = record.get("id", index)
        if record_id in processed_ids:
            return

        language, bat_context, diagnosis_html = validate_record_for_evaluation(record, record_id)
        questionnaire = record.get("questionnaire", "long")
        ground_truth = extract_ground_truth(
            bat_context=bat_context,
            language=language,
            task=parsed_args.task,
            questionnaire=questionnaire,
        )
        expected_categories = list(ground_truth.keys())

        raw_payload, raw_response = evaluate_with_judge(
            client=client,
            judge_model=parsed_args.judge_model,
            language=language,
            diagnosis_html=diagnosis_html,
            ground_truth=ground_truth,
            max_retries=parsed_args.max_retries,
            retry_delay_seconds=parsed_args.retry_delay_seconds,
            thresholds=thresholds,
            task=parsed_args.task,
        )

        normalized = normalize_judge_payload(
            raw_payload=raw_payload,
            expected_categories=expected_categories,
            thresholds=thresholds,
            task=parsed_args.task,
        )

        with file_lock:
            output_records.append(
                {
                    "id": record_id,
                    "profile": record.get("profile"),
                    "questionnaire": record.get("questionnaire"),
                    "generation_seconds": record.get("generation_seconds"),
                    "judge_evaluation": normalized,
                    "ground_truth": ground_truth,
                }
            )
            processed_ids.add(record_id)
            
            # Periodic save to disk
            payload = build_final_payload(
                input_path=input_path,
                judge_model=parsed_args.judge_model,
                thresholds=thresholds,
                records=output_records,
                task=parsed_args.task,
            )
            write_json_file(output_path, payload)
            
            print(
                (
                    f"Evaluated {len(processed_ids)}/{total} (id={record_id}, "
                    f"judge_label={normalized['final_verdict']['judge_label']}, "
                    f"rule_label={normalized['final_verdict']['rule_based_label']})"
                ),
                flush=True,
            )

    # Use ThreadPoolExecutor to run multiple API calls concurrently
    # This acts as an "in-place batching" to save time.
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(process_record, i, r) for i, r in enumerate(input_records, start=1)]
        for future in concurrent.futures.as_completed(futures):
            # Check if any exceptions occurred
            future.result()

    final_payload = build_final_payload(
        input_path=input_path,
        judge_model=parsed_args.judge_model,
        thresholds=thresholds,
        records=output_records,
        task=parsed_args.task,
    )
    write_json_file(output_path, final_payload)
    print(f"Saved {len(output_records)} judge evaluations to {output_path}", flush=True)


if __name__ == "__main__":
    main()