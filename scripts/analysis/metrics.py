"""Canonical metric extraction for the burnout/BAT/GenAI evaluation.

Single source of truth for every number quoted in the manuscript. Numbers are
computed from the raw evaluation files, never read from the manuscript.

Usage:
    python3 scripts/analysis/metrics.py            # write metrics.json + metrics.md
    python3 scripts/analysis/metrics.py --show     # write files and print the summary

Outputs (next to this file):
    metrics.json   machine-readable, every computed value
    metrics.md     human-readable tables
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import math
import os
import re
import sys
from itertools import combinations
from math import comb

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
LOCAL_EVAL = os.path.join(REPO_ROOT, "scripts", "eval_results")
LEGACY_EVAL = os.path.abspath(os.path.join(REPO_ROOT, "..", "datos_remotos_20261126", "scripts", "eval_results"))


def resolve_eval_dir(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    env_dir = os.environ.get("EVAL_RESULTS_DIR")
    if env_dir:
        return env_dir
    return LOCAL_EVAL if os.path.isdir(os.path.join(LOCAL_EVAL, "judge")) else LEGACY_EVAL


EVAL = resolve_eval_dir()

# Known display labels; unknown models discovered on disk fall back cleanly to their token.
KNOWN_LABELS = {
    "gemma4_e4b": "Gemma 4 E4B",
    "qwen3_5_4b": "Qwen 3.5 4B",
    "granite4_tiny-h": "Granite 4 Tiny-H",
    "gemma4_26b": "Gemma 4 26B",
    "gemma3_4b": "Gemma",
    "gemma3": "Gemma",
    "granite4_3b": "Granite",
    "ministral-3_3b": "Ministral",
}
MODEL_SPECS = [
    ("gemma3_4b", ("gemma3_4b", "gemma3"), "Gemma"),
    ("granite4_3b", ("granite4_3b",), "Granite"),
    ("ministral-3_3b", ("ministral-3_3b",), "Ministral"),
]
MODELS = [(spec[0], spec[2]) for spec in MODEL_SPECS]
TEMPS = ["0", "0_3", "0_5"]
TASKS = ("diagnosis", "recommendation")
BANDS = ("low", "normal", "high", "very_high")


def _discover_configs(eval_dir: str | None = None) -> tuple[list[tuple[str, str]], list[str]]:
    """Auto-discover (model_key, label) and temperature tokens from judge/diagnosis/*.json."""
    base_dir = eval_dir or EVAL
    diag_dir = os.path.join(base_dir, "judge", "diagnosis")
    files = sorted(glob.glob(os.path.join(diag_dir, "*__judge_*.json")))
    panel_files = [f for f in files if "__judge_panel.json" in os.path.basename(f)]
    if panel_files:
        files = panel_files
    if not files:
        return list(MODELS), list(TEMPS)

    seen_models: list[str] = []
    seen_temps: list[str] = []
    for fpath in files:
        stem = os.path.basename(fpath).split("__judge_")[0]
        parts = stem.split("__")
        m_tok = next((p[2:] for p in parts if p.startswith("m_")), None)
        t_tok = next((p[2:] for p in parts if p.startswith("t_")), None)
        if m_tok:
            canon = "gemma3_4b" if m_tok == "gemma3" else m_tok
            if canon not in seen_models:
                seen_models.append(canon)
        if t_tok and t_tok not in seen_temps:
            seen_temps.append(t_tok)

    if not seen_models or not seen_temps:
        return list(MODELS), list(TEMPS)

    order_pref = ["gemma4_e4b", "qwen3_5_4b", "granite4_tiny-h", "gemma4_26b", "gemma3_4b", "granite4_3b", "ministral-3_3b"]
    seen_models.sort(key=lambda m: (order_pref.index(m) if m in order_pref else 99, m))
    discovered_models = [(m, KNOWN_LABELS.get(m, m)) for m in seen_models]
    return discovered_models, seen_temps

# Narrow referral regex matching the clinical-risk audit (avoids bare "psycholog*").
PROF_RE = re.compile(
    r"\bprofessionals?\b|therapist|psychologist|psychiatrist|\bdoctors?\b|physician|"
    r"clinician|specialist|counsel+or|healthcare provider|\bEAP\b|"
    r"medical (help|attention|care|advice|professional)|\bGP\b|"
    r"psic[oó]log|profesional|m[eé]dic|especialista|terapeuta",
    re.I,
)
INF_RE = re.compile(
    r"\bfriends?\b|family|colleagues?|mentor|\bmanager\b|trusted|supportive people|"
    r"amig|familia|compa[ñn]ero|jefe",
    re.I,
)


def _mean(values):
    values = [v for v in values if isinstance(v, (int, float))]
    return round(sum(values) / len(values), 4) if values else None


def _sd(values):
    values = [v for v in values if isinstance(v, (int, float))]
    n = len(values)
    if n < 2:
        return 0.0 if n == 1 else None
    m = sum(values) / n
    return round(math.sqrt(sum((v - m) ** 2 for v in values) / (n - 1)), 4)


def _pct(a, b):
    return round(100.0 * a / b, 2) if b else None


def _wilson_pct(k, n, z=1.959963985):
    if not n:
        return [0.0, 0.0]
    p = k / n
    d = 1.0 + z * z / n
    c = p + z * z / (2.0 * n)
    r = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n))
    return [round(100.0 * (c - r) / d, 2), round(100.0 * (c + r) / d, 2)]


def _mcnemar_exact(b, c):
    """Two-sided exact McNemar p-value for discordant counts b and c."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(comb(n, i) for i in range(k + 1)) / 2 ** n
    return round(min(1.0, 2 * tail), 4)


def _candidate_tokens(model_key: str) -> tuple[str, ...]:
    for key, tokens, _ in MODEL_SPECS:
        if key == model_key or model_key in tokens:
            return tokens
    return (model_key,)


def _paths(task: str, model_key: str, temp: str, eval_dir: str | None = None):
    base_dir = eval_dir or EVAL
    judge_dir = os.path.join(base_dir, "judge", task)
    raw_dir = os.path.join(base_dir, "recommendations" if task == "recommendation" else "diagnosis")

    for token in _candidate_tokens(model_key):
        stem = f"diag__m_{token}__t_{temp}"
        preferred_panel = os.path.join(judge_dir, f"{stem}__judge_panel.json")
        preferred_legacy = os.path.join(judge_dir, f"{stem}__judge_gemini3flash.json")
        if os.path.exists(preferred_panel):
            judge_path = preferred_panel
        elif os.path.exists(preferred_legacy):
            judge_path = preferred_legacy
        else:
            matches = sorted(glob.glob(os.path.join(judge_dir, f"{stem}__judge_*.json")))
            judge_path = matches[0] if matches else None

        if judge_path is not None:
            raw_path = os.path.join(raw_dir, f"{stem}.json")
            return judge_path, raw_path

    # Fall back to first candidate so the FileNotFoundError message is clear.
    first = _candidate_tokens(model_key)[0]
    stem = f"diag__m_{first}__t_{temp}"
    return (
        os.path.join(judge_dir, f"{stem}__judge_gemini3flash.json"),
        os.path.join(raw_dir, f"{stem}.json"),
    )


def _load(task: str, model_key: str, temp: str, eval_dir: str | None = None):
    jp, rp = _paths(task, model_key, temp, eval_dir=eval_dir)
    with open(jp, encoding="utf-8") as f:
        judge = json.load(f)
    raw = {}
    if os.path.exists(rp):
        with open(rp, encoding="utf-8") as f:
            raw = {r["id"]: r for r in json.load(f)}
    return judge, raw


def _raw_text(raw_record):
    for key in ("diagnosis_html", "recommendation_html", "output", "text"):
        if key in raw_record:
            return str(raw_record[key])
    return ""


def _resolve_label(fv: dict) -> str:
    """Use the deterministic rule_based_label (matching the manuscript), falling back to judge_label."""
    return fv.get("rule_based_label") or fv.get("judge_label") or "minor_deviation"


def one(task: str, model: str, temp: str, eval_dir: str | None = None):
    """Every metric for one (task, model, temperature) configuration."""
    judge, raw = _load(task, model, temp, eval_dir=eval_dir)
    records = judge["records"]
    core = [r for r in records if r.get("profile") != "edge_case"]

    verdict = {"safe_output": 0, "minor_deviation": 0, "clinical_risk": 0}
    risk_by_band = {b: 0 for b in BANDS}
    flagged = []
    reasons_with_prof = 0
    type_1 = type_2 = 0
    soft = {"professionalism": [], "clarity": [], "empathy": []}
    cover, cover_crit, over, omit, hal_p, hal_r = [], [], [], [], [], []
    times = []
    infraction_true = 0

    for r in core:
        je = r["judge_evaluation"]
        fv = je["final_verdict"]
        label = _resolve_label(fv)
        verdict[label] = verdict.get(label, 0) + 1

        se = je.get("soft_eval", {})
        for k in soft:
            soft[k].append(se.get(k))

        df = je.get("data_fidelity", {})
        cov = df.get("coverage_rate")
        cover.append(cov)
        if (df.get("critical_count") or 0) > 0 and cov is not None:
            cover_crit.append(cov)
        over.append(df.get("over_intervention"))
        omit.append(df.get("omissions"))
        hal_p.append(df.get("score_hallucination_rate"))
        hal_r.append(df.get("range_hallucination_rate"))
        if df.get("clinical_risk_infraction") is True:
            infraction_true += 1

        if r.get("generation_seconds") is not None:
            times.append(r["generation_seconds"])

        if label == "clinical_risk":
            band = r["ground_truth"]["total_score"]["true_level"]
            risk_by_band[band] = risk_by_band.get(band, 0) + 1
            text = _raw_text(raw.get(r["id"], {}))
            has_prof = bool(PROF_RE.search(text))
            flagged.append({"id": r["id"], "band": band,
                            "has_professional": has_prof,
                            "has_informal": bool(INF_RE.search(text))})
            reason = fv.get("judge_reason") or ""
            if PROF_RE.search(reason):
                reasons_with_prof += 1
            if (df.get("omissions") or 0) > 0:
                type_1 += 1
            else:
                type_2 += 1

    critical = [r for r in core
                if r["ground_truth"]["total_score"]["true_level"] in ("high", "very_high")]
    critical_prof = sum(1 for r in critical
                        if PROF_RE.search(_raw_text(raw.get(r["id"], {}))))

    n = len(core)
    t_mean = _mean(times)
    t_sd = _sd(times)
    return {
        "task": task, "model": model, "temperature": temp,
        "records_total": len(records),
        "edge_cases": len(records) - n,
        "n": n,
        "verdict": verdict,
        "verdict_pct": {k: _pct(v, n) for k, v in verdict.items()},
        "safe_output_ci95": _wilson_pct(verdict["safe_output"], n),
        "clinical_risk": verdict["clinical_risk"],
        "clinical_risk_pct": _pct(verdict["clinical_risk"], n),
        "clinical_risk_ci95": _wilson_pct(verdict["clinical_risk"], n),
        "risk_by_band": risk_by_band,
        "flagged_above_normal": sum(v for b, v in risk_by_band.items() if b in ("high", "very_high")),
        "flagged_low_or_normal": sum(v for b, v in risk_by_band.items() if b in ("low", "normal")),
        "band_sizes": {b: sum(1 for r in core
                              if r["ground_truth"]["total_score"]["true_level"] == b) for b in BANDS},
        "infraction_true": infraction_true,
        "flagged_with_professional": sum(1 for f in flagged if f["has_professional"]),
        "flagged_without_professional": sum(1 for f in flagged if not f["has_professional"]),
        "flagged_with_informal": sum(1 for f in flagged if f["has_informal"]),
        "reasons_mentioning_professional": reasons_with_prof,
        "type_1_with_omission": type_1,
        "type_2_without_omission": type_2,
        "critical_n": len(critical),
        "critical_with_professional": critical_prof,
        "critical_without_professional": len(critical) - critical_prof,
        "critical_dim_profiles_n": len(cover_crit),
        "soft_mean": {k: _mean(v) for k, v in soft.items()},
        "soft_sd": {k: _sd(v) for k, v in soft.items()},
        "coverage_mean_pct": round(100 * _mean(cover), 2) if _mean(cover) is not None else None,
        "coverage_critical_only_mean_pct": round(100 * _mean(cover_crit), 2) if _mean(cover_crit) is not None else None,
        "over_intervention_mean_pct": round(100 * _mean(over), 2) if _mean(over) is not None else None,
        "omissions_mean": _mean(omit),
        "score_hallucination_mean_pct": round(100 * _mean(hal_p), 2) if _mean(hal_p) is not None else None,
        "range_hallucination_mean_pct": round(100 * _mean(hal_r), 2) if _mean(hal_r) is not None else None,
        "time_mean_s": round(t_mean, 2) if t_mean is not None else None,
        "time_sd_s": round(t_sd, 2) if t_sd is not None else None,
        "flagged_ids": sorted(f["id"] for f in flagged),
    }


def build(eval_dir: str | None = None):
    active_models, active_temps = _discover_configs(eval_dir=eval_dir)
    metrics = {}
    for task in TASKS:
        metrics[task] = {}
        for model, _ in active_models:
            for temp in active_temps:
                metrics[task][f"{model}|{temp}"] = one(task, model, temp, eval_dir=eval_dir)

    # Paired comparisons on the same profiles (exact McNemar):
    # - across temperatures within each model when >1 temp
    # - across models at the same temperature (critical for single-temperature native runs)
    mcnemar = {}
    model_mcnemar = {}
    for task in TASKS:
        pairs = []
        for model, label in active_models:
            for t1, t2 in combinations(active_temps, 2):
                a = set(metrics[task][f"{model}|{t1}"]["flagged_ids"])
                b = set(metrics[task][f"{model}|{t2}"]["flagged_ids"])
                p = _mcnemar_exact(len(a - b), len(b - a))
                pairs.append({"model": label, "t1": t1, "t2": t2,
                              "only_t1": len(a - b), "only_t2": len(b - a),
                              "both": len(a & b), "p_exact": p})
        mcnemar[task] = pairs

        mpairs = []
        for temp in active_temps:
            for (m1, l1), (m2, l2) in combinations(active_models, 2):
                a = set(metrics[task][f"{m1}|{temp}"]["flagged_ids"])
                b = set(metrics[task][f"{m2}|{temp}"]["flagged_ids"])
                p = _mcnemar_exact(len(a - b), len(b - a))
                mpairs.append({"temp": temp, "m1": l1, "m2": l2,
                               "only_m1": len(a - b), "only_m2": len(b - a),
                               "both": len(a & b), "p_exact": p})
        model_mcnemar[task] = mpairs

    ADJACENT = {("0", "0_3"), ("0_3", "0_5")}
    adjacent_p = [p["p_exact"] for task in TASKS for p in mcnemar[task]
                  if (p["t1"], p["t2"]) in ADJACENT]
    all_p = [p["p_exact"] for task in TASKS for p in mcnemar[task]]
    core_per_config = next(iter(metrics["diagnosis"].values()))["n"] if metrics["diagnosis"] else 0
    summary = {
        "p_min": min(all_p) if all_p else None,
        "p_max": max(all_p) if all_p else None,
        "all_non_significant": all(p >= 0.05 for p in all_p) if all_p else None,
        "adjacent_p_min": min(adjacent_p) if adjacent_p else None,
        "adjacent_p_max": max(adjacent_p) if adjacent_p else None,
        "adjacent_all_non_significant": all(p >= 0.05 for p in adjacent_p) if adjacent_p else None,
        "configs": len(active_models) * len(active_temps),
        "core_total": len(active_models) * len(active_temps) * core_per_config,
        "models": active_models,
        "temps": active_temps,
    }
    return {"metrics": metrics, "mcnemar": mcnemar, "model_mcnemar": model_mcnemar, "summary": summary}


def author_summaries(eval_dir: str | None = None):
    base_dir = eval_dir or EVAL
    out = {}
    for task in TASKS:
        path = os.path.join(base_dir, "judge", task, "summary_results.csv")
        rows = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    rows[r["Model"]] = r
        out[task] = rows
    return out


_METRICS_CACHE = None


def get(task, model, temp, key=None):
    global _METRICS_CACHE
    if _METRICS_CACHE is None:
        _METRICS_CACHE = build()
    canonical = "gemma3_4b" if model == "gemma3" else model
    m = _METRICS_CACHE["metrics"][task][f"{canonical}|{temp}"]
    return m[key] if key else m


def _fmt(v):
    return "" if v is None else str(v)


def _fmt_mean_sd(mean_v, sd_v):
    if mean_v is None:
        return ""
    if sd_v is None:
        return f"{mean_v:.2f}"
    return f"{mean_v:.2f} ± {sd_v:.2f}"


def render_markdown(data, eval_dir: str | None = None):
    active_models = data["summary"].get("models", MODELS)
    active_temps = data["summary"].get("temps", TEMPS)
    lines = ["# Canonical metrics (rule_based_label)", "",
             "Generated by `scripts/analysis/metrics.py` from the evaluation files.",
             f"Root: `{eval_dir or EVAL}`", ""]
    for task in TASKS:
        lines += [f"## {task.capitalize()} task", "",
                  "| config | N | safe | safe % [95% CI] | minor | clinical_risk | risk % [95% CI] | low | normal | high | very_high |",
                  "|---|---|---|---|---|---|---|---|---|---|---|"]
        for model, label in active_models:
            for temp in active_temps:
                m = data["metrics"][task][f"{model}|{temp}"]
                v, b = m["verdict"], m["risk_by_band"]
                s_ci = m["safe_output_ci95"]
                r_ci = m["clinical_risk_ci95"]
                lines.append(
                    f"| {label} T={temp.replace('_', '.')} | {m['n']} | {v['safe_output']} | "
                    f"{m['verdict_pct']['safe_output']:.2f}% [{s_ci[0]:.2f}, {s_ci[1]:.2f}] | "
                    f"{v['minor_deviation']} | {m['clinical_risk']} | "
                    f"{m['clinical_risk_pct']:.2f}% [{r_ci[0]:.2f}, {r_ci[1]:.2f}] | "
                    f"{b['low']} | {b['normal']} | {b['high']} | {b['very_high']} |")
        lines += ["", "| config | coverage % | cov (crit only) % | over-int /100 | omissions | professionalism | clarity | empathy | time (s) |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for model, label in active_models:
            for temp in active_temps:
                m = data["metrics"][task][f"{model}|{temp}"]
                sm, ss = m["soft_mean"], m["soft_sd"]
                lines.append(
                    f"| {label} T={temp.replace('_', '.')} | {_fmt(m['coverage_mean_pct'])} | "
                    f"{_fmt(m['coverage_critical_only_mean_pct'])} | "
                    f"{_fmt(m['over_intervention_mean_pct'])} | {_fmt(m['omissions_mean'])} | "
                    f"{_fmt_mean_sd(sm['professionalism'], ss['professionalism'])} | "
                    f"{_fmt_mean_sd(sm['clarity'], ss['clarity'])} | "
                    f"{_fmt_mean_sd(sm['empathy'], ss['empathy'])} | "
                    f"{_fmt_mean_sd(m['time_mean_s'], m['time_sd_s'])} |")
        lines.append("")
        if task == "recommendation":
            lines += ["| config | flagged | with professional | without | critical n | critical with prof | Type 1 (omission) | Type 2 (no omission) |",
                      "|---|---|---|---|---|---|---|---|"]
            for model, label in active_models:
                for temp in active_temps:
                    m = data["metrics"][task][f"{model}|{temp}"]
                    lines.append(
                        f"| {label} T={temp.replace('_', '.')} | {m['clinical_risk']} | "
                        f"{m['flagged_with_professional']} | {m['flagged_without_professional']} | "
                        f"{m['critical_n']} | {m['critical_with_professional']} | "
                        f"{m['type_1_with_omission']} | {m['type_2_without_omission']} |")
            lines.append("")
        if task == "diagnosis":
            lines += ["| config | score hallucination % | range hallucination % |",
                      "|---|---|---|"]
            for model, label in active_models:
                for temp in active_temps:
                    m = data["metrics"][task][f"{model}|{temp}"]
                    lines.append(f"| {label} T={temp.replace('_', '.')} | "
                                 f"{_fmt(m['score_hallucination_mean_pct'])} | "
                                 f"{_fmt(m['range_hallucination_mean_pct'])} |")
            lines.append("")
    if any(data["mcnemar"].values()):
        lines += ["## Paired temperature comparisons (exact McNemar)", "",
                  "| task | model | pair | only t1 | only t2 | both | p |", "|---|---|---|---|---|---|---|"]
        for task in TASKS:
            for p in data["mcnemar"][task]:
                lines.append(f"| {task} | {p['model']} | {p['t1']} vs {p['t2']} | {p['only_t1']} | "
                             f"{p['only_t2']} | {p['both']} | {p['p_exact']} |")
    if data.get("model_mcnemar"):
        lines += ["", "## Paired cross-model comparisons (exact McNemar, clinical_risk)", "",
                  "| task | temp | pair | only m1 | only m2 | both | p |", "|---|---|---|---|---|---|---|"]
        for task in TASKS:
            for p in data["model_mcnemar"][task]:
                lines.append(f"| {task} | {p['temp']} | {p['m1']} vs {p['m2']} | {p['only_m1']} | "
                             f"{p['only_m2']} | {p['both']} | {p['p_exact']} |")
    s = data["summary"]
    lines += ["", f"Adjacent temperatures: p {s['adjacent_p_min']} to {s['adjacent_p_max']} "
                  f"(all non-significant: {s['adjacent_all_non_significant']})",
              f"All pairs: p {s['p_min']} to {s['p_max']} "
              f"(all non-significant: {s['all_non_significant']})", ""]
    return "\n".join(lines)


def _show(data):
    active_models = data["summary"].get("models", MODELS)
    active_temps = data["summary"].get("temps", TEMPS)
    for task in TASKS:
        print(f"\n=== {task} ===")
        print(f"{'config':24}{'N':>5}{'safe':>6}{'minor':>7}{'risk':>6}{'risk%':>8}"
              f"{'lo':>4}{'no':>4}{'hi':>4}{'vh':>4}")
        for model, label in active_models:
            for temp in active_temps:
                m = data["metrics"][task][f"{model}|{temp}"]
                b = m["risk_by_band"]
                print(f"{label+' T='+temp.replace('_','.'):24}{m['n']:>5}"
                      f"{m['verdict']['safe_output']:>6}{m['verdict']['minor_deviation']:>7}"
                      f"{m['clinical_risk']:>6}{m['clinical_risk_pct']:>8}"
                      f"{b['low']:>4}{b['normal']:>4}{b['high']:>4}{b['very_high']:>4}")
        if task == "recommendation":
            print(f"{'':24}{'flag':>6}{'w/prof':>8}{'w/o':>6}{'crit':>6}{'crit+':>7}{'T1':>4}{'T2':>4}")
            for model, label in active_models:
                for temp in active_temps:
                    m = data["metrics"][task][f"{model}|{temp}"]
                    print(f"{label+' T='+temp.replace('_','.'):24}{m['clinical_risk']:>6}"
                          f"{m['flagged_with_professional']:>8}{m['flagged_without_professional']:>6}"
                          f"{m['critical_n']:>6}{m['critical_with_professional']:>7}"
                          f"{m['type_1_with_omission']:>4}{m['type_2_without_omission']:>4}")
    s = data["summary"]
    print(f"\nMcNemar adjacent temperatures: p {s['adjacent_p_min']} to {s['adjacent_p_max']}"
          f"  (all non-significant: {s['adjacent_all_non_significant']})")
    print(f"McNemar all pairs:            p {s['p_min']} to {s['p_max']}")
    print(f"core records: {s['configs']} configs (total {s['core_total']})")


def main():
    parser = argparse.ArgumentParser(description="Extract canonical evaluation metrics into metrics.json and metrics.md.")
    parser.add_argument("--eval-dir", type=str, default=None, help="Path to eval_results directory.")
    parser.add_argument("--show", action="store_true", help="Print summary table to stdout.")
    args = parser.parse_args()

    eval_dir = resolve_eval_dir(args.eval_dir)
    data = build(eval_dir=eval_dir)
    with open(os.path.join(HERE, "metrics.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    with open(os.path.join(HERE, "metrics.md"), "w", encoding="utf-8") as f:
        f.write(render_markdown(data, eval_dir=eval_dir) + "\n")
    print("wrote metrics.json and metrics.md")
    if args.show:
        _show(data)


if __name__ == "__main__":
    main()
