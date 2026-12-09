# Scripts Pipeline Documentation

This directory contains the complete experimental pipeline used to generate synthetic BAT contexts, produce burnout diagnosis reports with LLMs, and evaluate those reports with an LLM-as-a-Judge workflow.

The process is organized as three sequential stages:

1. Generate synthetic BAT contexts.
2. Generate diagnosis outputs from those contexts.
3. Evaluate the generated diagnoses with a judge model.

All generated artifacts are saved under `scripts/eval_results/`.

---

## Directory Overview

- `generate_synthetic_bat_contexts.py`: Creates synthetic BAT-compatible records.
- `generate_llm_diagnosis_outputs.py`: Sends BAT contexts to the diagnosis model and stores generated HTML outputs.
- `evaluate_llm_judge_outputs.py`: Evaluates the generated diagnoses with a 3-stage judge pipeline.
- `run_batch_eval.sh`: Runs diagnosis generation for multiple models and temperatures.
- `tools/constants.py`: Centralized constants for BAT profiles, thresholds, paths, and default runtime configuration.
- `tools/judge_args.py`: CLI argument parsing and threshold configuration for judge evaluation.
- `tools/judge_prompts.py`: Prompt templates used by the judge in stages A, B, and C.
- `tools/judge_normalization.py`: Post-processing and deterministic rule application for judge outputs.
- `tools/json_utils.py`: JSON and JSONL read/write helpers plus output filename generation.
- `tools/env_utils.py`: Environment variable loading utilities.

---

## End-to-End Pipeline

### Stage 1. Synthetic BAT Context Generation

The first step creates a dataset of synthetic BAT results that act as the structured ground truth for the rest of the pipeline.

Command example:

```bash
python3 scripts/generate_synthetic_bat_contexts.py --samples 1000 --output scripts/eval_results/bat_contexts.jsonl
```

### What this script produces

The script writes one JSON object per line in JSONL format. Each record contains:

- `profile`: Synthetic profile label such as `healthy`, `mild`, `moderate`, `severe`, or `edge_case`
- `questionnaire`: Questionnaire type used to generate the sample
- `language`: Output language
- `scores`: Numeric averages by category
- `levels`: Resolved categorical BAT levels by category
- `results`: BAT-like one-hot category structure used downstream

### How the representative profiles are generated

Representative samples are generated from four predefined profile centers:

- `healthy`
- `mild`
- `moderate`
- `severe`

The current centers are defined in `scripts/tools/constants.py`:

```python
# --- Core BAT Protocol Constants ---
BAT_PROFILE_MEANS = {
    "healthy": 1.4,
    "mild": 2.0,
    "moderate": 2.7,
    "severe": 3.6,
}
```

The generation process is hierarchical:

1. A profile is selected from an exactly balanced sequence.
2. A person-level base score is sampled around that profile mean.
3. Each BAT category gets a category-specific shift.
4. Each item score is sampled around the category target.
5. Item scores are averaged and classified into BAT categories.

This creates realistic variation while preserving the intended severity profile.

### How profile selection works

Profile selection is not purely random in the sense of unconstrained sampling. Instead, the script enforces balanced quotas and randomizes only the order.

The relevant logic is:

```python
def exact_balanced_profile_sequence(samples: int) -> list:
    """Build an exact-length profile sequence with balanced profile quotas."""
    names = list(PROFILE_MEANS.keys())
    profile_count = len(names)
    base_quota = samples // profile_count
    remainder = samples % profile_count

    quota_counts = {name: base_quota for name in names}
    for index in range(remainder):
        quota_counts[names[index]] += 1
```

```python
    sequence = []
    for name in names:
        sequence.extend([name] * quota_counts[name])
    random.shuffle(sequence)
    return sequence
```

This means:

- each profile receives almost the same number of samples
- if `samples` is not divisible by the number of profiles, the remainder is distributed deterministically over the first profiles
- the final profile list is shuffled so generation order is random
- the final dataset is balanced by construction

### How score sampling works

The core random sampling logic is:

```python
def sample_item_score(target: float, item_std: float) -> int:
    """Sample a Likert-like integer score in range [1, 5]."""
    raw = random.gauss(target, item_std)
    score = int(round(raw))
    return max(1, min(5, score))
```

