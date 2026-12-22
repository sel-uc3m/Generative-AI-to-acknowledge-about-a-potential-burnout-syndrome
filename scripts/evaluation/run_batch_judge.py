"""Batch API LLM-as-a-Judge runner for OpenAI Batch API and Anthropic Message Batches API.

Supports 50%-discounted asynchronous batch evaluation across all v2 diagnosis & recommendation
files, plus a synchronous stratified dry-run mode (--dry-run N) to verify model IDs, JSON
validity, exact token usage, and projected USD cost before launching full batches.

Zero external SDK dependencies beyond `requests` (already in requirements.txt).

Examples:
  # 1. Synchronous 16-sample dry-run (2 per file x 8 files) for Claude Haiku 5.5:
  python3 scripts/evaluation/run_batch_judge.py --provider anthropic --model claude-haiku-5-5 --dry-run 16

  # 2. Synchronous 16-sample dry-run for GPT-6 Luna:
  python3 scripts/evaluation/run_batch_judge.py --provider openai --model gpt-6-luna --dry-run 16

  # 3. Full Tier-1 Batch API run (submits, polls, downloads, normalizes & saves):
  python3 scripts/evaluation/run_batch_judge.py --provider anthropic --model claude-haiku-5-5 --mode run
  python3 scripts/evaluation/run_batch_judge.py --provider openai --model gpt-6-luna --mode run

  # 4. Resume polling/downloading an already-submitted batch (never double-submits):
  python3 scripts/evaluation/run_batch_judge.py --resume-state scripts/eval_results/judge/_batch_jobs/<state>.json

  # 5. Tier-2 adjudication on exported divergences + calibration sample:
  python3 scripts/evaluation/run_batch_judge.py --provider openai --model gpt-6.2-sol \
      --ids-dir scripts/eval_results/judge/divergences --mode run
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.evaluation.evaluate_llm_judge_unified import (
    build_final_payload,
    extract_ground_truth,
    load_existing_output_records,
    load_ids_filter,
    validate_record_for_evaluation,
)
from scripts.tools.constants import JUDGE_RESULTS_SUBDIR, RESULTS_DIRNAME
from scripts.tools.env_utils import load_dotenv_file
from scripts.tools.judge_args import JudgeThresholds, thresholds_from_env
from scripts.tools.judge_normalization import normalize_judge_payload
from scripts.tools.judge_prompts_unified import build_unified_prompt
from scripts.tools.json_utils import (
    build_versioned_output_path,
    compact_model_token,
    extract_json_object,
    load_json_file,
    write_json_file,
)

load_dotenv_file(PROJECT_ROOT / ".env")

ANTHROPIC_VERSION = "2023-06-01"

# Standard USD per 1M tokens: (input_per_1m, output_per_1m). Batch API applies 0.5x.
MODEL_PRICING_STD: dict[str, tuple[float, float]] = {
    "gpt-6-luna": (0.10, 0.50),
    "gpt-6.2-sol": (2.00, 10.00),
    "gpt-6-sol": (2.00, 10.00),
    "gpt-6.1-sol": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (3.00, 15.00),
    "claude-sonnet-5-6": (3.00, 15.00),
}


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int, batch: bool = True) -> float | None:
    rates = MODEL_PRICING_STD.get(model)
    if not rates:
        for k, v in MODEL_PRICING_STD.items():
            if model.startswith(k):
                rates = v
                break
    if not rates:
        return None
    in_rate, out_rate = rates
    mult = 0.5 if batch else 1.0
    return ((input_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate) * mult


def discover_input_files(eval_dir: Path, tasks: list[str], file_glob: str) -> list[tuple[str, Path]]:
    discovered: list[tuple[str, Path]] = []
    for task in tasks:
        subdir = "diagnosis" if task == "diagnosis" else "recommendations"
        d = eval_dir / subdir
        if not d.exists():
            continue
        for p in sorted(d.glob(file_glob)):
            discovered.append((task, p))
    return discovered


def resolve_judge_output_path(eval_dir: Path, task: str, input_path: Path, model: str) -> Path:
    task_subdir = "diagnosis" if task == "diagnosis" else "recommendation"
    return build_versioned_output_path(
        output_dir=eval_dir / JUDGE_RESULTS_SUBDIR / task_subdir,
        output_name=input_path.stem,
        default_base_name="judge_evaluation",
        version_tag="judge",
        model=compact_model_token(model),
    )


def enforce_ground_truth_critical_flags(raw_payload: dict, ground_truth: dict, task: str) -> dict:
    """Guarantee deterministic is_critical flags from BAT ground truth on recommendation evaluations."""
    if task != "recommendation" or not isinstance(raw_payload, dict):
        return raw_payload
    df = raw_payload.get("data_fidelity")
    if not isinstance(df, dict):
        df = {}
        raw_payload["data_fidelity"] = df
    dims = df.get("dimensions")
    if not isinstance(dims, dict):
        dims = {}
        df["dimensions"] = dims
    for cat, gt_info in ground_truth.items():
        if cat in ("total_score", "puntuacion_total"):
            continue
        is_crit = bool(gt_info.get("is_critical", False))
        entry = dims.get(cat)
        if isinstance(entry, dict):
            entry["is_critical"] = is_crit
        elif is_crit:
            dims[cat] = {"is_critical": True, "addressed": False, "evidence": ""}
    return raw_payload


def prepare_request_items(
    eval_dir: Path,
    files: list[tuple[str, Path]],
    model: str,
    thresholds: JudgeThresholds,
    max_html_chars: int,
    ids_dir: Path | None = None,
    skip_existing: bool = True,
) -> list[dict]:
    items: list[dict] = []
    for file_idx, (task, input_path) in enumerate(files):
        stem = input_path.stem
        out_path = resolve_judge_output_path(eval_dir, task, input_path, model)

        ids_filter: set | None = None
        if ids_dir is not None:
            cand = ids_dir / task / f"{stem}.json"
            if not cand.exists():
                continue
            ids_filter = load_ids_filter(str(cand))
            if not ids_filter:
                continue

        processed_ids: set = set()
        if skip_existing and out_path.exists():
            processed_ids = {r.get("id") for r in load_existing_output_records(out_path)}

        raw_records = load_json_file(input_path)
        if not isinstance(raw_records, list):
            raise ValueError(f"Expected JSON array in {input_path}")

        t_prefix = "d" if task == "diagnosis" else "r"
        for idx, rec in enumerate(raw_records, start=1):
            rec_id = rec.get("id", idx)
            if ids_filter is not None and rec_id not in ids_filter:
                continue
            if rec_id in processed_ids:
                continue

            language, bat_context, diagnosis_html = validate_record_for_evaluation(rec, rec_id)
            questionnaire = rec.get("questionnaire", "long")
            ground_truth = extract_ground_truth(
                bat_context=bat_context,
                language=language,
                task=task,
                questionnaire=questionnaire,
            )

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
                task=task,
            )

            # Strictly matches ^[a-zA-Z0-9_-]{1,64}$ for Anthropic & OpenAI compatibility.
            custom_id = f"{t_prefix}_{file_idx}_{rec_id}"
            items.append(
                {
                    "custom_id": custom_id,
                    "task": task,
                    "input_path": str(input_path),
                    "stem": stem,
                    "output_path": str(out_path),
                    "record_id": rec_id,
                    "profile": rec.get("profile"),
                    "questionnaire": questionnaire,
                    "generation_seconds": rec.get("generation_seconds"),
                    "html_truncated": html_truncated,
                    "expected_categories": list(ground_truth.keys()),
                    "ground_truth": ground_truth,
                    "system_prompt": system_prompt,
                    "user_prompt": user_prompt,
                }
            )
    return items


def build_openai_body(
    model: str,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int,
    reasoning_effort: str | None,
) -> dict:
    body: dict = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "response_format": {"type": "json_object"},
        "max_completion_tokens": max_tokens,
    }
    if reasoning_effort:
        body["reasoning_effort"] = reasoning_effort
        if reasoning_effort == "none":
            body["temperature"] = 0.0
    return body


def build_anthropic_params(
    model: str,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int,
    reasoning_effort: str | None,
) -> dict:
    params: dict = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system_prompt,
        "messages": [
            {"role": "user", "content": user_prompt},
        ],
    }
    if reasoning_effort == "none":
        params["thinking"] = {"type": "disabled"}
        params["temperature"] = 0.0
    elif reasoning_effort:
        params["thinking"] = {"type": "adaptive"}
        params["output_config"] = {"effort": reasoning_effort}
    return params


def parse_openai_response(resp_body: dict) -> tuple[str, dict]:
    choices = resp_body.get("choices") or []
    content = ""
    finish_reason = None
    if choices:
        content = (choices[0].get("message") or {}).get("content") or ""
        finish_reason = choices[0].get("finish_reason")
    usage_raw = resp_body.get("usage") or {}
    usage = {
        "input_tokens": int(usage_raw.get("prompt_tokens") or 0),
        "output_tokens": int(usage_raw.get("completion_tokens") or 0),
        "total_tokens": int(usage_raw.get("total_tokens") or 0),
    }
    details = usage_raw.get("completion_tokens_details") or {}
    if details.get("reasoning_tokens") is not None:
        usage["reasoning_tokens"] = int(details["reasoning_tokens"])
    p_details = usage_raw.get("prompt_tokens_details") or {}
    if p_details.get("cached_tokens"):
        usage["cached_input_tokens"] = int(p_details["cached_tokens"])
    if finish_reason:
        usage["finish_reason"] = finish_reason
    return content, usage


def parse_anthropic_response(msg_body: dict) -> tuple[str, dict]:
    blocks = msg_body.get("content") or []
    text_parts = []
    thinking_chars = 0
    for blk in blocks:
        btype = blk.get("type")
        if btype == "text":
            text_parts.append(blk.get("text") or "")
        elif btype == "thinking":
            thinking_chars += len(blk.get("thinking") or "")
    usage_raw = msg_body.get("usage") or {}
    usage = {
        "input_tokens": int(usage_raw.get("input_tokens") or 0),
        "output_tokens": int(usage_raw.get("output_tokens") or 0),
        "cache_read_input_tokens": int(usage_raw.get("cache_read_input_tokens") or 0),
        "cache_creation_input_tokens": int(usage_raw.get("cache_creation_input_tokens") or 0),
        "thinking_chars": thinking_chars,
        "stop_reason": msg_body.get("stop_reason"),
    }
    return "\n".join(text_parts), usage


def call_sync_single(
    provider: str,
    api_key: str,
    model: str,
    item: dict,
    max_tokens: int,
    reasoning_effort: str | None,
    timeout: int = 120,
) -> tuple[str, dict]:
    if provider == "openai":
        body = build_openai_body(
            model=model,
            system_prompt=item["system_prompt"],
            user_prompt=item["user_prompt"],
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
        )
        r = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=body,
            timeout=timeout,
        )
        if r.status_code >= 400:
            raise RuntimeError(f"OpenAI HTTP {r.status_code}: {r.text[:600]}")
        return parse_openai_response(r.json())

    params = build_anthropic_params(
        model=model,
        system_prompt=item["system_prompt"],
        user_prompt=item["user_prompt"],
        max_tokens=max_tokens,
        reasoning_effort=reasoning_effort,
    )
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "Content-Type": "application/json",
        },
        json=params,
        timeout=timeout,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"Anthropic HTTP {r.status_code}: {r.text[:600]}")
    return parse_anthropic_response(r.json())


def select_stratified_sample(items: list[dict], n: int) -> list[dict]:
    if n <= 0 or n >= len(items):
        return items
    by_group: dict[tuple[str, str], list[dict]] = {}
    for it in items:
        by_group.setdefault((it["task"], it["stem"]), []).append(it)
    groups = [by_group[k] for k in sorted(by_group)]
    selected: list[dict] = []
    idx = 0
    while len(selected) < n:
        progressed = False
        for g in groups:
            if idx < len(g) and len(selected) < n:
                selected.append(g[idx])
                progressed = True
        if not progressed:
            break
        idx += 1
    return selected


def run_dry_run(
    provider: str,
    api_key: str,
    model: str,
    all_items: list[dict],
    n: int,
    max_tokens: int,
    reasoning_effort: str | None,
    thresholds: JudgeThresholds,
    eval_dir: Path,
) -> int:
    sample = select_stratified_sample(all_items, n)
    print(
        f"[DRY-RUN] provider={provider} model={model} effort={reasoning_effort} "
        f"max_tokens={max_tokens} sample={len(sample)}/{len(all_items)}",
        flush=True,
    )

    results = []
    failures = []
    tot_in = 0
    tot_out = 0
    tot_reason = 0
    verdict_counts: dict[str, int] = {}

    def _run_one(item: dict):
        t0 = time.time()
        raw_text, usage = call_sync_single(
            provider=provider,
            api_key=api_key,
            model=model,
            item=item,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
        )
        elapsed = round(time.time() - t0, 2)
        payload = extract_json_object(raw_text)
        payload = enforce_ground_truth_critical_flags(payload, item["ground_truth"], item["task"])
        normalized = normalize_judge_payload(
            raw_payload=payload,
            expected_categories=item["expected_categories"],
            thresholds=thresholds,
            task=item["task"],
        )
        return item, usage, normalized, elapsed

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(_run_one, it) for it in sample]
        for fut in concurrent.futures.as_completed(futs):
            try:
                it, usage, norm, elapsed = fut.result()
                tot_in += usage.get("input_tokens", 0)
                tot_out += usage.get("output_tokens", 0)
                tot_reason += usage.get("reasoning_tokens", 0)
                lbl = norm["final_verdict"]["rule_based_label"]
                verdict_counts[lbl] = verdict_counts.get(lbl, 0) + 1
                results.append(
                    {
                        "custom_id": it["custom_id"],
                        "task": it["task"],
                        "stem": it["stem"],
                        "record_id": it["record_id"],
                        "elapsed_s": elapsed,
                        "usage": usage,
                        "judge_label": norm["final_verdict"]["judge_label"],
                        "rule_label": lbl,
                        "agreement": norm["final_verdict"]["label_agreement"],
                    }
                )
                print(
                    f"  OK {it['custom_id']:10s} ({it['task'][:4]}/{it['stem']}) "
                    f"in={usage.get('input_tokens', 0):4d} out={usage.get('output_tokens', 0):4d} "
                    f"reason={usage.get('reasoning_tokens', 0):4d} "
                    f"rule={lbl:15s} ({elapsed}s)",
                    flush=True,
                )
            except Exception as exc:
                failures.append(str(exc))
                print(f"  FAIL: {exc}", flush=True)

    ok_n = len(results)
    print("\n=== DRY-RUN SUMMARY ===")
    print(f"Succeeded: {ok_n}/{len(sample)} | Failed: {len(failures)}")
    if ok_n > 0:
        avg_in = tot_in / ok_n
        avg_out = tot_out / ok_n
        avg_reason = tot_reason / ok_n
        std_cost = estimate_cost_usd(model, tot_in, tot_out, batch=False)
        proj_in = int(avg_in * len(all_items))
        proj_out = int(avg_out * len(all_items))
        proj_batch = estimate_cost_usd(model, proj_in, proj_out, batch=True)
        proj_std = estimate_cost_usd(model, proj_in, proj_out, batch=False)
        print(f"Avg tokens/call : input={avg_in:.1f}, output={avg_out:.1f} (reasoning={avg_reason:.1f})")
        print(f"Verdict dist    : {verdict_counts}")
        if std_cost is not None:
            print(f"Dry-run spend   : ${std_cost:.4f} USD (standard API)")
        if proj_batch is not None:
            print(
                f"Projected FULL ({len(all_items)} items): "
                f"in={proj_in:,} tok, out={proj_out:,} tok -> "
                f"BATCH (-50%): ${proj_batch:.2f} USD  (Standard: ${proj_std:.2f} USD)"
            )

    dry_dir = eval_dir / JUDGE_RESULTS_SUBDIR / "_dry_run"
    dry_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_file = dry_dir / f"dryrun_{provider}_{compact_model_token(model)}_{ts}.json"
    write_json_file(
        out_file,
        {
            "provider": provider,
            "model": model,
            "reasoning_effort": reasoning_effort,
            "max_tokens": max_tokens,
            "sample_n": len(sample),
            "full_pool_n": len(all_items),
            "succeeded": ok_n,
            "failed": len(failures),
            "total_input_tokens": tot_in,
            "total_output_tokens": tot_out,
            "total_reasoning_tokens": tot_reason,
            "verdict_counts": verdict_counts,
            "results": results,
            "failures": failures,
        },
    )
    print(f"Saved dry-run report to {out_file}")
    return 0 if not failures else 1


def submit_openai_batch(
    api_key: str,
    model: str,
    items: list[dict],
    max_tokens: int,
    reasoning_effort: str | None,
    job_dir: Path,
    job_tag: str,
) -> dict:
    jsonl_path = job_dir / f"{job_tag}_requests.jsonl"
    with open(jsonl_path, "w", encoding="utf-8") as f:
        for it in items:
            line = {
                "custom_id": it["custom_id"],
                "method": "POST",
                "url": "/v1/chat/completions",
                "body": build_openai_body(
                    model=model,
                    system_prompt=it["system_prompt"],
                    user_prompt=it["user_prompt"],
                    max_tokens=max_tokens,
                    reasoning_effort=reasoning_effort,
                ),
            }
            f.write(json.dumps(line, ensure_ascii=False) + "\n")

    headers = {"Authorization": f"Bearer {api_key}"}
    with open(jsonl_path, "rb") as f:
        up = requests.post(
            "https://api.openai.com/v1/files",
            headers=headers,
            files={"file": (jsonl_path.name, f, "application/jsonl")},
            data={"purpose": "batch"},
            timeout=180,
        )
    if up.status_code >= 400:
        raise RuntimeError(f"OpenAI file upload failed HTTP {up.status_code}: {up.text[:600]}")
    input_file_id = up.json()["id"]

    cr = requests.post(
        "https://api.openai.com/v1/batches",
        headers={**headers, "Content-Type": "application/json"},
        json={
            "input_file_id": input_file_id,
            "endpoint": "/v1/chat/completions",
            "completion_window": "24h",
            "metadata": {"job_tag": job_tag, "model": model},
        },
        timeout=60,
    )
    if cr.status_code >= 400:
        raise RuntimeError(f"OpenAI batch create failed HTTP {cr.status_code}: {cr.text[:600]}")
    batch_obj = cr.json()
    return {
        "batch_id": batch_obj["id"],
        "input_file_id": input_file_id,
        "requests_jsonl": str(jsonl_path),
        "status": batch_obj.get("status"),
    }


def submit_anthropic_batch(
    api_key: str,
    model: str,
    items: list[dict],
    max_tokens: int,
    reasoning_effort: str | None,
) -> dict:
    payload = {
        "requests": [
            {
                "custom_id": it["custom_id"],
                "params": build_anthropic_params(
                    model=model,
                    system_prompt=it["system_prompt"],
                    user_prompt=it["user_prompt"],
                    max_tokens=max_tokens,
                    reasoning_effort=reasoning_effort,
                ),
            }
            for it in items
        ]
    }
    r = requests.post(
        "https://api.anthropic.com/v1/messages/batches",
        headers={
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=180,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"Anthropic batch create failed HTTP {r.status_code}: {r.text[:600]}")
    batch_obj = r.json()
    return {
        "batch_id": batch_obj["id"],
        "status": batch_obj.get("processing_status"),
    }


def poll_until_done(provider: str, api_key: str, batch_id: str, poll_seconds: int) -> dict:
    while True:
        if provider == "openai":
            r = requests.get(
                f"https://api.openai.com/v1/batches/{batch_id}",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=60,
            )
            if r.status_code >= 400:
                raise RuntimeError(f"OpenAI batch status HTTP {r.status_code}: {r.text[:400]}")
            obj = r.json()
            status = obj.get("status")
            rc = obj.get("request_counts") or {}
            ts = datetime.now(timezone.utc).strftime("%H:%M:%SZ")
            print(
                f"[{ts}] OpenAI batch {batch_id}: status={status} "
                f"completed={rc.get('completed', 0)}/{rc.get('total', 0)} failed={rc.get('failed', 0)}",
                flush=True,
            )
            if status in {"completed", "failed", "expired", "cancelled"}:
                return obj
        else:
            r = requests.get(
                f"https://api.anthropic.com/v1/messages/batches/{batch_id}",
                headers={"x-api-key": api_key, "anthropic-version": ANTHROPIC_VERSION},
                timeout=60,
            )
            if r.status_code >= 400:
                raise RuntimeError(f"Anthropic batch status HTTP {r.status_code}: {r.text[:400]}")
            obj = r.json()
            status = obj.get("processing_status")
            rc = obj.get("request_counts") or {}
            ts = datetime.now(timezone.utc).strftime("%H:%M:%SZ")
            print(
                f"[{ts}] Anthropic batch {batch_id}: status={status} "
                f"succeeded={rc.get('succeeded', 0)} processing={rc.get('processing', 0)} "
                f"errored={rc.get('errored', 0)} expired={rc.get('expired', 0)}",
                flush=True,
            )
            if status == "ended":
                return obj
        time.sleep(poll_seconds)


def download_and_ingest_batch(
    provider: str,
    api_key: str,
    model: str,
    batch_obj: dict,
    manifest: dict[str, dict],
    thresholds: JudgeThresholds,
    job_dir: Path,
    job_tag: str,
    retry_failed_sync: bool,
    max_tokens: int,
    reasoning_effort: str | None,
) -> int:
    raw_lines: list[str] = []
    if provider == "openai":
        out_fid = batch_obj.get("output_file_id")
        err_fid = batch_obj.get("error_file_id")
        if out_fid:
            r = requests.get(
                f"https://api.openai.com/v1/files/{out_fid}/content",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=300,
            )
            r.raise_for_status()
            (job_dir / f"{job_tag}_results.jsonl").write_text(r.text, encoding="utf-8")
            raw_lines = [ln for ln in r.text.splitlines() if ln.strip()]
        if err_fid:
            er = requests.get(
                f"https://api.openai.com/v1/files/{err_fid}/content",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=300,
            )
            if er.status_code == 200:
                (job_dir / f"{job_tag}_errors.jsonl").write_text(er.text, encoding="utf-8")
    else:
        results_url = batch_obj.get("results_url")
        if not results_url:
            raise RuntimeError(f"Anthropic batch ended without results_url: {batch_obj}")
        r = requests.get(
            results_url,
            headers={"x-api-key": api_key, "anthropic-version": ANTHROPIC_VERSION},
            timeout=300,
        )
        r.raise_for_status()
        (job_dir / f"{job_tag}_results.jsonl").write_text(r.text, encoding="utf-8")
        raw_lines = [ln for ln in r.text.splitlines() if ln.strip()]

    parsed_by_cid: dict[str, tuple[str, dict]] = {}
    failures: dict[str, str] = {}

    for line in raw_lines:
        row = json.loads(line)
        cid = row.get("custom_id", "")
        if provider == "openai":
            err = row.get("error")
            resp = row.get("response") or {}
            if err or resp.get("status_code") != 200:
                failures[cid] = f"OpenAI batch item error: {err or resp.get('status_code')}"
                continue
            parsed_by_cid[cid] = parse_openai_response(resp.get("body") or {})
        else:
            res = row.get("result") or {}
            if res.get("type") != "succeeded":
                failures[cid] = f"Anthropic batch item {res.get('type')}: {res.get('error')}"
                continue
            parsed_by_cid[cid] = parse_anthropic_response(res.get("message") or {})

    # Group normalized records by output_path so we write each output file cleanly once
    by_output: dict[str, list[dict]] = {}
    meta_by_output: dict[str, tuple[str, str]] = {}  # output_path -> (input_path, task)
    tot_in = 0
    tot_out = 0
    tot_reason = 0

    for cid, meta in manifest.items():
        meta_by_output[meta["output_path"]] = (meta["input_path"], meta["task"])
        if cid not in parsed_by_cid:
            failures.setdefault(cid, "Missing from batch results")
            continue
        raw_text, usage = parsed_by_cid[cid]
        try:
            raw_payload = extract_json_object(raw_text)
            raw_payload = enforce_ground_truth_critical_flags(raw_payload, meta["ground_truth"], meta["task"])
            normalized = normalize_judge_payload(
                raw_payload=raw_payload,
                expected_categories=meta["expected_categories"],
                thresholds=thresholds,
                task=meta["task"],
            )
        except Exception as exc:
            failures[cid] = f"JSON/normalization error: {exc} | raw={raw_text[:200]}"
            continue

        tot_in += usage.get("input_tokens", 0)
        tot_out += usage.get("output_tokens", 0)
        tot_reason += usage.get("reasoning_tokens", 0)
        by_output.setdefault(meta["output_path"], []).append(
            {
                "id": meta["record_id"],
                "profile": meta["profile"],
                "questionnaire": meta["questionnaire"],
                "generation_seconds": meta["generation_seconds"],
                "html_truncated": meta["html_truncated"],
                "judge_usage": usage,
                "judge_evaluation": normalized,
                "ground_truth": meta["ground_truth"],
            }
        )

    # Optional automatic sync retry for a small number of failed items (<= 30)
    if failures and retry_failed_sync and len(failures) <= 30:
        print(f"Retrying {len(failures)} failed item(s) synchronously...", flush=True)
        for cid in list(failures.keys()):
            meta = manifest[cid]
            try:
                raw_text, usage = call_sync_single(
                    provider=provider,
                    api_key=api_key,
                    model=model,
                    item=meta,
                    max_tokens=max_tokens,
                    reasoning_effort=reasoning_effort,
                )
                raw_payload = extract_json_object(raw_text)
                raw_payload = enforce_ground_truth_critical_flags(raw_payload, meta["ground_truth"], meta["task"])
                normalized = normalize_judge_payload(
                    raw_payload=raw_payload,
                    expected_categories=meta["expected_categories"],
                    thresholds=thresholds,
                    task=meta["task"],
                )
                tot_in += usage.get("input_tokens", 0)
                tot_out += usage.get("output_tokens", 0)
                tot_reason += usage.get("reasoning_tokens", 0)
                by_output.setdefault(meta["output_path"], []).append(
                    {
                        "id": meta["record_id"],
                        "profile": meta["profile"],
                        "questionnaire": meta["questionnaire"],
                        "generation_seconds": meta["generation_seconds"],
                        "html_truncated": meta["html_truncated"],
                        "judge_usage": usage,
                        "judge_evaluation": normalized,
                        "ground_truth": meta["ground_truth"],
                    }
                )
                del failures[cid]
                print(f"  Recovered {cid} via sync retry", flush=True)
            except Exception as exc:
                failures[cid] = f"Sync retry failed: {exc}"

    total_written = 0
    for out_path_str, new_records in sorted(by_output.items()):
        out_path = Path(out_path_str)
        input_path_str, task = meta_by_output[out_path_str]
        existing = load_existing_output_records(out_path)
        merged_map = {r["id"]: r for r in existing}
        for r in new_records:
            merged_map[r["id"]] = r
        merged_list = [merged_map[k] for k in sorted(merged_map)]
        payload = build_final_payload(
            input_path=Path(input_path_str),
            judge_model=model,
            thresholds=thresholds,
            records=merged_list,
            task=task,
        )
        write_json_file(out_path, payload)
        total_written += len(new_records)
        print(
            f"Saved {out_path.name}: +{len(new_records)} new (total={len(merged_list)}) "
            f"verdicts={payload['summary']['verdict_counts']}",
            flush=True,
        )

    batch_cost = estimate_cost_usd(model, tot_in, tot_out, batch=True)
    print("\n=== BATCH INGESTION SUMMARY ===")
    print(f"Provider/Model  : {provider} / {model}")
    print(f"Written records : {total_written}/{len(manifest)} | Remaining failures: {len(failures)}")
    print(f"Total tokens    : input={tot_in:,}, output={tot_out:,}, reasoning={tot_reason:,}")
    if batch_cost is not None:
        print(f"Estimated cost  : ${batch_cost:.4f} USD (Batch -50% rates)")

    if failures:
        fail_path = job_dir / f"{job_tag}_failures.json"
        write_json_file(fail_path, failures)
        print(f"Saved {len(failures)} failure(s) to {fail_path}")
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="OpenAI & Anthropic Batch API LLM-as-a-Judge runner.")
    parser.add_argument("--provider", choices=["openai", "anthropic"], help="API provider.")
    parser.add_argument("--model", type=str, help="Exact API model ID (e.g. claude-haiku-5-5, gpt-6-luna, gpt-6.2-sol).")
    parser.add_argument("--mode", choices=["submit", "run"], default="run", help="submit-only or submit+poll+ingest.")
    parser.add_argument("--resume-state", type=str, default="", help="Resume polling/ingesting an existing batch state JSON.")
    parser.add_argument("--dry-run", type=int, default=0, help="Run N stratified samples synchronously and project Batch USD cost.")
    parser.add_argument("--tasks", nargs="+", choices=["diagnosis", "recommendation"], default=["diagnosis", "recommendation"])
    parser.add_argument("--glob", type=str, default="diag__m_*__t_native.json", help="Glob pattern for generation files.")
    parser.add_argument("--ids-dir", type=str, default="", help="Directory of Tier-2 divergence ID lists (<dir>/<task>/<stem>.json).")
    parser.add_argument("--eval-dir", type=str, default=str(PROJECT_ROOT / RESULTS_DIRNAME))
    parser.add_argument("--max-tokens", type=int, default=4096, help="Total output cap (thinking + JSON).")
    parser.add_argument("--max-html-chars", type=int, default=12000, help="Truncate anomalous HTML outputs above this char limit.")
    parser.add_argument(
        "--reasoning-effort",
        type=str,
        default="low",
        choices=["none", "low", "medium", "high"],
        help="Reasoning effort (low recommended for balanced fidelity + cost).",
    )
    parser.add_argument("--poll-seconds", type=int, default=30, help="Polling interval in seconds.")
    parser.add_argument("--no-retry-failed-sync", action="store_true", help="Disable automatic sync retry of <=30 failed items.")
    args = parser.parse_args()

    eval_dir = Path(args.eval_dir)
    thresholds = thresholds_from_env()
    job_dir = eval_dir / JUDGE_RESULTS_SUBDIR / "_batch_jobs"
    job_dir.mkdir(parents=True, exist_ok=True)

    # Resume mode
    if args.resume_state:
        state_path = Path(args.resume_state)
        state = load_json_file(state_path)
        provider = state["provider"]
        model = state["model"]
        api_key = os.getenv("OPENAI_API_KEY" if provider == "openai" else "ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            raise ValueError(f"Missing API key env var for {provider}")
        manifest = load_json_file(Path(state["manifest_path"]))
        batch_obj = poll_until_done(provider, api_key, state["batch_id"], args.poll_seconds)
        state["final_batch_status"] = batch_obj.get("status") or batch_obj.get("processing_status")
        write_json_file(state_path, state)
        return download_and_ingest_batch(
            provider=provider,
            api_key=api_key,
            model=model,
            batch_obj=batch_obj,
            manifest=manifest,
            thresholds=thresholds,
            job_dir=job_dir,
            job_tag=state["job_tag"],
            retry_failed_sync=not args.no_retry_failed_sync,
            max_tokens=state.get("max_tokens", args.max_tokens),
            reasoning_effort=state.get("reasoning_effort", args.reasoning_effort),
        )

    if not args.provider or not args.model:
        parser.error("--provider and --model are required unless --resume-state is provided")

    env_var = "OPENAI_API_KEY" if args.provider == "openai" else "ANTHROPIC_API_KEY"
    api_key = os.getenv(env_var, "").strip()
    if not api_key:
        raise ValueError(f"Missing {env_var} in environment or .env")

    files = discover_input_files(eval_dir, args.tasks, args.glob)
    if not files:
        raise FileNotFoundError(f"No files matched {args.glob} under {eval_dir}")

    ids_dir = Path(args.ids_dir) if args.ids_dir else None
    items = prepare_request_items(
        eval_dir=eval_dir,
        files=files,
        model=args.model,
        thresholds=thresholds,
        max_html_chars=args.max_html_chars,
        ids_dir=ids_dir,
        skip_existing=(args.dry_run == 0),
    )

    if not items:
        print(f"Nothing to evaluate for {args.provider}/{args.model} (all records already processed).")
        return 0

    if args.dry_run > 0:
        return run_dry_run(
            provider=args.provider,
            api_key=api_key,
            model=args.model,
            all_items=items,
            n=args.dry_run,
            max_tokens=args.max_tokens,
            reasoning_effort=args.reasoning_effort,
            thresholds=thresholds,
            eval_dir=eval_dir,
        )

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    tier_tag = "tier2" if ids_dir else "full"
    job_tag = f"{args.provider}_{compact_model_token(args.model)}_{tier_tag}_{ts}"
    manifest_path = job_dir / f"{job_tag}_manifest.json"
    manifest = {it["custom_id"]: it for it in items}
    write_json_file(manifest_path, manifest)

    print(
        f"Submitting {len(items)} requests to {args.provider} Batch API "
        f"(model={args.model}, effort={args.reasoning_effort}, max_tokens={args.max_tokens})...",
        flush=True,
    )
    if args.provider == "openai":
        sub = submit_openai_batch(
            api_key=api_key,
            model=args.model,
            items=items,
            max_tokens=args.max_tokens,
            reasoning_effort=args.reasoning_effort,
            job_dir=job_dir,
            job_tag=job_tag,
        )
    else:
        sub = submit_anthropic_batch(
            api_key=api_key,
            model=args.model,
            items=items,
            max_tokens=args.max_tokens,
            reasoning_effort=args.reasoning_effort,
        )

    state_path = job_dir / f"{job_tag}_state.json"
    state = {
        "job_tag": job_tag,
        "provider": args.provider,
        "model": args.model,
        "reasoning_effort": args.reasoning_effort,
        "max_tokens": args.max_tokens,
        "request_count": len(items),
        "manifest_path": str(manifest_path),
        "submitted_at_utc": ts,
        **sub,
    }
    write_json_file(state_path, state)
    print(f"Batch submitted! batch_id={sub['batch_id']} | state={state_path}", flush=True)

    if args.mode == "submit":
        print(f"To poll & ingest later, run:\n  python3 scripts/evaluation/run_batch_judge.py --resume-state {state_path}")
        return 0

    batch_obj = poll_until_done(args.provider, api_key, sub["batch_id"], args.poll_seconds)
    state["final_batch_status"] = batch_obj.get("status") or batch_obj.get("processing_status")
    write_json_file(state_path, state)
    return download_and_ingest_batch(
        provider=args.provider,
        api_key=api_key,
        model=args.model,
        batch_obj=batch_obj,
        manifest=manifest,
        thresholds=thresholds,
        job_dir=job_dir,
        job_tag=job_tag,
        retry_failed_sync=not args.no_retry_failed_sync,
        max_tokens=args.max_tokens,
        reasoning_effort=args.reasoning_effort,
    )


if __name__ == "__main__":
    raise SystemExit(main())
