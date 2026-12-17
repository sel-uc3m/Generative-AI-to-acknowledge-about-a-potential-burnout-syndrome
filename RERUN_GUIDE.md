# Quick Guide: Re-running the Paper Evaluation (BAT-33)

This guide walks through **re-running the full benchmark with the corrected BAT-33 scoring** and locating the updated figures and tables for the manuscript.

> **What you do NOT need to touch:** You do not need to run the Flask web app, initialize SQLite, or touch PM2/VPS deployment. The entire evaluation pipeline runs from `scripts/`.

---

## Prerequisites

| Requirement | Details |
|---|---|
| **Python** | Python 3.10–3.12 (`python3 --version`). |
| **Ollama** | Installed and running (`ollama serve` or the Ollama desktop app). |
| **Disk space** | ~8 GB free for the three local Ollama models. |
| **Judge API key** | An API key from **Google AI Studio** (or any OpenAI-compatible endpoint) for `LLM_JUDGE_API_KEY`. |
| **Estimated runtime** | The full run generates **5,220 local outputs** and takes several hours. Run it inside `tmux`/`screen` or keep the machine awake. If interrupted, **no progress is lost** (see Step 4). |

---

## Step-by-Step Instructions

Run all commands from the **repository root**.

### 1. Set up the environment and `.env`
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```
Open `.env` and fill in the judge API key:
```env
LLM_JUDGE_API_KEY=your-api-key-here
```
*(Keep `LLM_BASE_URL=http://localhost:11434/v1` and `LLM_API_KEY=ollama` as defaults. Verify that `LLM_JUDGE_MODEL` matches the active model ID on your judge provider.)*

### 2. Pull the three local Ollama models
```bash
ollama pull gemma3:4b-it-q4_K_M
ollama pull granite4:3b
ollama pull ministral-3:3b
```
*(If the models are already downloaded—check `ollama list`—skip this step. To evaluate newer Ollama models instead of the paper defaults, pull them and pass `--models <tag1> <tag2> ...` to `run_pipeline.py`; update `MODEL_SPECS` in `scripts/analysis/metrics.py` if you also want them in `metrics.md`.)*

### 3. Run a quick 5-record smoke test (recommended)
Verifies in a few minutes that Ollama, the judge API, and all analysis scripts work end to end before launching the full 280-profile run:
```bash
python3 scripts/run_pipeline.py --samples 5 --limit 5 --clean
```
> **Note:** `--clean` removes the archived `v1` results under `scripts/eval_results/` so old outputs are not mixed with the new BAT-33 contexts. Seeing those files deleted in `git status` is expected; the `v1` snapshot remains in Git history.

### 4. Launch the full benchmark (280 representative profiles + 10 edge cases)
```bash
python3 scripts/run_pipeline.py --samples 280 --clean
```
- **If the run is interrupted mid-way** (network drop, API limit, reboot), resume from where it stopped without regenerating `bat_contexts.jsonl`:
  ```bash
  python3 scripts/run_pipeline.py --resume
  ```
- **To recompute only the tables, statistics, and figure** (no LLM or judge calls):
  ```bash
  python3 scripts/run_pipeline.py --only-analysis
  ```

---

## Output-to-Paper Mapping

Once `Pipeline completed successfully.` appears, each manuscript artifact is updated from the following files:

| Manuscript artifact | Changes? | Generated file(s) |
|---|---|---|
| **Figure 1** (BAT synthetic profile distribution) | Yes | `scripts/eval_results/profile_violin_representative.png` |
| **Table 2** (Diagnosis results: hallucinations, `± SD`, latency, verdicts) | Yes | `scripts/eval_results/judge/diagnosis/summary_results.csv` and `scripts/analysis/metrics.md` |
| **Table 3** (Recommendation results: coverage, over-intervention, `± SD`, verdicts) | Yes | `scripts/eval_results/judge/recommendation/summary_results.csv` and `scripts/analysis/metrics.md` |
| **Table 4** & §4.4.3 (*Clinical Risk* failure breakdown & examples) | Yes | `scripts/analysis/clinical_risk_audit.csv` *(raw HTML in `scripts/eval_results/recommendations/`)* |
| **95% Wilson CIs & exact McNemar tests** (Abstract & §4.4) | Yes | `scripts/analysis/metrics.md` and stdout of `scripts/analysis/reanalyze.py` |
| **Figures 4–7** (WellSynq UI screenshots) | Review | Retake only if they display the old 34-item form or legacy scores |
| **Figure 2, Figure 3 & Table 1** (diagrams & verdict rules) | No | Unchanged |

---

## Final Verification Checklist

- [ ] In `scripts/analysis/metrics.md`, every Diagnosis and Recommendation row reports **`N = 280`** (no missing records) and `safe + minor + clinical_risk = 280`.
- [ ] Both `scripts/eval_results/diagnosis/` and `scripts/eval_results/recommendations/` contain **9 JSON files** (3 models × 3 temperatures).
- [ ] Save the exact serving versions (`ollama --version` and `ollama list`) to document them in the manuscript.

---

## Troubleshooting

- **`error: found N existing result file(s)` when running `run_pipeline.py`:** This safety guard prevents mixing old results with a new run. Pass `--clean` to start fresh, or `--resume` to continue an interrupted run.
- **Ollama connection error:** Confirm Ollama is running (`ollama list` should show all 3 models) and that `LLM_BASE_URL` in `.env` points to `http://localhost:11434/v1`.
- **Judge authentication or model error (Stage 3):** Check `LLM_JUDGE_API_KEY` and `LLM_JUDGE_MODEL` in `.env`. Once fixed, you do not need to re-run Ollama generation—just run `python3 scripts/run_pipeline.py --resume`.
