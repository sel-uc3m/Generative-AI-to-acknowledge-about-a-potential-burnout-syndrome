# WellSynq — Generative AI for Burnout Assessment (BAT-12 & BAT-33)

WellSynq combines a local-inference Flask web application (`app/`) with an offline LLM evaluation and statistical analysis suite (`scripts/`) built around the **Burnout Assessment Tool (BAT)** (Schaufeli, De Witte, & Desart, 2020, Test Manual v2.0).

## Repository Structure

| Path | Purpose |
|------|---------|
| `app/` | Flask web app (models, views, Jinja templates, centralized BAT scoring in `app/utilities/calculate_user_results.py`, Ollama streaming in `app/utilities/llm.py`). |
| `translations/` | Multi-language YAML strings (`es.yml`, `en.yml`) aligned 1-to-1 with BAT-12 and BAT-33 items. |
| `migrations/` | Alembic database schema migrations. |
| `insert_demo_data.py` | Seeds BAT-12 (`short`, 12 items), BAT-33 (`long`, 33 items), and demo accounts. |
| `scripts/run_pipeline.py` | Single-command orchestrator for the full evaluation and statistical pipeline. |
| `scripts/generation/` | Synthetic BAT-33 context generator and Ollama batch generators (diagnosis & recommendations). |
| `scripts/evaluation/` | Automated LLM-as-a-Judge evaluator (`evaluate_llm_judge_unified.py`), batch runner, and CSV summarizer. |
| `scripts/analysis/` | Statistical analysis & audit scripts (`metrics.py`, `reanalyze.py`, `clinical_risk_audit.py`: deterministic verdicts, SDs, 95% Wilson CIs, exact McNemar, flagged-recommendation breakdown). |
| `scripts/tools/` | Shared constants (`constants.py`), judge prompts/normalization, violin plot script, and VPS DB migration (`migrate_bat33_db.py`). |
| `scripts/eval_results/` | **Historical v1 benchmark snapshot** preserved from commit `1117ea5` (generated prior to the BAT-33 scoring update so archived inputs and model/judge JSON outputs remain internally consistent). |

---

## Quick Start (Clean Environment)

> Recommended: **Python 3.10–3.12** (matching Ubuntu 24.04 LTS on the deployment server).

1. **Install dependencies and configure environment:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   ```
2. **Edit `.env`:**
   - For the web app and local generation: set `LLM_BASE_URL` (e.g. `http://localhost:11434/v1`), `LLM_API_KEY=ollama`, and `LLM_MODEL`.
   - For offline LLM-as-a-Judge evaluation: set `LLM_JUDGE_BASE_URL`, `LLM_JUDGE_API_KEY`, and `LLM_JUDGE_MODEL`.
3. **Pull local Ollama models** (required for web inference or Stage 2 generation):
   ```bash
   ollama pull gemma3:4b-it-q4_K_M
   ollama pull granite4:3b
   ollama pull ministral-3:3b
   ```

---

## Running the Web Application (Local)

```bash
source .venv/bin/activate
flask --app main.py db upgrade
python3 insert_demo_data.py
python3 main.py
```

For production/VPS serving, the app is managed with **PM2** (wrapping `gunicorn -c gunicorn.conf.py wsgi:app`).

---

## Running the Evaluation Pipeline

Use `scripts/run_pipeline.py` to execute the entire workflow or specific stages (see [`scripts/README.md`](scripts/README.md) for per-script details, or [`RERUN_GUIDE.md`](RERUN_GUIDE.md) for a step-by-step rerun guide mapping each output file to the paper figures and tables):

```bash
# Re-run statistical analysis & figures on existing eval_results (no LLM calls, $0):
python3 scripts/run_pipeline.py --only-analysis

# Smoke test the full pipeline cleanly on 5 synthetic records:
python3 scripts/run_pipeline.py --samples 5 --limit 5 --clean

# Full fresh BAT-33 benchmark run (clears prior v1 results; 280 representative + 10 edge cases):
python3 scripts/run_pipeline.py --samples 280 --clean

# Resume an interrupted BAT-33 run without regenerating bat_contexts.jsonl:
python3 scripts/run_pipeline.py --resume
```

---

## BAT Scoring

Scoring and classification follow **Schaufeli, De Witte, & Desart (2020), *Burnout Assessment Tool (BAT) Test Manual v2.0*** (Flemish norms, $N = 1{,}500$; implemented in `app/utilities/calculate_user_results.py` and `scripts/tools/constants.py`):

- **`BAT-12` (`short`, 12 items):** 3 items per core dimension (`total_score` over 12 core items, Table 69).
- **`BAT-33` (`long`, 33 items):** 23 core items (`total_score` over core items only, Table 60) plus 10 combined secondary items (`secondary_symptoms`, Table 62).

---

## Deploying Updates on the VPS

1. Pull the latest changes and sync dependencies:
   ```bash
   git pull origin main
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. Clean up the duplicated sleep item in `Questionnaire 2` if upgrading an existing SQLite database:
   ```bash
   python3 scripts/tools/migrate_bat33_db.py --db app/database.sqlite --dry-run
   python3 scripts/tools/migrate_bat33_db.py --db app/database.sqlite --delete-duplicate-answers
   ```
3. Restart the PM2 service (`pm2 restart Proyecto_Burnout`).
