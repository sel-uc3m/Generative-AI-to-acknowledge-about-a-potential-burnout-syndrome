"""Single entry-point orchestrator for the full BAT/LLM evaluation pipeline.

Stages:
  1. Synthetic BAT-33 context generation (generate_synthetic_bat_contexts.py)
  2. Local LLM generation for diagnosis & recommendations (Ollama)
  3. Automated LLM-as-a-Judge evaluation (run_all_judge_evaluations.py)
  4. Summary CSV & statistical analysis (generate_csv_summary.py, reanalyze.py, metrics.py, plot_profile_violin.py)

Examples:
  # Re-run statistical analysis & figures on existing eval_results (no LLM calls):
  python3 scripts/run_pipeline.py --only-analysis

  # Smoke test full pipeline on 5 synthetic records:
  python3 scripts/run_pipeline.py --samples 5 --limit 5

  # Full benchmark run (280 representative + 10 edge cases = 290 per config):
  python3 scripts/run_pipeline.py --samples 280
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_MODELS = (
    "gemma3:4b-it-q4_K_M",
    "granite4:3b",
    "ministral-3:3b",
)
DEFAULT_TEMPERATURES = ("0.0", "0.3", "0.5")


def run_step(description: str, cmd: list[str]) -> None:
    """Run a pipeline stage command from PROJECT_ROOT, failing fast on error."""
    print(f"\n=== {description} ===", flush=True)
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=str(PROJECT_ROOT), check=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the complete synthetic BAT generation, LLM evaluation, and analysis pipeline."
    )
    parser.add_argument(
        "--samples",
        type=int,
        default=280,
        help="Representative synthetic profiles to generate (default: 280, plus 10 edge cases).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Optional max records per model/temp during LLM generation (0 = all).",
    )
    parser.add_argument(
        "--models",
        nargs="+",
        default=list(DEFAULT_MODELS),
        help="Ollama model tags to evaluate.",
    )
    parser.add_argument(
        "--temperatures",
        nargs="+",
        default=list(DEFAULT_TEMPERATURES),
        help="Sampling temperatures to evaluate.",
    )
    parser.add_argument(
        "--judge-model",
        type=str,
        default=None,
        help="Optional override for the LLM-as-a-Judge model.",
    )
    parser.add_argument(
        "--skip-generation",
        action="store_true",
        help="Skip Stage 1 (synthetic data) and Stage 2 (Ollama generation).",
    )
    parser.add_argument(
        "--skip-judge",
        action="store_true",
        help="Skip Stage 3 (LLM-as-a-Judge evaluation).",
    )
    parser.add_argument(
        "--skip-analysis",
        action="store_true",
        help="Skip Stage 4 (CSV summary, statistical analysis, and violin plot).",
    )
    parser.add_argument(
        "--only-analysis",
        action="store_true",
        help="Shortcut for --skip-generation --skip-judge (runs Stage 4 only).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    py = sys.executable

    skip_generation = args.skip_generation or args.only_analysis
    skip_judge = args.skip_judge or args.only_analysis

    if not skip_generation:
        run_step(
            "Stage 1: Generate synthetic BAT-33 contexts",
            [
                py,
                "scripts/generation/generate_synthetic_bat_contexts.py",
                "--samples",
                str(args.samples),
            ],
        )

        for task, script in (
            ("diagnosis", "scripts/generation/generate_llm_diagnosis_outputs.py"),
            ("recommendation", "scripts/generation/generate_llm_recommendations_outputs.py"),
        ):
            for model in args.models:
                for temp in args.temperatures:
                    cmd = [
                        py,
                        script,
                        "--model",
                        model,
                        "--temperature",
                        str(temp),
                        "--limit",
                        str(args.limit),
                    ]
                    run_step(f"Stage 2 ({task}): model={model}, T={temp}", cmd)

    if not skip_judge:
        for task in ("diagnosis", "recommendation"):
            cmd = [
                py,
                "scripts/evaluation/run_all_judge_evaluations.py",
                "--task",
                task,
            ]
            if args.judge_model:
                cmd.extend(["--model", args.judge_model])
            run_step(f"Stage 3 (LLM-as-a-Judge): task={task}", cmd)

    if not args.skip_analysis:
        run_step(
            "Stage 4a: Generate judge summary CSVs",
            [py, "scripts/evaluation/generate_csv_summary.py"],
        )
        run_step(
            "Stage 4b: Deterministic verdicts, Wilson CIs & McNemar tests",
            [py, "scripts/analysis/reanalyze.py"],
        )
        run_step(
            "Stage 4c: Extract canonical metrics (metrics.json / metrics.md)",
            [py, "scripts/analysis/metrics.py", "--show"],
        )
        run_step(
            "Stage 4d: Plot synthetic profile violin figure",
            [py, "scripts/tools/plot_profile_violin.py"],
        )

    print("\nPipeline completed successfully.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
