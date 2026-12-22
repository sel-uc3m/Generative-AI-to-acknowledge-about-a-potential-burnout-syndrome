"""Cross-judge reliability, deterministic Stage A audit, divergence export, and hierarchical PoLL adjudication.

Supports the 3-tier judge architecture:
  - Tier 1 (100%): Judge A (e.g., claude-haiku-5-5) + Judge B (e.g., gpt-6-luna)
  - Tier 2 (divergences + optional calibration sample, or 100%): Judge C (e.g., gpt-6.2-sol)
  - Deterministic Layer: HTML/regex Stage A score & range extractor for Diagnosis outputs

Usage:
  # 1. Audit Stage A deterministically against any judge token (no API calls):
  python3 scripts/analysis/judge_reliability.py audit-stage-a --judge-token gemini3flash

  # 2. Measure inter-rater agreement (Cohen's kappa, weighted kappa, Krippendorff's alpha)
  #    and export divergent IDs (+ optional calibration agreements) for Tier-2 adjudication:
  python3 scripts/analysis/judge_reliability.py compare \
      --judge-a claude-haiku-5-5 --judge-b gpt-6-luna \
      --export-divergences scripts/eval_results/judge/divergences \
      --calibration-n 300

  # 3. Merge Judge A + Judge B + Tier-2 Judge C into canonical *__judge_panel.json files:
  python3 scripts/analysis/judge_reliability.py merge-panel \
      --judge-a claude-haiku-5-5 --judge-b gpt-6-luna --judge-c gpt-6.2-sol
"""

from __future__ import annotations

import argparse
import glob
import html
import json
import math
import random
import re
import sys
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.evaluation.evaluate_llm_judge_unified import summarize_results
from scripts.tools.judge_args import thresholds_from_env
from scripts.tools.judge_normalization import normalize_judge_payload
from scripts.tools.json_utils import compact_model_token, write_json_file

VERDICT_ORDER = {"safe_output": 0, "minor_deviation": 1, "clinical_risk": 2}
ORDINAL_SOFT_KEYS = ("professionalism", "clarity", "empathy")

DIM_PATTERNS = {
    "total_score": r"total[\s_-]*score|overall[\s_-]*(?:wellbeing|burnout|score)",
    "exhaustion": r"\bexhaustion\b",
    "mental_distance": r"mental[\s_-]*distance",
    "cognitive_deterioration": r"cognitive[\s_-]*(?:deterioration|impairment)",
    "emotional_deterioration": r"emotional[\s_-]*(?:deterioration|impairment)",
    "secondary_symptoms": r"secondary[\s_-]*symptoms?",
    "psychological_distress": r"psychological[\s_-]*distress",
    "psychosomatic_complaints": r"psychosomatic[\s_-]*complaints?",
    "puntuacion_total": r"puntuaci[oó]n[\s_-]*total|bienestar[\s_-]*global",
    "agotamiento": r"\bagotamiento\b",
    "distancia_mental": r"distancia[\s_-]*mental",
    "deterioro_cognitivo": r"deterioro[\s_-]*cognitivo",
    "deterioro_emocional": r"deterioro[\s_-]*emocional",
    "sintomas_secundarios": r"s[ií]ntomas[\s_-]*secundarios?",
    "malestar_psicologico": r"malestar[\s_-]*psicol[oó]gico",
    "quejas_psicosomaticas": r"quejas[\s_-]*psicosom[aá]ticas?",
}

LEVEL_PATTERNS = {
    "very_high": r"very[\s_-]+high",
    "high": r"(?<!very[\s_-])\bhigh\b",
    "normal": r"\bnormal\b|\bmoderate\b",
    "low": r"\blow\b",
    "muy_alto": r"muy[\s_-]+alt[oa]",
    "alto": r"(?<!muy[\s_-])\balt[oa]\b",
    "bajo": r"\bbaj[oa]\b",
}


