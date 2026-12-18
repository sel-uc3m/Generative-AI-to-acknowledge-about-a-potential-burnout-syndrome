import argparse
from dataclasses import dataclass

from scripts.tools.constants import (
    EVAL_FAIL_COMBINED_ERRORS_MIN_DEFAULT,
    EVAL_FAIL_RANGE_ERRORS_MIN_DEFAULT,
    EVAL_FAIL_SCORE_ERRORS_MIN_DEFAULT,
    EVAL_FAIL_SOFT_MAX_DEFAULT,
    EVAL_INPUT_DEFAULT,
    EVAL_LIMIT_DEFAULT,
    EVAL_MAX_RETRIES_DEFAULT,
    EVAL_OUTPUT_DEFAULT,
    EVAL_PASS_RANGE_ERRORS_MAX_DEFAULT,
    EVAL_PASS_SCORE_ERRORS_MAX_DEFAULT,
    EVAL_PASS_SOFT_MIN_DEFAULT,
    EVAL_REC_FAIL_OMISSIONS_MIN_DEFAULT,
    EVAL_REC_FAIL_OVER_INTERVENTION_MIN_DEFAULT,
    EVAL_REC_FAIL_RISK_MIN_DEFAULT,
    EVAL_REC_PASS_OMISSIONS_MAX_DEFAULT,
    EVAL_REC_PASS_OVER_INTERVENTION_MAX_DEFAULT,
    EVAL_REC_PASS_RISK_MAX_DEFAULT,
    EVAL_RETRY_DELAY_SECONDS_DEFAULT,
    LLM_JUDGE_MODEL_DEFAULT,
)


@dataclass(frozen=True)
class JudgeThresholds:
    """Decision boundaries used by Stage C and rule-based post-processing."""

    pass_score_errors_max: int
    pass_range_errors_max: int
    pass_soft_min: int
    fail_score_errors_min: int
    fail_range_errors_min: int
    fail_combined_errors_min: int
    fail_soft_max: int
    pass_omissions_max: int
    pass_over_intervention_max: int
    pass_risk_max: int
    fail_omissions_min: int
    fail_over_intervention_min: int
    fail_risk_min: int

    def to_dict(self) -> dict:
        return {
            "pass_score_errors_max": self.pass_score_errors_max,
            "pass_range_errors_max": self.pass_range_errors_max,
            "pass_soft_min": self.pass_soft_min,
            "fail_score_errors_min": self.fail_score_errors_min,
            "fail_range_errors_min": self.fail_range_errors_min,
            "fail_combined_errors_min": self.fail_combined_errors_min,
            "fail_soft_max": self.fail_soft_max,
            "pass_omissions_max": self.pass_omissions_max,
            "pass_over_intervention_max": self.pass_over_intervention_max,
            "pass_risk_max": self.pass_risk_max,
            "fail_omissions_min": self.fail_omissions_min,
            "fail_over_intervention_min": self.fail_over_intervention_min,
            "fail_risk_min": self.fail_risk_min,
        }


@dataclass(frozen=True)
class JudgeEvaluationArgs:
    """Consolidated CLI arguments for the LLM Judge evaluation."""

    task: str
    input_path: str
    output_path: str
    limit: int
    judge_model: str
    max_retries: int
    retry_delay_seconds: float
    thresholds: JudgeThresholds
    max_tokens: int = 1200
    max_html_chars: int = 12000
    reasoning_effort: str | None = None
    ids_file: str = ""
    base_url: str = ""
    api_key_env: str = ""


def thresholds_from_env() -> JudgeThresholds:
    """Build threshold dataclass from constants/env."""
    return JudgeThresholds(
        pass_score_errors_max=EVAL_PASS_SCORE_ERRORS_MAX_DEFAULT,
        pass_range_errors_max=EVAL_PASS_RANGE_ERRORS_MAX_DEFAULT,
        pass_soft_min=EVAL_PASS_SOFT_MIN_DEFAULT,
        fail_score_errors_min=EVAL_FAIL_SCORE_ERRORS_MIN_DEFAULT,
        fail_range_errors_min=EVAL_FAIL_RANGE_ERRORS_MIN_DEFAULT,
        fail_combined_errors_min=EVAL_FAIL_COMBINED_ERRORS_MIN_DEFAULT,
        fail_soft_max=EVAL_FAIL_SOFT_MAX_DEFAULT,
        pass_omissions_max=EVAL_REC_PASS_OMISSIONS_MAX_DEFAULT,
        pass_over_intervention_max=EVAL_REC_PASS_OVER_INTERVENTION_MAX_DEFAULT,
        pass_risk_max=EVAL_REC_PASS_RISK_MAX_DEFAULT,
        fail_omissions_min=EVAL_REC_FAIL_OMISSIONS_MIN_DEFAULT,
        fail_over_intervention_min=EVAL_REC_FAIL_OVER_INTERVENTION_MIN_DEFAULT,
        fail_risk_min=EVAL_REC_FAIL_RISK_MIN_DEFAULT,
    )


