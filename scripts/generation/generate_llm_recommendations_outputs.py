import argparse
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.utilities import get_recommendations_diagnosis
from scripts.tools.constants import (
    RECOMMENDATIONS_RESULTS_SUBDIR,
    DIAG_INPUT_DEFAULT,
    DIAG_LIMIT_DEFAULT,
    DIAG_MAX_RETRIES_DEFAULT,
    DIAG_MODEL_DEFAULT,
    DIAG_OUTPUT_DEFAULT,
    DIAG_RETRY_DELAY_SECONDS_DEFAULT,
    DIAG_TEMPERATURE_DEFAULT,
    EXPECTED_CATEGORIES_BY_LANGUAGE,
    EXPECTED_CATEGORIES_BY_QUESTIONNAIRE_AND_LANGUAGE,
    EXPECTED_LEVELS_BY_LANGUAGE,
    RESULTS_DIRNAME,
)
from scripts.tools.json_utils import (
    build_versioned_output_path,
    compact_model_token,
    load_json_file,
    load_jsonl_file,
    write_json_file,
)
from app.utilities.llm import MODEL as DEFAULT_MODEL
from app.utilities.llm import PROMPTS

DEFAULT_OUTPUT_BASENAME = "rec"


def resolve_bat_context(record: dict) -> dict:
    if isinstance(record.get("results"), dict):
        return record["results"]
    raise ValueError("Record does not contain a valid 'results' dictionary")


def validate_bat_context(
    bat_context: dict,
    language: str,
    record_id: int,
    questionnaire: str = "long",
) -> None:
    lang = language if language in EXPECTED_CATEGORIES_BY_LANGUAGE else "es"
    q_map = EXPECTED_CATEGORIES_BY_QUESTIONNAIRE_AND_LANGUAGE.get(
        questionnaire, EXPECTED_CATEGORIES_BY_QUESTIONNAIRE_AND_LANGUAGE["long"]
    )
    expected_categories = set(q_map[lang])
    expected_levels = set(EXPECTED_LEVELS_BY_LANGUAGE[lang])

    missing_categories = sorted(expected_categories - set(bat_context.keys()))
    if missing_categories:
        raise ValueError(
            f"Record {record_id}: missing categories in results: {', '.join(missing_categories)}"
        )

    for category in expected_categories:
        levels = bat_context.get(category)
        if not isinstance(levels, dict):
            raise ValueError(
                f"Record {record_id}: category '{category}' must contain a dictionary of levels"
            )

        missing_levels = sorted(expected_levels - set(levels.keys()))
        if missing_levels:
            raise ValueError(
                f"Record {record_id}: category '{category}' is missing levels: {', '.join(missing_levels)}"
            )


def parse_temperature_arg(raw: str) -> tuple[float | None, float | str]:
    """Parse --temperature accepting either 'native' or a non-negative float."""
    cleaned = str(raw).strip().lower()
    if cleaned in {"native", "default", "auto", ""}:
        return None, "native"
    value = float(cleaned)
    if value < 0:
        raise ValueError("--temperature must be >= 0 or 'native'")
    return value, value


def generate_recommendations_html(
    bat_context: dict,
    language: str,
    model: str,
    temperature: float | None,
    metrics_out: dict | None = None,
) -> str:
    chunks = []
    for chunk in get_recommendations_diagnosis(
        bat_context,
        language=language,
        model=model,
        temperature=temperature,
        metrics_out=metrics_out,
    ):
        chunks.append(chunk)
    return "".join(chunks).strip()


def get_service_error_message(language: str) -> str:
    lang = language if language in PROMPTS else "es"
    return PROMPTS[lang]["error"]