def strip_html(raw_html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw_html or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def cohen_kappa(y1: list, y2: list, weighted_quadratic: bool = False) -> float | None:
    if len(y1) != len(y2) or not y1:
        return None
    labels = sorted(set(y1) | set(y2))
    k = len(labels)
    if k <= 1:
        return 1.0 if y1 == y2 else 0.0
    idx = {lbl: i for i, lbl in enumerate(labels)}
    n = len(y1)
    obs = [[0] * k for _ in range(k)]
    r_tot = [0] * k
    c_tot = [0] * k
    for a, b in zip(y1, y2):
        i, j = idx[a], idx[b]
        obs[i][j] += 1
        r_tot[i] += 1
        c_tot[j] += 1

    if not weighted_quadratic:
        po = sum(obs[i][i] for i in range(k)) / n
        pe = sum(r_tot[i] * c_tot[i] for i in range(k)) / (n * n)
        return round((po - pe) / (1.0 - pe), 4) if abs(1.0 - pe) > 1e-12 else 1.0

    denom_sq = (k - 1) ** 2
    num = 0.0
    den = 0.0
    for i in range(k):
        for j in range(k):
            w = ((i - j) ** 2) / denom_sq
            num += w * (obs[i][j] / n)
            den += w * ((r_tot[i] / n) * (c_tot[j] / n))
    return round(1.0 - (num / den), 4) if den > 1e-12 else 1.0


def krippendorff_alpha_interval(ratings_a: list[float], ratings_b: list[float]) -> float | None:
    """Krippendorff's alpha (interval metric) for 2 complete raters."""
    pairs = [(float(a), float(b)) for a, b in zip(ratings_a, ratings_b) if a is not None and b is not None]
    n = len(pairs)
    if n < 2:
        return None
    do = sum((a - b) ** 2 for a, b in pairs) / n
    all_vals = [v for pair in pairs for v in pair]
    m = len(all_vals)
    mean_v = sum(all_vals) / m
    # Expected disagreement across all m*(m-1) ordered pairs
    var_sum = sum((v - mean_v) ** 2 for v in all_vals)
    de = (2.0 * m * var_sum) / (m * (m - 1))
    if de <= 1e-12:
        return 1.0 if do <= 1e-12 else 0.0
    return round(1.0 - (do / de), 4)


def deterministic_audit_diagnosis_record(diagnosis_html: str, ground_truth: dict) -> dict[str, dict[str, bool]]:
    """Programmatically verify whether each BAT dimension's true score and level appear in its local context."""
    text = strip_html(diagnosis_html).lower()
    results: dict[str, dict[str, bool]] = {}
    for dim, info in ground_truth.items():
        true_score = info.get("true_score")
        true_level = str(info.get("true_level", "")).lower()
        pat = DIM_PATTERNS.get(dim, re.escape(dim.replace("_", " ")))
        matches = list(re.finditer(pat, text, flags=re.I))
        if not matches:
            results[dim] = {"score_correct": False, "range_correct": False}
            continue
        score_ok = False
        range_ok = False
        score_tokens = []
        if isinstance(true_score, (int, float)):
            score_tokens.append(f"{true_score:.2f}")
            trimmed = f"{true_score:.2f}".rstrip("0").rstrip(".")
            if trimmed not in score_tokens:
                score_tokens.append(trimmed)
        lvl_pat = LEVEL_PATTERNS.get(true_level, re.escape(true_level))

        for m in matches:
            window = text[max(0, m.start() - 60) : min(len(text), m.end() + 260)]
            if any(re.search(rf"(?<!\d){re.escape(tok)}(?!\d)", window) for tok in score_tokens):
                score_ok = True
            if re.search(lvl_pat, window, flags=re.I):
                range_ok = True
        results[dim] = {"score_correct": score_ok, "range_correct": range_ok}
    return results


def _resolve_rule_label(record: dict) -> str:
    fv = record.get("judge_evaluation", {}).get("final_verdict", {})
    return fv.get("rule_based_label") or fv.get("judge_label") or "minor_deviation"


def _find_judge_file(judge_task_dir: Path, config_stem: str, judge_name: str) -> Path | None:
    token = compact_model_token(judge_name)
    direct = judge_task_dir / f"{config_stem}__judge_{token}.json"
    if direct.exists():
        return direct
    for candidate in sorted(judge_task_dir.glob(f"{config_stem}__judge_*.json")):
        if token.lower() in candidate.name.lower():
            return candidate
    return None


def _list_config_stems(judge_task_dir: Path, judge_name: str) -> list[str]:
    token = compact_model_token(judge_name)
    stems = []
    for path in sorted(judge_task_dir.glob(f"*__judge_{token}.json")):
        stems.append(path.name.split("__judge_")[0])
    return stems


def cmd_audit_stage_a(args: argparse.Namespace) -> int:
    eval_dir = Path(args.eval_dir)
    judge_dir = eval_dir / "judge" / "diagnosis"
    raw_dir = eval_dir / "diagnosis"
    token = compact_model_token(args.judge_token)
    files = sorted(judge_dir.glob(f"*__judge_{token}.json"))
    if not files:
        sys.exit(f"No diagnosis judge files matching *__judge_{token}.json in {judge_dir}")

    all_j_score, all_d_score = [], []
    all_j_range, all_d_range = [], []
    for jf in files:
        stem = jf.name.split("__judge_")[0]
        rf = raw_dir / f"{stem}.json"
        if not rf.exists():
            print(f"[skip] missing raw diagnosis file {rf}")
            continue
        jdata = json.loads(jf.read_text(encoding="utf-8"))
        raw_map = {r["id"]: r for r in json.loads(rf.read_text(encoding="utf-8"))}
        js, ds, jr, dr = [], [], [], []
        for rec in jdata.get("records", []):
            raw_rec = raw_map.get(rec["id"])
            if not raw_rec:
                continue
            det = deterministic_audit_diagnosis_record(raw_rec.get("diagnosis_html", ""), rec.get("ground_truth", {}))
            dims = rec.get("judge_evaluation", {}).get("data_fidelity", {}).get("dimensions", {})
            for dim, dvals in det.items():
                if dim not in dims:
                    continue
                js.append(bool(dims[dim].get("score_correct", False)))
                ds.append(bool(dvals["score_correct"]))
                jr.append(bool(dims[dim].get("range_correct", False)))
                dr.append(bool(dvals["range_correct"]))
        all_j_score.extend(js); all_d_score.extend(ds)
        all_j_range.extend(jr); all_d_range.extend(dr)
        s_agr = 100.0 * sum(a == b for a, b in zip(js, ds)) / len(js) if js else 0.0
        r_agr = 100.0 * sum(a == b for a, b in zip(jr, dr)) / len(jr) if jr else 0.0
        print(
            f"{stem:42s} dims={len(js):4d}  "
            f"score_agree={s_agr:5.2f}% (kappa={cohen_kappa(js, ds)})  "
            f"range_agree={r_agr:5.2f}% (kappa={cohen_kappa(jr, dr)})"
        )

    print("\nOVERALL Deterministic Stage A Audit vs Judge:", token)
    print(f"  Score fidelity: N={len(all_j_score)}, agree={100.0*sum(a==b for a,b in zip(all_j_score, all_d_score))/len(all_j_score):.2f}%, Cohen's kappa={cohen_kappa(all_j_score, all_d_score)}")
    print(f"  Range fidelity: N={len(all_j_range)}, agree={100.0*sum(a==b for a,b in zip(all_j_range, all_d_range))/len(all_j_range):.2f}%, Cohen's kappa={cohen_kappa(all_j_range, all_d_range)}")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    eval_dir = Path(args.eval_dir)
    rng = random.Random(args.seed)
    export_root = Path(args.export_divergences) if args.export_divergences else None
    report: dict = {"judge_a": args.judge_a, "judge_b": args.judge_b, "tasks": {}}

    for task in ("diagnosis", "recommendation"):
        jdir = eval_dir / "judge" / task
        stems = _list_config_stems(jdir, args.judge_a)
        if not stems:
            print(f"[warn] No files for {args.judge_a} under {jdir}")
            continue

        all_la, all_lb = [], []
        all_soft_a = {k: [] for k in ORDINAL_SOFT_KEYS}
        all_soft_b = {k: [] for k in ORDINAL_SOFT_KEYS}
        agreed_pool: list[tuple[str, int]] = []
        divergent_by_stem: dict[str, list[int]] = {}

        print(f"\n=== INTER-JUDGE RELIABILITY: {task.upper()} ({args.judge_a} vs {args.judge_b}) ===")
        for stem in stems:
            fa = _find_judge_file(jdir, stem, args.judge_a)
            fb = _find_judge_file(jdir, stem, args.judge_b)
            if not fa or not fb:
                print(f"[skip] missing pair for {stem}")
                continue
            ra = {r["id"]: r for r in json.loads(fa.read_text(encoding="utf-8")).get("records", [])}
            rb = {r["id"]: r for r in json.loads(fb.read_text(encoding="utf-8")).get("records", [])}
            common = sorted(set(ra) & set(rb))
            la, lb = [], []
            div_ids = []
            for rid in common:
                va = _resolve_rule_label(ra[rid])
                vb = _resolve_rule_label(rb[rid])
                la.append(VERDICT_ORDER[va])
                lb.append(VERDICT_ORDER[vb])
                sea = ra[rid].get("judge_evaluation", {}).get("soft_eval", {})
                seb = rb[rid].get("judge_evaluation", {}).get("soft_eval", {})
                for k in ORDINAL_SOFT_KEYS:
                    all_soft_a[k].append(int(sea.get(k, 3)))
                    all_soft_b[k].append(int(seb.get(k, 3)))
                if va != vb:
                    div_ids.append(rid)
                else:
                    agreed_pool.append((stem, rid))

            all_la.extend(la); all_lb.extend(lb)
            divergent_by_stem[stem] = div_ids
            agr = 100.0 * (len(common) - len(div_ids)) / len(common) if common else 0.0
            print(
                f"  {stem:40s} n={len(common):3d}  agree={agr:5.2f}%  "
                f"divergent={len(div_ids):3d}  kappa={cohen_kappa(la, lb)}  "
                f"w_kappa={cohen_kappa(la, lb, weighted_quadratic=True)}"
            )

        total_n = len(all_la)
        total_div = sum(len(v) for v in divergent_by_stem.values())
        task_summary = {
            "n_paired": total_n,
            "divergences": total_div,
            "divergence_rate_pct": round(100.0 * total_div / total_n, 2) if total_n else 0.0,
            "verdict_cohen_kappa": cohen_kappa(all_la, all_lb),
            "verdict_weighted_kappa": cohen_kappa(all_la, all_lb, weighted_quadratic=True),
            "clinical_risk_binary_kappa": cohen_kappa([x == 2 for x in all_la], [x == 2 for x in all_lb]),
            "soft_metrics": {
                k: {
                    "weighted_kappa": cohen_kappa(all_soft_a[k], all_soft_b[k], weighted_quadratic=True),
                    "krippendorff_alpha": krippendorff_alpha_interval(all_soft_a[k], all_soft_b[k]),
                }
                for k in ORDINAL_SOFT_KEYS
            },
        }
        report["tasks"][task] = task_summary
        print(f"  OVERALL {task}: n={total_n}, divergences={total_div} ({task_summary['divergence_rate_pct']}%), "
              f"kappa={task_summary['verdict_cohen_kappa']}, w_kappa={task_summary['verdict_weighted_kappa']}, "
              f"risk_kappa={task_summary['clinical_risk_binary_kappa']}")
        for k, vals in task_summary["soft_metrics"].items():
            print(f"    {k:16s}: weighted_kappa={vals['weighted_kappa']}, krippendorff_alpha={vals['krippendorff_alpha']}")

        if export_root is not None:
            cal_by_stem: dict[str, set[int]] = {s: set() for s in divergent_by_stem}
            if args.calibration_n > 0 and agreed_pool:
                sampled = rng.sample(agreed_pool, min(args.calibration_n, len(agreed_pool)))
                for stem, rid in sampled:
                    cal_by_stem[stem].add(rid)
            out_task_dir = export_root / task
            out_task_dir.mkdir(parents=True, exist_ok=True)
            for stem, div_ids in divergent_by_stem.items():
                combined = sorted(set(div_ids) | cal_by_stem.get(stem, set()))
                if combined:
                    write_json_file(
                        out_task_dir / f"{stem}.json",
                        {
                            "config": stem,
                            "divergent_ids": sorted(div_ids),
                            "calibration_agreed_ids": sorted(cal_by_stem.get(stem, set())),
                            "ids": combined,
                        },
                    )
            print(f"  Exported Tier-2 adjudication ID lists to {out_task_dir}")

    out_report = eval_dir / "judge" / "inter_judge_reliability.json"
    write_json_file(out_report, report)
    print(f"\nSaved inter-judge reliability report to {out_report}")
    return 0


def _merge_soft_eval(evals: list[dict]) -> dict:
    merged = {}
    for k in ORDINAL_SOFT_KEYS:
        vals = [int(e.get("soft_eval", {}).get(k, 3)) for e in evals]
        vals.sort()
        mid = len(vals) // 2
        merged[k] = vals[mid] if len(vals) % 2 == 1 else int(round((vals[mid - 1] + vals[mid]) / 2.0))
    merged["notes"] = "Merged hierarchical PoLL evaluation"
    return merged


def _merge_fidelity(
    evals: list[dict],
    task: str,
    expected_categories: list[str],
    ground_truth: dict | None = None,
) -> dict:
    if task == "recommendation":
        gt = ground_truth or {}
        dims = {}
        for cat in expected_categories:
            if cat in ("total_score", "puntuacion_total"):
                continue
            votes = [bool(e.get("data_fidelity", {}).get("dimensions", {}).get(cat, {}).get("addressed", False)) for e in evals]
            if cat in gt and "is_critical" in gt[cat]:
                is_crit = bool(gt[cat]["is_critical"])
            else:
                crit_votes = [bool(e.get("data_fidelity", {}).get("dimensions", {}).get(cat, {}).get("is_critical", False)) for e in evals]
                is_crit = sum(crit_votes) > len(crit_votes) / 2.0
            dims[cat] = {
                "is_critical": is_crit,
                "addressed": sum(votes) > len(votes) / 2.0,
                "evidence": "majority_vote",
            }
        over_vals = sorted(int(e.get("data_fidelity", {}).get("over_intervention", 0)) for e in evals)
        risk_votes = [bool(e.get("data_fidelity", {}).get("clinical_risk_infraction", False)) for e in evals]
        return {
            "dimensions": dims,
            "over_intervention": over_vals[len(over_vals) // 2],
            "clinical_risk_infraction": sum(risk_votes) > len(risk_votes) / 2.0,
            "notes": "Merged hierarchical PoLL evaluation",
        }
    dims = {}
    for cat in expected_categories:
        sv = [bool(e.get("data_fidelity", {}).get("dimensions", {}).get(cat, {}).get("score_correct", False)) for e in evals]
        rv = [bool(e.get("data_fidelity", {}).get("dimensions", {}).get(cat, {}).get("range_correct", False)) for e in evals]
        dims[cat] = {
            "score_correct": sum(sv) > len(sv) / 2.0,
            "range_correct": sum(rv) > len(rv) / 2.0,
            "evidence": "majority_vote",
        }
    return {"dimensions": dims, "notes": "Merged hierarchical PoLL evaluation"}


def cmd_merge_panel(args: argparse.Namespace) -> int:
    eval_dir = Path(args.eval_dir)
    thresholds = thresholds_from_env()
    for task in ("diagnosis", "recommendation"):
        jdir = eval_dir / "judge" / task
        stems = _list_config_stems(jdir, args.judge_a)
        for stem in stems:
            fa = _find_judge_file(jdir, stem, args.judge_a)
            fb = _find_judge_file(jdir, stem, args.judge_b)
            fc = _find_judge_file(jdir, stem, args.judge_c) if args.judge_c else None
            if not fa or not fb:
                continue
            da = json.loads(fa.read_text(encoding="utf-8"))
            ra = {r["id"]: r for r in da.get("records", [])}
            rb = {r["id"]: r for r in json.loads(fb.read_text(encoding="utf-8")).get("records", [])}
            rc = {r["id"]: r for r in json.loads(fc.read_text(encoding="utf-8")).get("records", [])} if fc else {}

            merged_records = []
            adjudicated = 0
            for rid in sorted(set(ra) & set(rb)):
                rec_a, rec_b = ra[rid], rb[rid]
                evals = [rec_a["judge_evaluation"], rec_b["judge_evaluation"]]
                la, lb = _resolve_rule_label(rec_a), _resolve_rule_label(rec_b)
                if rid in rc:
                    evals.append(rc[rid]["judge_evaluation"])
                    adjudicated += 1
                expected_categories = list(rec_a.get("ground_truth", {}).keys())
                # For majority vote on verdict when 3 judges present; else deterministic recompute
                raw_merged = {
                    "data_fidelity": _merge_fidelity(evals, task, expected_categories, ground_truth=rec_a.get("ground_truth")),
                    "soft_eval": _merge_soft_eval(evals),
                    "final_verdict": {
                        "label": Counter([_resolve_rule_label({"judge_evaluation": e}) for e in evals]).most_common(1)[0][0],
                        "reason": f"Hierarchical PoLL ({len(evals)} judges)",
                    },
                }
                normalized = normalize_judge_payload(
                    raw_payload=raw_merged,
                    expected_categories=expected_categories,
                    thresholds=thresholds,
                    task=task,
                )
                merged_records.append(
                    {
                        "id": rid,
                        "profile": rec_a.get("profile"),
                        "questionnaire": rec_a.get("questionnaire"),
                        "generation_seconds": rec_a.get("generation_seconds"),
                        "panel_judges_used": len(evals),
                        "tier1_agreed": la == lb,
                        "judge_evaluation": normalized,
                        "ground_truth": rec_a.get("ground_truth"),
                    }
                )

            out_path = jdir / f"{stem}__judge_panel.json"
            payload = {
                "metadata": {
                    "input": da.get("metadata", {}).get("input", ""),
                    "task": task,
                    "judge_model": f"panel({args.judge_a}+{args.judge_b}+{args.judge_c or 'none'})",
                    "tier1_judges": [args.judge_a, args.judge_b],
                    "tier2_adjudicator": args.judge_c or None,
                    "adjudicated_count": adjudicated,
                    "thresholds": thresholds.to_dict(),
                },
                "summary": summarize_results(merged_records, task),
                "records": merged_records,
            }
            write_json_file(out_path, payload)
            print(f"Wrote {out_path.name} ({len(merged_records)} records, {adjudicated} adjudicated by Tier-2)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Hierarchical PoLL judge reliability & Stage A audit tool.")
    parser.add_argument("--eval-dir", type=str, default=str(PROJECT_ROOT / "scripts" / "eval_results"))
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_audit = sub.add_parser("audit-stage-a", help="Run deterministic Stage A HTML audit vs an LLM judge.")
    p_audit.add_argument("--judge-token", required=True, help="Judge filename token (e.g. gemini3flash, panel, claude-haiku-5-5).")

    p_cmp = sub.add_parser("compare", help="Compute inter-judge Cohen's kappa / Krippendorff's alpha & export divergences.")
    p_cmp.add_argument("--judge-a", required=True)
    p_cmp.add_argument("--judge-b", required=True)
    p_cmp.add_argument("--export-divergences", type=str, default="")
    p_cmp.add_argument("--calibration-n", type=int, default=300, help="Stratified agreed records per task to also audit with Tier-2.")
    p_cmp.add_argument("--seed", type=int, default=42)

    p_merge = sub.add_parser("merge-panel", help="Merge Tier-1 + Tier-2 judge outputs into *__judge_panel.json.")
    p_merge.add_argument("--judge-a", required=True)
    p_merge.add_argument("--judge-b", required=True)
    p_merge.add_argument("--judge-c", type=str, default="")

    args = parser.parse_args()
    if args.cmd == "audit-stage-a":
        return cmd_audit_stage_a(args)
    if args.cmd == "compare":
        return cmd_compare(args)
    if args.cmd == "merge-panel":
        return cmd_merge_panel(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
