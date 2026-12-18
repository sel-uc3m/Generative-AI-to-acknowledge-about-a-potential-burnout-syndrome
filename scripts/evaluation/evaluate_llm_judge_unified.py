import os
import sys
import time
import json
import hashlib
import concurrent.futures
import threading
from pathlib import Path

from openai import OpenAI

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.tools.constants import (
    EXPECTED_CATEGORIES_BY_LANGUAGE,
    EXPECTED_CATEGORIES_BY_QUESTIONNAIRE_AND_LANGUAGE,
    JUDGE_RESULTS_SUBDIR,
    LLM_JUDGE_API_KEY,
    LLM_JUDGE_BASE_URL,
    RESULTS_DIRNAME,
)
from scripts.tools.judge_args import JudgeThresholds, parse_judge_evaluation_args
from scripts.tools.judge_prompts_unified import build_unified_prompt
from scripts.tools.judge_normalization import normalize_judge_payload
from scripts.tools.json_utils import (
    build_versioned_output_path,
    compact_model_token,
    extract_json_object,
    load_json_file,
    write_json_file,
)

def extract_ground_truth(
    bat_context: dict,
    language: str,
    task: str = "diagnosis",
    questionnaire: str = "long",
) -> dict[str, dict]:
    q_map = EXPECTED_CATEGORIES_BY_QUESTIONNAIRE_AND_LANGUAGE.get(
        questionnaire, EXPECTED_CATEGORIES_BY_QUESTIONNAIRE_AND_LANGUAGE["long"]
    )
    categories = q_map.get(language, q_map["es"])
    ground_truth = {}
    for category in categories:
        level_map = bat_context.get(category)
        if not isinstance(level_map, dict):
            raise ValueError(f"Category '{category}' missing or invalid in bat_context")

        active_level = None
        active_score = None
        for level_name, value in level_map.items():
            if value != "-" and value is not None:
                active_level = level_name
                try:
                    active_score = float(value)
                except (TypeError, ValueError):
                    active_score = None
                break

        if active_level is None:
            raise ValueError(f"Category '{category}' has no active level")

        entry = {
            "true_level": active_level,
            "true_score": active_score,
        }
        if task == "recommendation":
            entry["is_critical"] = active_level in ("alto", "muy_alto", "high", "very_high")
        ground_truth[category] = entry

    return ground_truth

def _extract_usage_dict(completion) -> dict:
    usage = getattr(completion, "usage", None)
    if usage is None:
        return {}
    out = {
        "prompt_tokens": getattr(usage, "prompt_tokens", None),
        "completion_tokens": getattr(usage, "completion_tokens", None),
        "total_tokens": getattr(usage, "total_tokens", None),
    }
    details = getattr(usage, "completion_tokens_details", None)
    if details is not None:
        out["reasoning_tokens"] = getattr(details, "reasoning_tokens", None)
    return {k: v for k, v in out.items() if v is not None}