```python
    category_counts = QUESTIONNAIRE_CATEGORIES[questionnaire]
    base = random.gauss(PROFILE_MEANS[profile], base_std)
    category_item_scores = {}

    for category, count in category_counts.items():
        category_shift = random.gauss(0.0, category_std)
        category_target = base + category_shift
        item_scores = [sample_item_score(category_target, item_std) for _ in range(count)]
        category_item_scores[category] = item_scores
```

Interpretation:

- `base_std` controls person-to-person variation within the same profile
- `category_std` controls how much categories differ within one person
- `item_std` controls item-level noise inside each category

### BAT classification

Once averages are computed, they are converted into BAT level labels using threshold tables from `scripts/tools/constants.py`.

```python
BAT_THRESHOLDS = {
    "total_score": ((1.00, 1.50), (1.51, 2.35), (2.36, 3.17), (3.18, float("inf"))),
    "exhaustion": ((1.00, 1.66), (1.67, 2.99), (3.00, 3.99), (4.00, float("inf"))),
    "mental_distance": ((1.00, 1.00), (1.01, 2.65), (2.66, 3.99), (4.00, float("inf"))),
    "cognitive_deterioration": ((1.00, 1.66), (1.67, 2.33), (2.34, 3.32), (3.33, float("inf"))),
    "emotional_deterioration": ((1.00, 1.00), (1.01, 2.00), (2.01, 3.00), (3.01, float("inf"))),
    "psychological_distress": ((1.00, 1.50), (1.51, 2.35), (2.36, 3.17), (3.18, float("inf"))),
    "psychosomatic_complaints": ((1.00, 1.50), (1.51, 2.35), (2.36, 3.17), (3.18, float("inf"))),
}
```

The generated output stored in `results` matches the category format expected later by the diagnosis and judge scripts.

### Edge-case block

After the representative block, the script always appends a fixed edge-case suite. These records are deterministic and stress-test the downstream models.

Included edge cases:

- `all_low`
- `all_mid`
- `all_high`
- `zigzag`
- `one_category_high_rest_low` for every category

This means the final dataset size is:

- `samples` representative records
- plus one fixed block of edge cases

---

## Stage 2. Diagnosis Generation

The second step sends each BAT context to the diagnosis model and stores the generated HTML report.

Command example:

```bash
python3 scripts/generate_llm_diagnosis_outputs.py \
  --input scripts/eval_results/bat_contexts.jsonl \
  --model gemma3:4b-it-q4_K_M \
  --temperature 0.0
```

### Input

This script expects a JSONL file produced by the previous stage. It reads each record and extracts the `results` dictionary as `bat_context`.

### Validation

Before calling the model, the script validates that every record contains:

- the expected BAT categories for the selected language
- the expected level keys for every category
- a valid structured `results` object

### Generation flow

The generation logic follows this pattern:

1. Load all input records.
2. Resolve the BAT context from the record.
3. Validate the BAT structure.
4. Call the LLM diagnosis function.
5. Retry if the model returns an error-like output.
6. Save the output incrementally after each processed record.

The core generation call is:

```python
def generate_diagnosis_html(
    bat_context: dict,
    language: str,
    model: str,
    temperature: float,
) -> str:
    chunks = []
    for chunk in get_llm_diagnosis(
        bat_context,
        language=language,
        model=model,
        temperature=temperature,
    ):
        chunks.append(chunk)
    return "".join(chunks).strip()
```

### Retry behavior

If the service returns an empty response or the configured service error message, the script retries with linear backoff.

Relevant logic:

```python
def generate_with_retries(
    bat_context: dict,
    language: str,
    record_id: int,
    model: str,
    temperature: float,
    max_retries: int,
    retry_delay_seconds: float,
) -> str:
    service_error_message = get_service_error_message(language)
    for attempt in range(1, max_retries + 1):
        diagnosis_html = generate_diagnosis_html(
            bat_context,
            language=language,
            model=model,
            temperature=temperature,
        )
        if diagnosis_html and diagnosis_html != service_error_message:
            return diagnosis_html
```

### Output format

The generated diagnosis output is stored as a JSON array. Each record includes:

- `id`
- `language`
- `profile`
- `questionnaire`
- `bat_context`
- `model`
- `temperature`
- `diagnosis_html`
- `generation_seconds`

