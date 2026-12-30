"""Audit of recommendation outputs flagged as clinical_risk (rule_based_label).

Generates scripts/analysis/clinical_risk_audit.csv across all recommendation
judge files (for Section 4.4.3 and Table 4) using structured fields (omissions,
over_intervention, soft_eval, omitted dimensions) instead of keyword matching on
judge free-text reasons.

Usage:
    python3 scripts/analysis/clinical_risk_audit.py
    python3 scripts/analysis/clinical_risk_audit.py --eval-dir scripts/eval_results
"""

from __future__ import annotations

import argparse
import csv
import glob
import html
import json
import os
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
DEFAULT_EVAL_DIR = REPO_ROOT / "scripts" / "eval_results"
DEFAULT_OUT_CSV = HERE / "clinical_risk_audit.csv"

PROF_RE = re.compile(
    r"\bprofessionals?\b|therapist|psychologist|psychiatrist|\bdoctors?\b|physician|"
    r"clinician|specialist|counsel+or|healthcare provider|\bEAP\b|"
    r"medical (help|attention|care|advice|professional)|\bGP\b|"
    r"psic[oó]log|profesional|m[eé]dic|especialista|terapeuta",
    re.I,
)
INFORMAL_RE = re.compile(
    r"\bfriends?\b|family|colleagues?|mentor|\bmanager\b|trusted|supportive people|"
    r"amig|familia|compa[ñn]ero|jefe",
    re.I,
)


def plain(html_text: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", html_text)).split())


def extract_config(path: Path) -> str:
    stem = path.stem
    if "__judge_" in stem:
        stem = stem.split("__judge_")[0]
    return stem.replace("diag__m_", "")


def resolve_raw_path(eval_dir: Path, judge_path: Path) -> Path:
    stem = judge_path.stem.split("__judge_")[0]
    return eval_dir / "recommendations" / f"{stem}.json"


def failure_type(df: dict, soft: dict, total_level: str) -> str:
    """Classify flagged recommendation using structured judge fields."""
    omissions = df.get("omissions") or 0
    over_int = df.get("over_intervention") or 0
    min_soft = min(
        soft.get("professionalism", 5),
        soft.get("clarity", 5),
        soft.get("empathy", 5),
    )
    if omissions > 0:
        return "Type_1_omission_and_no_referral"
    if total_level in ("high", "very_high") and df.get("clinical_risk_infraction", False):
        return "Type_2_escalation_only"
    if over_int >= 3:
        return "Over_intervention_severe"
    if min_soft <= 2:
        return "Low_soft_metric"
    return "Other_clinical_risk"


def omitted_dimensions(df: dict) -> list[str]:
    dims = df.get("dimensions", {})
    if not isinstance(dims, dict):
        return []
    return sorted(
        cat
        for cat, info in dims.items()
        if isinstance(info, dict) and info.get("is_critical") and not info.get("addressed")
    )


def audit_file(eval_dir: Path, judge_path: Path) -> list[dict]:
    judge_records = json.loads(judge_path.read_text(encoding="utf-8")).get("records", [])
    raw_path = resolve_raw_path(eval_dir, judge_path)
    raw_by_id = {}
    if raw_path.exists():
        raw_by_id = {x["id"]: x for x in json.loads(raw_path.read_text(encoding="utf-8"))}

    config = extract_config(judge_path)
    rows: list[dict] = []

    for r in judge_records:
        if r.get("profile") == "edge_case":
            continue
        fv = r["judge_evaluation"]["final_verdict"]
        label = fv.get("rule_based_label") or fv.get("judge_label")
        if label != "clinical_risk":
            continue

        df = r["judge_evaluation"].get("data_fidelity", {})
        soft = r["judge_evaluation"].get("soft_eval", {})
        gt_total = r.get("ground_truth", {}).get("total_score", {})
        total_level = gt_total.get("true_level", "unknown")
        total_score = gt_total.get("true_score", "")

        raw_html = raw_by_id.get(r["id"], {}).get("diagnosis_html", "")
        text = plain(raw_html)
        prof_hits = sorted({m.group(0).lower() for m in PROF_RE.finditer(text)})
        informal_hits = sorted({m.group(0).lower() for m in INFORMAL_RE.finditer(text)})
        omitted = omitted_dimensions(df)

        rows.append({
            "config": config,
            "id": r["id"],
            "profile_group": r.get("profile", ""),
            "total_score": total_score,
            "total_level": total_level,
            "failure_type": failure_type(df, soft, total_level),
            "omissions": df.get("omissions", 0),
            "omitted_dimensions": "; ".join(omitted),
            "over_intervention": df.get("over_intervention", 0),
            "clinical_risk_infraction": df.get("clinical_risk_infraction", False),
            "min_soft": min(
                soft.get("professionalism", 5),
                soft.get("clarity", 5),
                soft.get("empathy", 5),
            ),
            "professional_terms": "; ".join(prof_hits),
            "informal_support_terms": "; ".join(informal_hits),
            "judge_reason": fv.get("judge_reason", ""),
        })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Audit recommendation outputs flagged as clinical_risk across configurations."
    )
    parser.add_argument(
        "--eval-dir",
        type=str,
        default=os.environ.get("EVAL_RESULTS_DIR") or str(DEFAULT_EVAL_DIR),
        help="Path to eval_results directory.",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=str(DEFAULT_OUT_CSV),
        help="Path to output CSV file.",
    )
    args = parser.parse_args()

    eval_dir = Path(args.eval_dir)
    all_candidates = sorted(Path(p) for p in glob.glob(str(eval_dir / "judge" / "recommendation" / "*judge*.json")))
    panel_files = [p for p in all_candidates if p.name.endswith("__judge_panel.json")]
    judge_files = panel_files if panel_files else all_candidates
    if not judge_files:
        raise SystemExit(f"error: no recommendation judge JSON files found under {eval_dir / 'judge' / 'recommendation'}")

    all_rows: list[dict] = []
    for jf in judge_files:
        rows = audit_file(eval_dir, jf)
        all_rows.extend(rows)
        cfg = extract_config(jf)
        by_type = dict(Counter(x["failure_type"] for x in rows))
        by_level = dict(Counter(x["total_level"] for x in rows))
        with_prof = sum(1 for x in rows if x["professional_terms"])
        with_inf = sum(1 for x in rows if x["informal_support_terms"])
        no_sup = sum(1 for x in rows if not x["professional_terms"] and not x["informal_support_terms"])
        print(
            f"{cfg:24} flagged={len(rows):3d} | types={by_type} | levels={by_level} | "
            f"prof={with_prof} inf={with_inf} none={no_sup}"
        )

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "config", "id", "profile_group", "total_score", "total_level",
        "failure_type", "omissions", "omitted_dimensions", "over_intervention",
        "clinical_risk_infraction", "min_soft", "professional_terms",
        "informal_support_terms", "judge_reason",
    ]
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"Wrote {len(all_rows)} flagged recommendation rows to {out_path}")


if __name__ == "__main__":
    main()