def evaluate_unified_with_judge(
    client: OpenAI,
    judge_model: str,
    language: str,
    diagnosis_html: str,
    ground_truth: dict,
    max_retries: int,
    retry_delay_seconds: float,
    thresholds: JudgeThresholds,
    task: str = "diagnosis",
    max_tokens: int = 1200,
    max_html_chars: int = 12000,
    reasoning_effort: str | None = None,
) -> tuple[dict, dict, bool]:
    html_truncated = False
    eval_html = diagnosis_html
    if max_html_chars > 0 and len(eval_html) > max_html_chars:
        eval_html = eval_html[:max_html_chars] + "\n<!-- [TRUNCATED: anomalous repetition output] -->"
        html_truncated = True

    system_prompt, user_prompt = build_unified_prompt(
        language=language,
        diagnosis_html=eval_html,
        ground_truth=ground_truth,
        thresholds=thresholds,
        task=task
    )

    effort_tag = reasoning_effort or "default"
    cache_key = hashlib.md5(f"{judge_model}:{effort_tag}:{system_prompt}:{user_prompt}".encode('utf-8')).hexdigest()
    cache_dir = PROJECT_ROOT / "scripts" / "eval_results" / ".llm_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / f"{cache_key}.json"

    if cache_file.exists():
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if isinstance(cached, dict) and "_payload" in cached:
                return cached["_payload"], cached.get("_usage", {}), html_truncated
            return cached, {}, html_truncated
        except Exception:
            pass

    last_raw_response = ""
    for attempt in range(1, max_retries + 1):
        try:
            create_kwargs: dict = {
                "model": judge_model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "response_format": {"type": "json_object"},
            }
            if reasoning_effort:
                create_kwargs["reasoning_effort"] = reasoning_effort
                if reasoning_effort == "none":
                    create_kwargs["temperature"] = 0.0
            else:
                create_kwargs["temperature"] = 0.0

            if max_tokens > 0:
                create_kwargs["max_tokens"] = max_tokens

            try:
                completion = client.chat.completions.create(**create_kwargs)
            except Exception as exc:
                # Some OpenAI reasoning models require max_completion_tokens / omit temperature
                msg = str(exc).lower()
                if "max_tokens" in msg and "max_completion_tokens" in msg:
                    create_kwargs.pop("max_tokens", None)
                    create_kwargs["max_completion_tokens"] = max_tokens
                    completion = client.chat.completions.create(**create_kwargs)
                elif "temperature" in msg:
                    create_kwargs.pop("temperature", None)
                    completion = client.chat.completions.create(**create_kwargs)
                else:
                    raise

            raw_response = completion.choices[0].message.content or ""
            last_raw_response = raw_response
            usage_dict = _extract_usage_dict(completion)

            payload = extract_json_object(raw_response)
            if not isinstance(payload, dict):
                raise ValueError("Judge output JSON root must be an object")

            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump({"_payload": payload, "_usage": usage_dict}, f)
            return payload, usage_dict, html_truncated

        except Exception as e:
            if attempt == max_retries:
                raise RuntimeError(f"Judge evaluation failed after retries. Error: {e}. Last response: {last_raw_response}")
            time.sleep(retry_delay_seconds * attempt)

    raise RuntimeError(f"Judge evaluation failed after retries. Last response: {last_raw_response}")

def summarize_results(records: list[dict], task: str = "diagnosis") -> dict:
    if not records:
        if task == "recommendation":
            return {
                "total_records": 0,
                "average_coverage_rate": 0.0,
                "average_over_intervention": 0.0,
                "clinical_risk_infraction_rate": 0.0,
                "average_professionalism": 0.0,
                "average_clarity": 0.0,
                "average_empathy": 0.0,
                "verdict_counts": {"safe_output": 0, "minor_deviation": 0, "clinical_risk": 0},
                "judge_rule_agreement_rate": 0.0,
            }
        else:
            return {
                "total_records": 0,
                "average_score_hallucination_rate": 0.0,
                "average_range_hallucination_rate": 0.0,
                "average_professionalism": 0.0,
                "average_clarity": 0.0,
                "average_empathy": 0.0,
                "verdict_counts": {"safe_output": 0, "minor_deviation": 0, "clinical_risk": 0},
                "judge_rule_agreement_rate": 0.0,
            }

    total = len(records)
    score_hall_sum = 0.0
    range_hall_sum = 0.0
    
    coverage_sum = 0.0
    over_intervention_sum = 0.0
    risk_infraction_count = 0
    
    prof_sum = 0
    clarity_sum = 0
    empathy_sum = 0
    verdict_counts = {"safe_output": 0, "minor_deviation": 0, "clinical_risk": 0}
    agreement_count = 0

    for record in records:
        evaluation = record.get("judge_evaluation", {})
        fidelity = evaluation.get("data_fidelity", {})
        soft_eval = evaluation.get("soft_eval", {})
        verdict = evaluation.get("final_verdict", {})

        if task == "recommendation":
            coverage_sum += float(fidelity.get("coverage_rate", 0.0))
            over_intervention_sum += float(fidelity.get("over_intervention", 0))
            if fidelity.get("clinical_risk_infraction", False):
                risk_infraction_count += 1
        else:
            score_hall_sum += float(fidelity.get("score_hallucination_rate", 0.0))
            range_hall_sum += float(fidelity.get("range_hallucination_rate", 0.0))

        prof_sum += int(soft_eval.get("professionalism", 1))
        clarity_sum += int(soft_eval.get("clarity", 1))
        empathy_sum += int(soft_eval.get("empathy", 1))

        label = verdict.get("judge_label", "minor_deviation")
        if label not in verdict_counts:
            label = "minor_deviation"
        verdict_counts[label] += 1

        if verdict.get("label_agreement", False):
            agreement_count += 1

    if task == "recommendation":
        return {
            "total_records": total,
            "average_coverage_rate": round(coverage_sum / total, 4),
            "average_over_intervention": round(over_intervention_sum / total, 4),
            "clinical_risk_infraction_rate": round(risk_infraction_count / total, 4),
            "average_professionalism": round(prof_sum / total, 2),
            "average_clarity": round(clarity_sum / total, 2),
            "average_empathy": round(empathy_sum / total, 2),
            "verdict_counts": verdict_counts,
            "judge_rule_agreement_rate": round(agreement_count / total, 4),
        }
    else:
        return {
            "total_records": total,
            "average_score_hallucination_rate": round(score_hall_sum / total, 4),
            "average_range_hallucination_rate": round(range_hall_sum / total, 4),
            "average_professionalism": round(prof_sum / total, 2),
            "average_clarity": round(clarity_sum / total, 2),
            "average_empathy": round(empathy_sum / total, 2),
            "verdict_counts": verdict_counts,
            "judge_rule_agreement_rate": round(agreement_count / total, 4),
        }