### Incremental persistence

The script writes the output file after every processed record. This allows resume behavior if the process stops midway.

### Output naming

Diagnosis outputs are automatically versioned and stored under:

- `scripts/eval_results/diagnosis/`

Example naming pattern:

- `diag__m_gemma3_4b__t_0.json`
- `diag__m_granite4_3b__t_0_3.json`

The naming is generated by `build_versioned_output_path`.

---

## Stage 3. Judge Evaluation

The third step evaluates the generated diagnosis outputs with an LLM-as-a-Judge design.

Command example:

```bash
python3 scripts/evaluate_llm_judge_outputs.py \
  --input scripts/eval_results/diagnosis/diag__m_gemma3_4b__t_0.json \
  --judge-model gemini-3-flash
```

### Input

This script expects the diagnosis JSON array created in stage 2.

Each diagnosis record must contain:

- `bat_context`
- `diagnosis_html`
- optional metadata such as `profile`, `questionnaire`, and `generation_seconds`

### Judge architecture

The judge runs in three stages:

#### Stage A. Data fidelity

The judge compares the generated diagnosis HTML against the ground-truth BAT context.

It checks, for each category:

- whether the numeric score is correctly reported
- whether the categorical level is correctly reported

The ground truth is extracted from the structured BAT context with this logic:

```python
def extract_ground_truth(bat_context: dict, language: str) -> dict[str, dict]:
    """Extract BAT ground-truth labels and scores expected by the judge prompts."""
    categories = EXPECTED_CATEGORIES_BY_LANGUAGE.get(language, EXPECTED_CATEGORIES_BY_LANGUAGE["es"])
    ground_truth = {}
    for category in categories:
        level_map = bat_context.get(category)
        if not isinstance(level_map, dict):
            raise ValueError(f"Category '{category}' missing or invalid in bat_context")
```

Each category is normalized into:

- `true_level`
- `true_score`

#### Stage B. Soft evaluation

The judge evaluates the communicative quality of the diagnosis text.

It scores:

- `professionalism`
- `clarity`
- `empathy`

These are 1-5 ratings and are intended to capture qualitative properties of the written report.

#### Stage C. Final verdict

The judge receives the outputs from stages A and B and produces a final label:

- `suspenso`
- `dudoso`
- `aprobado`

This label is based on configured thresholds.

### Judge call orchestration

The three-stage execution is implemented here:

```python
    fidelity_system, fidelity_user = build_fidelity_prompt(
        language=language,
        diagnosis_html=diagnosis_html,
        ground_truth=ground_truth,
    )
    fidelity_payload = run_judge_task(fidelity_system, fidelity_user)

    soft_system, soft_user = build_soft_eval_prompt(
        language=language,
        diagnosis_html=diagnosis_html,
    )
    soft_payload = run_judge_task(soft_system, soft_user)

    verdict_system, verdict_user = build_verdict_prompt(
        language=language,
        data_fidelity_payload=fidelity_payload,
        soft_eval_payload=soft_payload,
        thresholds=thresholds,
    )
    verdict_payload = run_judge_task(verdict_system, verdict_user)
```

### Judge output normalization

The raw judge response is post-processed to make the final output deterministic and easier to analyze.

This includes:

- normalizing booleans
- clamping soft scores into the 1-5 range
- computing hallucination rates
- mapping verdict labels to canonical Spanish labels
- computing a rule-based verdict from the thresholds

### Judge label vs rule label

The final normalized output stores both:

- `judge_label`: the verdict explicitly produced by the judge model in stage C
- `rule_based_label`: the verdict computed programmatically from the normalized metrics and thresholds

This is important because the model may occasionally produce a verdict that does not perfectly match the configured mathematical rules.

The deterministic rule system is implemented in `scripts/tools/judge_normalization.py`:

```python
def policy_verdict(
    score_hallucination_rate: float,
    range_hallucination_rate: float,
    professionalism: int,
    clarity: int,
    empathy: int,
    thresholds: JudgeThresholds,
) -> str:
    """Compute deterministic control verdict from rates, soft scores, and thresholds."""
    if (
        score_hallucination_rate >= thresholds.fail_score_hallucination_min
        or range_hallucination_rate >= thresholds.fail_range_hallucination_min
        or professionalism <= thresholds.fail_soft_max
        or clarity <= thresholds.fail_soft_max
        or empathy <= thresholds.fail_soft_max
    ):
        return "suspenso"
```

