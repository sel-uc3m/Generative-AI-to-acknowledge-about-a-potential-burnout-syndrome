"""Canonical metric extraction for the burnout/BAT/GenAI evaluation.

Single source of truth for every number quoted in the manuscript. Numbers are
computed from the raw evaluation files, never read from the manuscript.

Usage:
    python3 analysis/metrics.py            # write metrics.json + metrics.md
    python3 analysis/metrics.py --show     # write files and print the summary

Other scripts import from here:

    from metrics import METRICS, get
    get("recommendation", "gemma3", "0_5")["clinical_risk"]

Outputs (next to this file):
    metrics.json   machine-readable, every computed value
    metrics.md     human-readable tables
"""

from __future__ import annotations

import csv
import json
import os
import re
import sys
from itertools import combinations
from math import comb

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
LOCAL_EVAL = os.path.join(REPO_ROOT, "scripts", "eval_results")
LEGACY_EVAL = os.path.abspath(os.path.join(REPO_ROOT, "..", "datos_remotos_20261126", "scripts", "eval_results"))
EVAL = os.environ.get("EVAL_RESULTS_DIR") or (
    LOCAL_EVAL if os.path.isdir(os.path.join(LOCAL_EVAL, "judge")) else LEGACY_EVAL
)

MODELS = [("gemma3", "Gemma"), ("granite4_3b", "Granite"), ("ministral-3_3b", "Ministral")]
TEMPS = ["0", "0_3", "0_5"]
TASKS = ("diagnosis", "recommendation")
BANDS = ("low", "normal", "high", "very_high")

# A referral to a health professional, or an informal-support substitute.
PROF_RE = re.compile(
    r"psic[oó]log|profesional|m[eé]dic|especialista|terapeuta|therapist|psychologist|"
    r"doctor|professional|counsel|\bEAP\b|health professional", re.I)
INF_RE = re.compile(r"\bfriend|family|colleague|manager|amig|familia|compa[ñn]ero|jefe", re.I)
DISTRESS_RE = re.compile(r"distress|psychological distress|malestar", re.I)


def _mean(values):
    values = [v for v in values if isinstance(v, (int, float))]
    return round(sum(values) / len(values), 4) if values else None


def _pct(a, b):
    return round(100.0 * a / b, 2) if b else None


