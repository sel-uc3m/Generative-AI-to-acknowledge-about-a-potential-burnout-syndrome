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

def build_command(task: str, input_file: Path, args: argparse.Namespace) -> list[str]:
    command = [
        sys.executable,
        str(SCRIPT_PATH),
        "--task",
        task,
        "--input",
        str(input_file),
    ]
    if args.model:
        command.extend(["--judge-model", args.model])
    if args.limit:
        command.extend(["--limit", str(args.limit)])
    if args.max_tokens is not None:
        command.extend(["--max-tokens", str(args.max_tokens)])
    if args.max_html_chars is not None:
        command.extend(["--max-html-chars", str(args.max_html_chars)])
    if args.reasoning_effort:
        command.extend(["--reasoning-effort", args.reasoning_effort])
    if args.base_url:
        command.extend(["--base-url", args.base_url])
    if args.api_key_env:
        command.extend(["--api-key-env", args.api_key_env])
    if args.ids_dir:
        ids_file = Path(args.ids_dir) / f"{input_file.stem}.json"
        if ids_file.exists():
            command.extend(["--ids-file", str(ids_file)])
    return command

def run_file(task: str, input_file: Path, args: argparse.Namespace) -> int:
    if args.ids_dir:
        ids_file = Path(args.ids_dir) / f"{input_file.stem}.json"
        if not ids_file.exists():
            print(f"Skipping {input_file.name} (no IDs file at {ids_file})", flush=True)
            return 0
    command = build_command(task, input_file, args)
    print(f"Running {input_file.name}", flush=True)
    result = subprocess.run(command, cwd=str(PROJECT_ROOT))
    return result.returncode

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", choices=["diagnosis", "recommendation"], required=True)
    parser.add_argument("--model", type=str, default=None)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--max-tokens", type=int, default=None)
    parser.add_argument("--max-html-chars", type=int, default=None)
    parser.add_argument("--reasoning-effort", type=str, choices=["none", "low", "medium", "high"], default=None)
    parser.add_argument("--base-url", type=str, default="")
    parser.add_argument("--api-key-env", type=str, default="")
    parser.add_argument("--ids-dir", type=str, default="", help="Optional directory containing <input_stem>.json ID lists (e.g. divergences).")
    args = parser.parse_args()

    input_files = list_input_files(args.task)
    if not input_files:
        print(f"No JSON files found for task '{args.task}'.", flush=True)
        return 0

    failures = 0

    for input_file in input_files:
        return_code = run_file(args.task, input_file, args)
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