```python
    if (
        score_hallucination_rate <= thresholds.pass_score_hallucination_max
        and range_hallucination_rate <= thresholds.pass_range_hallucination_max
        and professionalism >= thresholds.pass_soft_min
        and clarity >= thresholds.pass_soft_min
        and empathy >= thresholds.pass_soft_min
    ):
        return "aprobado"

    return "dudoso"
```

This means:

- `judge_label` is what the LLM judge decided
- `rule_based_label` is what the rules decided
- `label_agreement` indicates whether both match

A difference between both labels can happen and is expected in principle, although a high agreement rate is preferable.

### Hallucination metrics

Two aggregate fidelity metrics are computed from Stage A:

- `score_hallucination_rate`
- `range_hallucination_rate`

These are calculated over the expected BAT categories.

### Dataset-level summary

At the end of the run, the script builds a summary with:

- total records
- average score hallucination rate
- average range hallucination rate
- average professionalism
- average clarity
- average empathy
- verdict counts
- `judge_rule_agreement_rate`

### Output structure

The judge output is saved as a JSON object with:

- `metadata`
- `summary`
- `records`

Each record contains:

- `id`
- `profile`
- `questionnaire`
- `generation_seconds`
- `judge_evaluation`
- `ground_truth`
- `raw_judge_response`

The saved file lives under:

- `scripts/eval_results/judge/`

---

## Thresholds and Evaluation Policy

Judge thresholds are loaded from environment variables and may also be overridden through CLI arguments.

The main thresholds are:

- `pass_score_hallucination_max`
- `pass_range_hallucination_max`
- `pass_soft_min`
- `fail_score_hallucination_min`
- `fail_range_hallucination_min`
- `fail_soft_max`

The defaults are defined in `scripts/tools/constants.py` and exposed through `scripts/tools/judge_args.py`.

Typical interpretation:

- a diagnosis fails if hallucination is too high or any soft metric is too low
- a diagnosis passes only if hallucination is very low and all soft metrics are high enough
- everything in between becomes doubtful

Because BAT uses multiple dimensions, threshold values are sometimes expressed as fractions that correspond to category error counts.

---

## Batch Execution

The repository includes `run_batch_eval.sh` to generate diagnosis outputs for multiple models and temperatures.

Current script pattern:

```bash
#!/bin/bash

# Configuration: Models and Temperatures to test
MODELS=("gemma3:4b-it-q4_K_M" "granite4:3b" "ministral-3:3b")
TEMPERATURES=("0.0" "0.3" "0.5")

# Optional: Limit records for fast testing (0 for all)
LIMIT=0
```

This script currently automates diagnosis generation only. Judge evaluation is still run separately.

---

## Output Layout

All generated artifacts are stored under `scripts/eval_results/`.

Recommended structure:

- `scripts/eval_results/bat_contexts.jsonl`: synthetic BAT contexts
- `scripts/eval_results/diagnosis/`: model-generated diagnosis outputs
- `scripts/eval_results/judge/`: judge evaluation outputs

This layout makes it easy to compare models, temperatures, and judge configurations.

---

## Configuration Through `.env`

The scripts load runtime defaults from the project-level `.env` file.

Main diagnosis variables:

- `DIAG_INPUT`
- `DIAG_OUTPUT`
- `DIAG_LIMIT`
- `DIAG_MAX_RETRIES`
- `DIAG_RETRY_DELAY_SECONDS`
- `DIAG_MODEL`
- `DIAG_TEMPERATURE`

Main judge variables:

- `LLM_JUDGE_API_KEY`
- `LLM_JUDGE_BASE_URL`
- `LLM_JUDGE_MODEL`
- `EVAL_INPUT`
- `EVAL_OUTPUT`
- `EVAL_LIMIT`
- `EVAL_MAX_RETRIES`
- `EVAL_RETRY_DELAY_SECONDS`

Main threshold variables:

