import argparse
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = PROJECT_ROOT / "scripts" / "evaluation" / "evaluate_llm_judge_unified.py"
INPUT_DIRS = {
    "diagnosis": PROJECT_ROOT / "scripts" / "eval_results" / "diagnosis",
    "recommendation": PROJECT_ROOT / "scripts" / "eval_results" / "recommendations",
}

def list_input_files(task: str) -> list[Path]:
    input_dir = INPUT_DIRS[task]
    if not input_dir.exists():
        raise FileNotFoundError(f"Input directory not found: {input_dir}")

    files = sorted(
        path for path in input_dir.glob("*.json")
        if path.is_file()
    )
    return files

def build_command(task: str, input_file: Path, model: str | None) -> list[str]:
    command = [
        sys.executable,
        str(SCRIPT_PATH),
        "--task",
        task,
        "--input",
        str(input_file),
    ]
    if model:
        command.extend(["--judge-model", model])
    return command

def run_file(task: str, input_file: Path, model: str | None) -> int:
    command = build_command(task, input_file, model)
    print(f"Running {input_file.name}", flush=True)
    result = subprocess.run(command, cwd=str(PROJECT_ROOT))
    return result.returncode

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", choices=["diagnosis", "recommendation"], required=True)
    parser.add_argument("--model", type=str, default=None)
    args = parser.parse_args()

    input_files = list_input_files(args.task)
    if not input_files:
        print(f"No JSON files found for task '{args.task}'.", flush=True)
        return 0

    failures = 0

    for input_file in input_files:
        return_code = run_file(args.task, input_file, args.model)
        if return_code != 0:
            failures += 1
            print(f"Failed: {input_file.name}", flush=True)

    if failures:
        print(f"Completed with {failures} failure(s).", flush=True)
        return 1

    print("All evaluations completed successfully.", flush=True)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