def generate_with_retries(
    bat_context: dict,
    language: str,
    record_id: int,
    model: str,
    temperature: float | None,
    max_retries: int,
    retry_delay_seconds: float,
    metrics_out: dict | None = None,
) -> str:
    service_error_message = get_service_error_message(language)
    for attempt in range(1, max_retries + 1):
        if metrics_out is not None:
            metrics_out.clear()
        recommendations_html = generate_recommendations_html(
            bat_context,
            language=language,
            model=model,
            temperature=temperature,
            metrics_out=metrics_out,
        )
        if recommendations_html and recommendations_html != service_error_message:
            return recommendations_html

        if attempt == max_retries:
            raise RuntimeError(
                f"Record {record_id}: recommendations generation failed after {max_retries} attempts"
            )

        print(
            f"Record {record_id}: retry {attempt}/{max_retries - 1} after service error",
            flush=True,
        )
        time.sleep(retry_delay_seconds * attempt)

    raise RuntimeError(f"Record {record_id}: recommendations generation failed unexpectedly")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate recommendations outputs with the same tool prompt and save input/output JSON."
    )
    parser.add_argument(
        "--input",
        type=str,
        default=DIAG_INPUT_DEFAULT,
        help="Path to input JSONL with synthetic BAT contexts.",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=DIAG_OUTPUT_DEFAULT,
        help=(
            "Base output name. Final file is always saved under scripts/eval_results/recommendations/ and includes model and temperature in its name."
        ),
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DIAG_LIMIT_DEFAULT,
        help="Optional max number of records to process. 0 means all.",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=DIAG_MAX_RETRIES_DEFAULT,
        help="Maximum retries per record when recommendations generation fails.",
    )
    parser.add_argument(
        "--retry-delay-seconds",
        type=float,
        default=DIAG_RETRY_DELAY_SECONDS_DEFAULT,
        help="Base delay between retries in seconds. Backoff is linear.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=DIAG_MODEL_DEFAULT or DEFAULT_MODEL,
        help="Model to use for recommendations generation.",
    )
    parser.add_argument(
        "--temperature",
        type=str,
        default="native",
        help="Sampling temperature (float >= 0) or 'native' for model-recommended sampling.",
    )
    args = parser.parse_args()

    if args.max_retries < 1:
        raise ValueError("--max-retries must be at least 1")
    if args.retry_delay_seconds < 0:
        raise ValueError("--retry-delay-seconds must be >= 0")
    api_temperature, stored_temperature = parse_temperature_arg(args.temperature)

    input_path = Path(args.input)
    output_path = build_versioned_output_path(
        output_dir=PROJECT_ROOT / RESULTS_DIRNAME / RECOMMENDATIONS_RESULTS_SUBDIR,
        output_name=args.output,
        default_base_name=DEFAULT_OUTPUT_BASENAME,
        version_tag="m",
        model=compact_model_token(args.model),
        temperature=stored_temperature,
    )

    records = load_jsonl_file(input_path)
    if args.limit > 0:
        records = records[: args.limit]

    if output_path.exists():
        loaded_outputs = load_json_file(output_path)
        if not isinstance(loaded_outputs, list):
            raise ValueError(f"Output file {output_path} must contain a JSON array")
        outputs = loaded_outputs
    else:
        outputs = []
    processed_ids = {item.get("id") for item in outputs}
    processed_durations: list[float] = []
    total = len(records)
    print(f"Loaded {len(outputs)} existing outputs from {output_path}", flush=True)

    for index, record in enumerate(records, start=1):
        record_id = record.get("id", index)
        if record_id in processed_ids:
            print(f"Skipping already processed record {record_id}", flush=True)
            continue

        bat_context = resolve_bat_context(record)
        language = record.get("language", "es")
        questionnaire = record.get("questionnaire", "long")
        validate_bat_context(bat_context, language=language, record_id=record_id, questionnaire=questionnaire)

        generation_started_perf = time.perf_counter()
        telemetry: dict = {}
        recommendations_html = generate_with_retries(
            bat_context=bat_context,
            language=language,
            record_id=record_id,
            model=args.model,
            temperature=api_temperature,
            max_retries=args.max_retries,
            retry_delay_seconds=args.retry_delay_seconds,
            metrics_out=telemetry,
        )
        generation_elapsed_seconds = round(time.perf_counter() - generation_started_perf, 6)

        outputs.append(
            {
                "id": record_id,
                "language": language,
                "profile": record.get("profile"),
                "questionnaire": record.get("questionnaire"),
                "bat_context": bat_context,
                "model": args.model,
                "temperature": stored_temperature,
                "diagnosis_html": recommendations_html,
                "generation_seconds": generation_elapsed_seconds,
                "ttft_seconds": telemetry.get("ttft_seconds"),
                "reasoning_chars": telemetry.get("reasoning_chars", 0),
                "prompt_tokens": telemetry.get("prompt_tokens"),
                "completion_tokens": telemetry.get("completion_tokens"),
            }
        )
        processed_durations.append(generation_elapsed_seconds)
        processed_ids.add(record_id)
        write_json_file(output_path, outputs)

        print(
            (
                f"Processed {index}/{total} "
                f"(id={record_id}, model={args.model}, temperature={stored_temperature}, "
                f"generation_seconds={generation_elapsed_seconds}, "
                f"ttft={telemetry.get('ttft_seconds')}, reasoning_chars={telemetry.get('reasoning_chars', 0)})"
            ),
            flush=True,
        )

    write_json_file(output_path, outputs)
    print(f"Saved {len(outputs)} recommendations outputs to {output_path}")
    if processed_durations:
        total_seconds = round(sum(processed_durations), 6)
        avg_seconds = round(total_seconds / len(processed_durations), 6)
        min_seconds = round(min(processed_durations), 6)
        max_seconds = round(max(processed_durations), 6)
        print(
            (
                "Timing summary "
                f"(processed={len(processed_durations)}, total_seconds={total_seconds}, "
                f"avg_seconds={avg_seconds}, min_seconds={min_seconds}, max_seconds={max_seconds})"
            ),
            flush=True,
        )
    else:
        print("Timing summary (processed=0)", flush=True)


if __name__ == "__main__":
    main()