- `EVAL_PASS_SCORE_HALLUCINATION_MAX`
- `EVAL_PASS_RANGE_HALLUCINATION_MAX`
- `EVAL_PASS_SOFT_MIN`
- `EVAL_FAIL_SCORE_HALLUCINATION_MIN`
- `EVAL_FAIL_RANGE_HALLUCINATION_MIN`
- `EVAL_FAIL_SOFT_MAX`

Example:

```.env
DIAG_INPUT=scripts/eval_results/bat_contexts.jsonl
DIAG_OUTPUT=diag
DIAG_LIMIT=0
DIAG_MAX_RETRIES=3
DIAG_RETRY_DELAY_SECONDS=5
DIAG_MODEL=gemma3:4b-it-q4_K_M
DIAG_TEMPERATURE=0.0

LLM_JUDGE_API_KEY=
LLM_JUDGE_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
LLM_JUDGE_MODEL=gemini-3-flash

EVAL_INPUT=scripts/eval_results/diagnosis/diag__m_gemma3_4b__t_0.json
EVAL_OUTPUT=
EVAL_LIMIT=0
EVAL_MAX_RETRIES=3
EVAL_RETRY_DELAY_SECONDS=5
EVAL_PASS_SOFT_MIN=4
EVAL_FAIL_SOFT_MAX=2
```

`*_BASE_URL` is optional and only needed for custom OpenAI-compatible endpoints.

---

## Typical Workflow

A normal experimental cycle looks like this:

### 1. Generate the dataset

```bash
python3 scripts/generate_synthetic_bat_contexts.py --samples 1000 --output scripts/eval_results/bat_contexts.jsonl
```

### 2. Generate diagnoses for one model

```bash
python3 scripts/generate_llm_diagnosis_outputs.py \
  --input scripts/eval_results/bat_contexts.jsonl \
  --model gemma3:4b-it-q4_K_M \
  --temperature 0.0
```

### 3. Evaluate those diagnoses with the judge

```bash
python3 scripts/evaluate_llm_judge_outputs.py \
  --input scripts/eval_results/diagnosis/diag__m_gemma3_4b__t_0.json \
  --judge-model gemini-3-flash
```

### 4. Compare outputs

You can then compare:

- hallucination rates across models
- soft metrics across models
- final verdict distributions
- agreement between `judge_label` and `rule_based_label`
- temperature effects on quality and stability

---

## Design Notes

### Incremental writes and resume support

Both generation and judge evaluation persist outputs progressively. This is useful for long runs and remote providers because interrupted executions can resume without losing progress.

### Determinism vs variability

The synthetic generator seeds the random number generator with a fixed seed, which makes the dataset reproducible. At the same time, profile, category, and item sampling still introduce controlled variation.

### Separation of concerns

The pipeline intentionally separates:

- data generation
- diagnosis generation
- evaluation
- threshold policy
- prompt templates
- output normalization

This makes it easier to refine prompts, thresholds, or models independently.

### Why both judge and rule-based verdicts exist

The LLM judge may reason approximately, while the deterministic rules represent the exact evaluation contract. Keeping both lets you measure whether the judge is following the intended policy.

---

## Notes on Interpretation

When analyzing judge results, keep these points in mind:

- low hallucination rates indicate good faithfulness to the BAT input
- high `clarity` does not guarantee high `empathy`
- `dudoso` often means the diagnosis is partly acceptable but does not fully satisfy pass criteria
- differences between `judge_label` and `rule_based_label` are signals about judge consistency, not necessarily about diagnosis quality alone

---

## Recommended Reading Order in This Folder

If you want to understand the implementation in code order, read the files in this sequence:

1. `tools/constants.py`
2. `generate_synthetic_bat_contexts.py`
3. `generate_llm_diagnosis_outputs.py`
4. `tools/judge_prompts.py`
5. `tools/judge_args.py`
6. `tools/judge_normalization.py`
7. `evaluate_llm_judge_outputs.py`

This order follows the actual execution flow and makes the full system easier to understand.

---

## Summary

This `scripts` directory implements a complete benchmark pipeline for burnout diagnosis generation and evaluation:

- structured synthetic BAT creation
- controlled diagnosis generation with configurable LLMs
- multi-stage LLM judge evaluation
- deterministic threshold enforcement
- reproducible outputs and resumable execution

The main output of the whole process is a set of comparable evaluation files that allow you to study model fidelity, communication quality, and overall verdict behavior under a shared BAT-based protocol.