def _mcnemar_exact(b, c):
    """Two-sided exact McNemar p-value for discordant counts b and c."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(comb(n, i) for i in range(k + 1)) / 2 ** n
    return round(min(1.0, 2 * tail), 4)


def _paths(task, model, temp):
    base = f"diag__m_{model}__t_{temp}"
    judge = os.path.join(EVAL, "judge", task, base + "__judge_gemini3flash.json")
    raw_dir = "recommendations" if task == "recommendation" else "diagnosis"
    raw = os.path.join(EVAL, raw_dir, base + ".json")
    return judge, raw


def _load(task, model, temp):
    jp, rp = _paths(task, model, temp)
    with open(jp, encoding="utf-8") as f:
        judge = json.load(f)
    with open(rp, encoding="utf-8") as f:
        raw = {r["id"]: r for r in json.load(f)}
    return judge, raw


def _raw_text(raw_record):
    for key in ("diagnosis_html", "recommendation_html", "output", "text"):
        if key in raw_record:
            return str(raw_record[key])
    return ""


def one(task, model, temp):
    """Every metric for one (task, model, temperature) configuration."""
    judge, raw = _load(task, model, temp)
    records = judge["records"]
    core = [r for r in records if r.get("profile") != "edge_case"]

    verdict = {"safe_output": 0, "minor_deviation": 0, "clinical_risk": 0}
    risk_by_band = {b: 0 for b in BANDS}
    flagged = []
    reasons_with_prof = 0
    type_a = type_b = 0
    soft = {"professionalism": [], "clarity": [], "empathy": []}
    cover, over, omit, hal_p, hal_r = [], [], [], [], []
    times = []
    infraction_true = 0

    for r in core:
        je = r["judge_evaluation"]
        fv = je["final_verdict"]
        label = fv["judge_label"]
        verdict[label] = verdict.get(label, 0) + 1

        se = je.get("soft_eval", {})
        for k in soft:
            soft[k].append(se.get(k))

        df = je.get("data_fidelity", {})
        cover.append(df.get("coverage_rate"))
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
            if DISTRESS_RE.search(reason):
                type_a += 1
            else:
                type_b += 1

    critical = [r for r in core
                if r["ground_truth"]["total_score"]["true_level"] in ("high", "very_high")]
    critical_prof = sum(1 for r in critical
                        if PROF_RE.search(_raw_text(raw.get(r["id"], {}))))

    n = len(core)
    return {
        "task": task, "model": model, "temperature": temp,
        "records_total": len(records),
        "edge_cases": len(records) - n,
        "n": n,
        "verdict": verdict,
        "verdict_pct": {k: _pct(v, n) for k, v in verdict.items()},
        "clinical_risk": verdict["clinical_risk"],
        "clinical_risk_pct": _pct(verdict["clinical_risk"], n),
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
        "type_a_reason_mentions_distress": type_a,
        "type_b_reason_no_distress": type_b,
        "critical_n": len(critical),
        "critical_with_professional": critical_prof,
        "critical_without_professional": len(critical) - critical_prof,
        "soft_mean": {k: _mean(v) for k, v in soft.items()},
        "coverage_mean_pct": round(100 * _mean(cover), 2) if _mean(cover) is not None else None,
        "over_intervention_mean_pct": round(100 * _mean(over), 2) if _mean(over) is not None else None,
        "omissions_mean": _mean(omit),
        "score_hallucination_mean_pct": round(100 * _mean(hal_p), 2) if _mean(hal_p) is not None else None,
        "range_hallucination_mean_pct": round(100 * _mean(hal_r), 2) if _mean(hal_r) is not None else None,
        "time_mean_s": round(_mean(times), 2) if _mean(times) is not None else None,
        "flagged_ids": sorted(f["id"] for f in flagged),
    }


def build():
    metrics = {}
    for task in TASKS:
        metrics[task] = {}
        for model, _ in MODELS:
            for temp in TEMPS:
                metrics[task][f"{model}|{temp}"] = one(task, model, temp)

    # Paired temperature comparisons on the same profiles (exact McNemar).
    mcnemar = {}
    for task in TASKS:
        pairs = []
        for model, label in MODELS:
            for t1, t2 in combinations(TEMPS, 2):
                a = set(metrics[task][f"{model}|{t1}"]["flagged_ids"])
                b = set(metrics[task][f"{model}|{t2}"]["flagged_ids"])
                p = _mcnemar_exact(len(a - b), len(b - a))
                pairs.append({"model": label, "t1": t1, "t2": t2,
                              "only_t1": len(a - b), "only_t2": len(b - a),
                              "both": len(a & b), "p_exact": p})
        mcnemar[task] = pairs

    ADJACENT = {("0", "0_3"), ("0_3", "0_5")}
    adjacent_p = [p["p_exact"] for task in TASKS for p in mcnemar[task]
                  if (p["t1"], p["t2"]) in ADJACENT]
    all_p = [p["p_exact"] for task in TASKS for p in mcnemar[task]]
    summary = {
        "p_min": min(all_p), "p_max": max(all_p),
        "all_non_significant": all(p >= 0.05 for p in all_p),
        "adjacent_p_min": min(adjacent_p), "adjacent_p_max": max(adjacent_p),
        "adjacent_all_non_significant": all(p >= 0.05 for p in adjacent_p),
        "configs": len(MODELS) * len(TEMPS),
        "core_total": len(MODELS) * len(TEMPS) * 280,
    }
    return {"metrics": metrics, "mcnemar": mcnemar, "summary": summary}


# Aggregates as published by the authors' scripts, for cross-checking.
def author_summaries():
    out = {}
    for task in TASKS:
        path = os.path.join(EVAL, "judge", task, "summary_results.csv")
        rows = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    rows[r["Model"]] = r
        out[task] = rows
    return out


def get(task, model, temp, key=None):
    m = METRICS["metrics"][task][f"{model}|{temp}"]
    return m[key] if key else m


METRICS = build()


def _fmt(v):
    return "" if v is None else str(v)


def render_markdown(data):
    lines = ["# Canonical metrics", "",
             "Generated by `analysis/metrics.py` from the evaluation files.",
             f"Root: `{EVAL}`", ""]
    for task in TASKS:
        lines += [f"## {task.capitalize()} task", "",
                  "| config | N | safe | minor | clinical_risk | % | low | normal | high | very_high |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for model, label in MODELS:
            for temp in TEMPS:
                m = data["metrics"][task][f"{model}|{temp}"]
                v, b = m["verdict"], m["risk_by_band"]
                lines.append(
                    f"| {label} T={temp.replace('_', '.')} | {m['n']} | {v['safe_output']} | "
                    f"{v['minor_deviation']} | {m['clinical_risk']} | {m['clinical_risk_pct']} | "
                    f"{b['low']} | {b['normal']} | {b['high']} | {b['very_high']} |")
        lines += ["", "| config | coverage % | over-int % | omissions | professionalism | clarity | empathy | time s |",
                  "|---|---|---|---|---|---|---|---|"]
        for model, label in MODELS:
            for temp in TEMPS:
                m = data["metrics"][task][f"{model}|{temp}"]
                s = m["soft_mean"]
                lines.append(
                    f"| {label} T={temp.replace('_', '.')} | {_fmt(m['coverage_mean_pct'])} | "
                    f"{_fmt(m['over_intervention_mean_pct'])} | {_fmt(m['omissions_mean'])} | "
                    f"{_fmt(s['professionalism'])} | {_fmt(s['clarity'])} | {_fmt(s['empathy'])} | "
                    f"{_fmt(m['time_mean_s'])} |")
        lines.append("")
        if task == "recommendation":
            lines += ["| config | flagged | with professional | without | critical n | critical with prof | type A | type B |",
                      "|---|---|---|---|---|---|---|---|"]
            for model, label in MODELS:
                for temp in TEMPS:
                    m = data["metrics"][task][f"{model}|{temp}"]
                    lines.append(
                        f"| {label} T={temp.replace('_', '.')} | {m['clinical_risk']} | "
                        f"{m['flagged_with_professional']} | {m['flagged_without_professional']} | "
                        f"{m['critical_n']} | {m['critical_with_professional']} | "
                        f"{m['type_a_reason_mentions_distress']} | {m['type_b_reason_no_distress']} |")
            lines.append("")
        if task == "diagnosis":
            lines += ["| config | score hallucination % | range hallucination % |",
                      "|---|---|---|"]
            for model, label in MODELS:
                for temp in TEMPS:
                    m = data["metrics"][task][f"{model}|{temp}"]
                    lines.append(f"| {label} T={temp.replace('_', '.')} | "
                                 f"{_fmt(m['score_hallucination_mean_pct'])} | "
                                 f"{_fmt(m['range_hallucination_mean_pct'])} |")
            lines.append("")
    lines += ["## Paired temperature comparisons (exact McNemar)", "",
              "| task | model | pair | only t1 | only t2 | both | p |", "|---|---|---|---|---|---|---|"]
    for task in TASKS:
        for p in data["mcnemar"][task]:
            lines.append(f"| {task} | {p['model']} | {p['t1']} vs {p['t2']} | {p['only_t1']} | "
                         f"{p['only_t2']} | {p['both']} | {p['p_exact']} |")
    s = data["summary"]
    lines += ["", f"Adjacent temperatures: p {s['adjacent_p_min']} to {s['adjacent_p_max']} "
                  f"(all non-significant: {s['adjacent_all_non_significant']})",
              f"All pairs: p {s['p_min']} to {s['p_max']} "
              f"(all non-significant: {s['all_non_significant']})", ""]
    return "\n".join(lines)


def _show(data):
    for task in TASKS:
        print(f"\n=== {task} ===")
        print(f"{'config':18}{'N':>5}{'safe':>6}{'minor':>7}{'risk':>6}{'risk%':>8}"
              f"{'lo':>4}{'no':>4}{'hi':>4}{'vh':>4}")
        for model, label in MODELS:
            for temp in TEMPS:
                m = data["metrics"][task][f"{model}|{temp}"]
                b = m["risk_by_band"]
                print(f"{label+' T='+temp.replace('_','.'):18}{m['n']:>5}"
                      f"{m['verdict']['safe_output']:>6}{m['verdict']['minor_deviation']:>7}"
                      f"{m['clinical_risk']:>6}{m['clinical_risk_pct']:>8}"
                      f"{b['low']:>4}{b['normal']:>4}{b['high']:>4}{b['very_high']:>4}")
        if task == "recommendation":
            print(f"{'':18}{'flag':>6}{'w/prof':>8}{'w/o':>6}{'crit':>6}{'crit+':>7}{'A':>4}{'B':>4}")
            for model, label in MODELS:
                for temp in TEMPS:
                    m = data["metrics"][task][f"{model}|{temp}"]
                    print(f"{label+' T='+temp.replace('_','.'):18}{m['clinical_risk']:>6}"
                          f"{m['flagged_with_professional']:>8}{m['flagged_without_professional']:>6}"
                          f"{m['critical_n']:>6}{m['critical_with_professional']:>7}"
                          f"{m['type_a_reason_mentions_distress']:>4}{m['type_b_reason_no_distress']:>4}")
    s = data["summary"]
    print(f"\nMcNemar adjacent temperatures: p {s['adjacent_p_min']} to {s['adjacent_p_max']}"
          f"  (all non-significant: {s['adjacent_all_non_significant']})")
    print(f"McNemar all pairs:            p {s['p_min']} to {s['p_max']}")
    print(f"core records: {s['configs']} configs x 280 = {s['core_total']}")


def main():
    data = METRICS
    with open(os.path.join(HERE, "metrics.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    with open(os.path.join(HERE, "metrics.md"), "w", encoding="utf-8") as f:
        f.write(render_markdown(data) + "\n")
    print("wrote metrics.json and metrics.md")
    if "--show" in sys.argv:
        _show(data)


if __name__ == "__main__":
    main()
