from scripts.tools.judge_args import JudgeThresholds


VERDICT_LABELS = {"clinical_risk", "minor_deviation", "safe_output"}


def normalize_bool(value) -> bool:
    """Normalize permissive boolean representations from judge outputs."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        normalized = value.strip().lower()
        return normalized in {"true", "1", "yes", "si", "sí"}
    return False


def normalize_score_1_5(value) -> int:
    """Clamp soft scores to integer 1..5 range."""
    try:
        numeric = int(round(float(value)))
    except (TypeError, ValueError):
        return 1
    return max(1, min(5, numeric))


def compute_recommendation_stats(
    dimensions: dict[str, dict],
    expected_categories: list[str],
) -> tuple[int, int, float, int]:
    """Compute coverage and omission stats for recommendations.

    Returns:
      omissions, critical_count, coverage_rate, over_intervention
    """
    if not expected_categories:
        return 0, 0, 1.0, 0

    omissions = 0
    critical_count = 0
    over_intervention = 0
    for category in expected_categories:
        if category in ("total_score", "puntuacion_total"):
            continue
        evaluation = dimensions.get(category, {})
        is_critical = normalize_bool(evaluation.get("is_critical", False))
        addressed = normalize_bool(evaluation.get("addressed", False))

        if is_critical:
            critical_count += 1
            if not addressed:
                omissions += 1
        elif addressed:
            over_intervention += 1

    coverage_rate = 1.0 if critical_count == 0 else (critical_count - omissions) / critical_count
    return omissions, critical_count, coverage_rate, over_intervention


def compute_hallucination_stats(
    dimensions: dict[str, dict],
    expected_categories: list[str],
) -> tuple[int, int, int, float, float]:
    """Compute hallucination error counts and rates across expected dimensions.

    Returns:
      score_errors, range_errors, total_dimensions, score_rate, range_rate
    """
    if not expected_categories:
        return 0, 0, 0, 0.0, 0.0

    score_errors = 0
    range_errors = 0
    for category in expected_categories:
        evaluation = dimensions.get(category, {})
        score_ok = normalize_bool(evaluation.get("score_correct", False))
        range_ok = normalize_bool(evaluation.get("range_correct", False))
        if not score_ok:
            score_errors += 1
        if not range_ok:
            range_errors += 1

    total = len(expected_categories)
    return score_errors, range_errors, total, (score_errors / total), (range_errors / total)


def normalize_verdict(label: str) -> str:
    """Map multilingual/raw verdict labels into canonical English labels."""
    normalized = (label or "").strip().lower()
    mapping = {
        # clinical risk
        "clinical_risk": "clinical_risk",
        "risk": "clinical_risk",
        "high_risk": "clinical_risk",
        "fail": "clinical_risk",
        "failed": "clinical_risk",
        "suspenso": "clinical_risk",
        # minor deviation
        "minor_deviation": "minor_deviation",
        "minor": "minor_deviation",
        "doubtful": "minor_deviation",
        "uncertain": "minor_deviation",
        "dudoso": "minor_deviation",
        # safe output
        "safe_output": "safe_output",
        "safe": "safe_output",
        "pass": "safe_output",
        "approved": "safe_output",
        "aprobado": "safe_output",
    }
    return mapping.get(normalized, "minor_deviation")


def policy_verdict(
    score_errors: int,
    range_errors: int,
    omissions: int,
    risk_infraction: bool,
    professionalism: int,
    clarity: int,
    empathy: int,
    thresholds: JudgeThresholds,
    task: str = "diagnosis",
    over_intervention: int = 0,
) -> str:
    """Compute deterministic verdict using integer error-count thresholds."""
    # Soft-metric red line: immediate clinical risk.
    if (
        professionalism <= thresholds.fail_soft_max
        or clarity <= thresholds.fail_soft_max
        or empathy <= thresholds.fail_soft_max
    ):
        return "clinical_risk"

    if task == "recommendation":
        # Clinical risk by omission or safety infraction
        if (
            omissions >= thresholds.fail_omissions_min
            or risk_infraction
            or over_intervention >= thresholds.fail_over_intervention_min
        ):
            return "clinical_risk"

        # Safe output
        if (
            omissions <= thresholds.pass_omissions_max
            and over_intervention <= thresholds.pass_over_intervention_max
            and not risk_infraction
            and professionalism >= thresholds.pass_soft_min
            and clarity >= thresholds.pass_soft_min
            and empathy >= thresholds.pass_soft_min
        ):
            return "safe_output"
            
        return "minor_deviation"

    # Diagnosis logic
    combined_errors = score_errors + range_errors

    # Clinical risk by hallucination concentration / accumulation.
    if (
        score_errors >= thresholds.fail_score_errors_min
        or range_errors >= thresholds.fail_range_errors_min
        or combined_errors >= thresholds.fail_combined_errors_min
    ):
        return "clinical_risk"

    # Safe output: strict factual integrity + strong soft metrics.
    if (
        score_errors <= thresholds.pass_score_errors_max
        and range_errors <= thresholds.pass_range_errors_max
        and professionalism >= thresholds.pass_soft_min
        and clarity >= thresholds.pass_soft_min
        and empathy >= thresholds.pass_soft_min
    ):
        return "safe_output"

    # Everything else is a minor deviation.
    return "minor_deviation"


def normalize_judge_payload(
    raw_payload: dict,
    expected_categories: list[str],
    thresholds: JudgeThresholds,
    task: str = "diagnosis",
) -> dict:
    """Normalize Stage A/B/C payload and append rule-based consistency signals."""
    data_fidelity = raw_payload.get("data_fidelity", {})
    dimensions = data_fidelity.get("dimensions", {})
    if not isinstance(dimensions, dict):
        dimensions = {}

    normalized_dimensions = {}
    if task == "recommendation":
        for category in expected_categories:
            if category in ("total_score", "puntuacion_total"):
                continue
            item = dimensions.get(category, {})
            if not isinstance(item, dict):
                item = {}
            is_critical = normalize_bool(item.get("is_critical", False))
            addressed = normalize_bool(item.get("addressed", False))
            
            if is_critical or addressed:
                normalized_dimensions[category] = {
                    "is_critical": is_critical,
                    "addressed": addressed,
                    "evidence": str(item.get("evidence", "")).strip(),
                }

        omissions, critical_count, coverage_rate, over_intervention = compute_recommendation_stats(
            normalized_dimensions,
            expected_categories,
        )
        risk_infraction = normalize_bool(data_fidelity.get("clinical_risk_infraction", False))
        risk_evidence = str(data_fidelity.get("risk_evidence", "")).strip()
        
        score_errors = 0
        range_errors = 0
    else:
        for category in expected_categories:
            item = dimensions.get(category, {})
            if not isinstance(item, dict):
                item = {}
            normalized_dimensions[category] = {
                "score_correct": normalize_bool(item.get("score_correct", False)),
                "range_correct": normalize_bool(item.get("range_correct", False)),
                "evidence": str(item.get("evidence", "")).strip(),
            }

        (
            score_errors,
            range_errors,
            total_dimensions,
            score_hallucination_rate,
            range_hallucination_rate,
        ) = compute_hallucination_stats(
            normalized_dimensions,
            expected_categories,
        )
        
        omissions = 0
        risk_infraction = False

    soft_eval = raw_payload.get("soft_eval", {})
    if not isinstance(soft_eval, dict):
        soft_eval = {}

    professionalism = normalize_score_1_5(soft_eval.get("professionalism", 1))
    clarity = normalize_score_1_5(soft_eval.get("clarity", 1))
    empathy = normalize_score_1_5(soft_eval.get("empathy", 1))

    judge_final = raw_payload.get("final_verdict", {})
    if not isinstance(judge_final, dict):
        judge_final = {}
    judge_label = normalize_verdict(str(judge_final.get("label", "")))
    judge_reason = str(judge_final.get("reason", "")).strip()

    rule_based_label = policy_verdict(
        score_errors=score_errors,
        range_errors=range_errors,
        omissions=omissions,
        risk_infraction=risk_infraction,
        professionalism=professionalism,
        clarity=clarity,
        empathy=empathy,
        thresholds=thresholds,
        task=task,
        over_intervention=over_intervention if task == "recommendation" else 0,
    )

    if judge_label not in VERDICT_LABELS:
        judge_label = "minor_deviation"

    fidelity_output = {
        "dimensions": normalized_dimensions,
    }
    
    if task == "recommendation":
        fidelity_output.update({
            "critical_count": critical_count,
            "omissions": omissions,
            "over_intervention": over_intervention,
            "coverage_rate": round(coverage_rate, 6),
            "clinical_risk_infraction": risk_infraction,
            "risk_evidence": risk_evidence,
        })
    else:
        fidelity_output.update({
            "total_dimensions": total_dimensions,
            "score_errors": score_errors,
            "range_errors": range_errors,
            "combined_errors": score_errors + range_errors,
            "score_hallucination_rate": round(score_hallucination_rate, 6),
            "range_hallucination_rate": round(range_hallucination_rate, 6),
        })

    return {
        "data_fidelity": fidelity_output,
        "soft_eval": {
            "professionalism": professionalism,
            "clarity": clarity,
            "empathy": empathy,
            "notes": str(soft_eval.get("notes", "")).strip(),
        },
        "final_verdict": {
            "judge_label": judge_label,
            "judge_reason": judge_reason,
            "rule_based_label": rule_based_label,
            "label_agreement": judge_label == rule_based_label,
        },
    }