# Quick Guide: Re-running the Paper Evaluation (BAT-33, 2026 Protocol)

This guide walks through **re-running the full benchmark with the corrected BAT-33 scoring, the 4 selected 2026 open-weight models (native sampling), and the hierarchical cross-family LLM-as-a-Judge panel** (see [`METHODOLOGY_JUSTIFICATION.md`](METHODOLOGY_JUSTIFICATION.md) for the full academic rationale and citations).

> **What you do NOT need to touch:** You do not need to run the Flask web app, initialize SQLite, or touch PM2/VPS deployment. The entire evaluation pipeline runs from `scripts/`.

---

## Prerequisites

| Requirement | Details |
|---|---|
| **Python** | Python 3.10–3.12 (`python3 --version`). |
| **Ollama** | Ollama `>= 0.40` running (`ollama serve`). |
| **Disk & RAM** | ~32 GB free disk and 32 GB RAM (CPU-only AVX-512 supported) for the 4 local models. |
| **Judge API keys** | API keys for **Anthropic** (`Claude Haiku 5.5`) and **OpenAI** (`GPT-6 Luna` + `GPT-6.2 Sol`), or an OpenAI-compatible router (e.g., OpenRouter). |
| **Evaluation volume** | **4 models × 2 tasks × 290 profiles = 2,320 local outputs** (model-native sampling, single pass). Run inside `tmux`/`screen`; progress is resume-safe. |

---

## Step-by-Step Instructions

Run all commands from the **repository root** with `.venv` active.

### 1. Pull the 4 local Ollama models (2026 Quartet)
```bash
ollama pull gemma4:e4b
ollama pull qwen3.5:4b
ollama pull granite4:tiny-h
ollama pull gemma4:26b
```
*(Verify with `ollama list` and `ollama --version` and record exact model digests for reproducibility.)*

### 2. Run Stage 1 + Stage 2 (Synthetic BAT-33 + Local Ollama Generation)
First, validate with a quick 5-record smoke test (generation only, `$0` API cost):
```bash
python3 scripts/run_pipeline.py --samples 5 --limit 5 --clean --skip-judge --skip-analysis
```
Then launch the full 280-profile + 10-edge-case generation inside `tmux` (official `non-thinking` mode `LLM_REASONING_EFFORT=none` for interactive CPU-only latency, `LLM_NUM_CTX=8192`, `LLM_NUM_THREAD=8`):
```bash
LLM_REASONING_EFFORT=none LLM_NUM_CTX=8192 LLM_NUM_THREAD=8 \
  python3 scripts/run_pipeline.py --samples 280 --clean --skip-judge --skip-analysis
```
- If interrupted mid-way, resume cleanly without regenerating `bat_contexts.jsonl`:
  ```bash
  python3 scripts/run_pipeline.py --resume --skip-judge --skip-analysis
  ```

### 3. Run Stage 3 (Hierarchical Cross-Family LLM-as-a-Judge)

> **Cost-control rule:** Run a 20-record dry run (`--limit 20`) first and inspect the printed `Token usage summary` before running all 290 records.

#### 3a. Tier-1 Dual Panel (100% of 2,320 outputs — 2 independent families)
Run **Judge A (`Claude Haiku 5.5`)** and **Judge B (`GPT-6 Luna`)** on both tasks (adjust `--base-url`, `--api-key-env`, and `--model` to your exact provider endpoint/model IDs):
```bash
# Judge A (Anthropic — Claude Haiku 5.5)
python3 scripts/evaluation/run_all_judge_evaluations.py --task diagnosis \
  --model claude-haiku-5-5 --reasoning-effort medium --max-tokens 1200 \
  --api-key-env ANTHROPIC_API_KEY --base-url https://api.anthropic.com/v1/
python3 scripts/evaluation/run_all_judge_evaluations.py --task recommendation \
  --model claude-haiku-5-5 --reasoning-effort medium --max-tokens 1200 \
  --api-key-env ANTHROPIC_API_KEY --base-url https://api.anthropic.com/v1/

# Judge B (OpenAI — GPT-6 Luna)
python3 scripts/evaluation/run_all_judge_evaluations.py --task diagnosis \
  --model gpt-6-luna --reasoning-effort medium --max-tokens 1200 \
  --api-key-env OPENAI_API_KEY --base-url https://api.openai.com/v1
python3 scripts/evaluation/run_all_judge_evaluations.py --task recommendation \
  --model gpt-6-luna --reasoning-effort medium --max-tokens 1200 \
  --api-key-env OPENAI_API_KEY --base-url https://api.openai.com/v1
```

#### 3b. Inter-Judge Reliability ($\kappa$ / $\alpha$) & Divergence Export
Compute full-corpus Cohen's $\kappa$, Weighted $\kappa$, and Krippendorff's $\alpha$, and export all divergent IDs (+ 300 stratified agreed records per task for calibration):
```bash
python3 scripts/analysis/judge_reliability.py compare \
  --judge-a claude-haiku-5-5 --judge-b gpt-6-luna \
  --export-divergences scripts/eval_results/judge/divergences \
  --calibration-n 300
```

#### 3c. Tier-2 Adjudication (`GPT-6.2 Sol` on divergences first; optionally expand to 100%)
```bash
# Divergences + calibration sample only:
python3 scripts/evaluation/run_all_judge_evaluations.py --task diagnosis \
  --model gpt-6.2-sol --reasoning-effort low --max-tokens 1200 \
  --api-key-env OPENAI_API_KEY --base-url https://api.openai.com/v1 \
  --ids-dir scripts/eval_results/judge/divergences/diagnosis
python3 scripts/evaluation/run_all_judge_evaluations.py --task recommendation \
  --model gpt-6.2-sol --reasoning-effort low --max-tokens 1200 \
  --api-key-env OPENAI_API_KEY --base-url https://api.openai.com/v1 \
  --ids-dir scripts/eval_results/judge/divergences/recommendation
```
*(If remaining budget allows full 100% coverage with `GPT-6.2 Sol`, simply re-run the two commands above **without** `--ids-dir`; already-evaluated records are skipped automatically.)*

#### 3d. Merge Hierarchical Panel + Deterministic Stage A Audit ($0)
```bash
python3 scripts/analysis/judge_reliability.py merge-panel \
  --judge-a claude-haiku-5-5 --judge-b gpt-6-luna --judge-c gpt-6.2-sol

python3 scripts/analysis/judge_reliability.py audit-stage-a --judge-token panel
```

### 4. Run Stage 4 (Canonical Tables, Statistics & Figures)
Stage 4 automatically prefers `*__judge_panel.json` when present:
```bash
python3 scripts/run_pipeline.py --only-analysis
```

---

## Output-to-Paper Mapping

| Manuscript artifact | Generated file(s) |
|---|---|
| **Figure 1** (BAT synthetic profile distribution) | `scripts/eval_results/profile_violin_representative.png` |
| **Table 2 & Table 3** (Diagnosis & Recommendation results, `± SD`, latency, verdicts) | `scripts/eval_results/judge/{diagnosis,recommendation}/summary_results.csv` and `scripts/analysis/metrics.md` |
| **Table 4** (*Clinical Risk* failure breakdown & examples) | `scripts/analysis/clinical_risk_audit.csv` |
| **Inter-Judge Reliability ($\kappa$, $\alpha$) & Deterministic Stage A Audit** | `scripts/eval_results/judge/inter_judge_reliability.json` and stdout of `judge_reliability.py` |
| **95% Wilson CIs & exact cross-model McNemar tests** | `scripts/analysis/metrics.md` and stdout of `scripts/analysis/reanalyze.py` |