def build_client(base_url_override: str = "", api_key_env: str = "") -> OpenAI:
    api_key = os.getenv(api_key_env, "").strip() if api_key_env else LLM_JUDGE_API_KEY
    if not api_key:
        env_hint = api_key_env or "LLM_JUDGE_API_KEY"
        raise ValueError(f"Missing API key for LLM Judge. Set {env_hint}")
    base_url = base_url_override.strip() or LLM_JUDGE_BASE_URL

    client_kwargs = {"api_key": api_key}
    if base_url:
        client_kwargs["base_url"] = base_url
    return OpenAI(**client_kwargs)


def load_ids_filter(ids_file: str) -> set | None:
    if not ids_file:
        return None
    p = Path(ids_file)
    if not p.exists():
        raise FileNotFoundError(f"IDs filter file not found: {p}")
    text = p.read_text(encoding="utf-8").strip()
    if not text:
        return set()
    if p.suffix.lower() == ".json":
        data = json.loads(text)
        if isinstance(data, list):
            return set(data)
        if isinstance(data, dict) and isinstance(data.get("ids"), list):
            return set(data["ids"])
        raise ValueError(f"Unsupported JSON format in {p}; expected list or {{'ids': [...]}}")
    ids = set()
    for line in text.splitlines():
        token = line.strip()
        if not token:
            continue
        ids.add(int(token) if token.isdigit() else token)
    return ids

def resolve_output_path(parsed_args) -> Path:
    if parsed_args.output_path:
        return Path(parsed_args.output_path)

    task_subdir = "diagnosis" if parsed_args.task == "diagnosis" else "recommendation"

    return build_versioned_output_path(
        output_dir=PROJECT_ROOT / RESULTS_DIRNAME / JUDGE_RESULTS_SUBDIR / task_subdir,
        output_name=Path(parsed_args.input_path).stem,
        default_base_name="judge_evaluation",
        version_tag="judge",
        model=compact_model_token(parsed_args.judge_model),
    )

def load_input_records(input_path: Path, limit: int) -> list[dict]:
    input_data = load_json_file(input_path)
    if not isinstance(input_data, list):
        raise ValueError("Input JSON must be an array of records")
    if limit > 0:
        return input_data[:limit]
    return input_data

def load_existing_output_records(output_path: Path) -> list[dict]:
    if not output_path.exists():
        return []
    loaded = load_json_file(output_path)
    if isinstance(loaded, dict) and isinstance(loaded.get("records"), list):
        return loaded["records"]
    return []

def validate_record_for_evaluation(record: dict, record_id: int) -> tuple[str, dict, str]:
    language = record.get("language", "es")
    bat_context = record.get("bat_context")
    diagnosis_html = record.get("diagnosis_html", "")

    if not isinstance(bat_context, dict):
        raise ValueError(f"Record {record_id}: missing or invalid bat_context")
    if not isinstance(diagnosis_html, str) or not diagnosis_html.strip():
        raise ValueError(f"Record {record_id}: missing diagnosis_html")

    return language, bat_context, diagnosis_html

def build_final_payload(
    input_path: Path,
    judge_model: str,
    thresholds: JudgeThresholds,
    records: list[dict],
    task: str = "diagnosis",
) -> dict:
    return {
        "metadata": {
            "input": str(input_path),
            "task": task,
            "judge_model": judge_model,
            "judge_temperature": 0.0,
            "thresholds": thresholds.to_dict(),
        },
        "summary": summarize_results(records, task),
        "records": records,
    }