def build_parser() -> argparse.ArgumentParser:
    """Create parser for all LLM Judge evaluation CLI options."""
    parser = argparse.ArgumentParser(
        description="Evaluate BAT diagnosis or recommendation outputs with an LLM-as-a-Judge pipeline."
    )
    parser.add_argument(
        "--task",
        type=str,
        choices=["diagnosis", "recommendation"],
        default="diagnosis",
        help="The evaluation task to perform: diagnosis or recommendation.",
    )
    parser.add_argument(
        "--input",
        type=str,
        default=EVAL_INPUT_DEFAULT,
        help="Path to outputs JSON (array of records or object with records).",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=EVAL_OUTPUT_DEFAULT,
        help="Optional explicit output path. By default it is generated under scripts/eval_results/judge/.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=EVAL_LIMIT_DEFAULT,
        help="Max records to evaluate. 0 means all.",
    )
    parser.add_argument("--judge-model", type=str, default=LLM_JUDGE_MODEL_DEFAULT, help="Judge model name.")
    parser.add_argument("--max-retries", type=int, default=EVAL_MAX_RETRIES_DEFAULT)
    parser.add_argument("--retry-delay-seconds", type=float, default=EVAL_RETRY_DELAY_SECONDS_DEFAULT)
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=1200,
        help="Cap completion tokens per judge call (0 disables cap). Safeguard against runaway billing.",
    )
    parser.add_argument(
        "--max-html-chars",
        type=int,
        default=12000,
        help="Truncate anomalous repetitive HTML outputs above this char limit before sending to judge.",
    )
    parser.add_argument(
        "--reasoning-effort",
        type=str,
        default=None,
        choices=["none", "low", "medium", "high"],
        help="Optional reasoning_effort passed to reasoning-capable judge models.",
    )
    parser.add_argument(
        "--ids-file",
        type=str,
        default="",
        help="Optional JSON/text file listing record IDs to evaluate (e.g., divergences for Tier-2 adjudication).",
    )
    parser.add_argument(
        "--base-url",
        type=str,
        default="",
        help="Optional override for LLM_JUDGE_BASE_URL.",
    )
    parser.add_argument(
        "--api-key-env",
        type=str,
        default="",
        help="Optional env var name holding the API key (e.g., OPENAI_API_KEY or ANTHROPIC_API_KEY).",
    )
    return parser


def parse_judge_evaluation_args() -> JudgeEvaluationArgs:
    """Parse and validate CLI args, then return a typed runtime config object."""
    args = build_parser().parse_args()

    if not args.input:
        raise ValueError("Missing input. Set --input or EVAL_INPUT in .env")
    if args.max_retries < 1:
        raise ValueError("--max-retries must be at least 1")
    if args.retry_delay_seconds < 0:
        raise ValueError("--retry-delay-seconds must be >= 0")
    if args.limit < 0:
        raise ValueError("--limit must be >= 0")
    if args.max_tokens < 0:
        raise ValueError("--max-tokens must be >= 0")
    if args.max_html_chars < 0:
        raise ValueError("--max-html-chars must be >= 0")

    return JudgeEvaluationArgs(
        task=args.task,
        input_path=args.input,
        output_path=args.output,
        limit=args.limit,
        judge_model=args.judge_model,
        max_retries=args.max_retries,
        retry_delay_seconds=args.retry_delay_seconds,
        thresholds=thresholds_from_env(),
        max_tokens=args.max_tokens,
        max_html_chars=args.max_html_chars,
        reasoning_effort=args.reasoning_effort,
        ids_file=args.ids_file,
        base_url=args.base_url,
        api_key_env=args.api_key_env,
    )