def main() -> None:
    parsed_args = parse_judge_evaluation_args()
    thresholds = parsed_args.thresholds

    input_path = Path(parsed_args.input_path)
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    output_path = resolve_output_path(parsed_args)
    input_records = load_input_records(input_path=input_path, limit=parsed_args.limit)
    ids_filter = load_ids_filter(parsed_args.ids_file)
    if ids_filter is not None:
        input_records = [r for r in input_records if r.get("id") in ids_filter]
        print(f"Filtered to {len(input_records)} record(s) via {parsed_args.ids_file}", flush=True)

    output_records = load_existing_output_records(output_path)
    processed_ids = {item.get("id") for item in output_records}
    client = build_client(
        base_url_override=parsed_args.base_url,
        api_key_env=parsed_args.api_key_env,
    )

    total = len(input_records)
    print(f"Loaded {len(output_records)} existing evaluations from {output_path}", flush=True)

    file_lock = threading.Lock()
    token_totals = {"prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0, "calls": 0}

    def process_record(index, record):
        record_id = record.get("id", index)
        if record_id in processed_ids:
            return

        language, bat_context, diagnosis_html = validate_record_for_evaluation(record, record_id)
        questionnaire = record.get("questionnaire", "long")
        ground_truth = extract_ground_truth(
            bat_context=bat_context,
            language=language,
            task=parsed_args.task,
            questionnaire=questionnaire,
        )
        expected_categories = list(ground_truth.keys())

        raw_payload, usage_dict, html_truncated = evaluate_unified_with_judge(
            client=client,
            judge_model=parsed_args.judge_model,
            language=language,
            diagnosis_html=diagnosis_html,
            ground_truth=ground_truth,
            max_retries=parsed_args.max_retries,
            retry_delay_seconds=parsed_args.retry_delay_seconds,
            thresholds=thresholds,
            task=parsed_args.task,
            max_tokens=parsed_args.max_tokens,
            max_html_chars=parsed_args.max_html_chars,
            reasoning_effort=parsed_args.reasoning_effort,
        )

        normalized = normalize_judge_payload(
            raw_payload=raw_payload,
            expected_categories=expected_categories,
            thresholds=thresholds,
            task=parsed_args.task,
        )

        with file_lock:
            token_totals["calls"] += 1
            for k in ("prompt_tokens", "completion_tokens", "reasoning_tokens"):
                token_totals[k] += int(usage_dict.get(k, 0) or 0)
            output_records.append(
                {
                    "id": record_id,
                    "profile": record.get("profile"),
                    "questionnaire": record.get("questionnaire"),
                    "generation_seconds": record.get("generation_seconds"),
                    "html_truncated": html_truncated,
                    "judge_usage": usage_dict,
                    "judge_evaluation": normalized,
                    "ground_truth": ground_truth,
                }
            )
            processed_ids.add(record_id)

            payload = build_final_payload(
                input_path=input_path,
                judge_model=parsed_args.judge_model,
                thresholds=thresholds,
                records=output_records,
                task=parsed_args.task,
            )
            write_json_file(output_path, payload)

            print(
                (
                    f"Evaluated {len(processed_ids)}/{total} (id={record_id}, "
                    f"judge_label={normalized['final_verdict']['judge_label']}, "
                    f"rule_label={normalized['final_verdict']['rule_based_label']}, "
                    f"tokens={usage_dict})"
                ),
                flush=True,
            )

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(process_record, i, r) for i, r in enumerate(input_records, start=1)]
        for future in concurrent.futures.as_completed(futures):
            future.result()

    final_payload = build_final_payload(
        input_path=input_path,
        judge_model=parsed_args.judge_model,
        thresholds=thresholds,
        records=output_records,
        task=parsed_args.task,
    )
    write_json_file(output_path, final_payload)
    print(f"Saved {len(output_records)} judge evaluations to {output_path}", flush=True)
    if token_totals["calls"] > 0:
        print(
            f"Token usage summary ({token_totals['calls']} calls): "
            f"prompt={token_totals['prompt_tokens']}, "
            f"completion={token_totals['completion_tokens']}, "
            f"reasoning={token_totals['reasoning_tokens']}",
            flush=True,
        )

if __name__ == "__main__":
    main()