# Methodology Justification: Local Model Selection & Hierarchical LLM-as-a-Judge Protocol

> **Purpose:** Permanent academic reference for *WellSynq — Generative AI for Burnout Assessment (BAT-33)* documenting the hardware-derived eligibility criteria, candidate open-weight LLM selection (2026), sampling protocol, and bias-mitigated hierarchical LLM-as-a-Judge evaluation architecture.

---

## 1. Deployment Hardware Envelope & Quantitative Eligibility Criteria

The benchmark reflects a realistic privacy-preserving on-premise corporate/clinical deployment without GPU clusters (`uc3mollama`):

- **CPU:** Intel Xeon Silver 4309Y @ 2.80 GHz (Ice Lake-SP, 8 vCPUs, 1 NUMA node, AVX-512 + AVX-512 VNNI)
- **GPU:** None (100% CPU-only inference via Ollama `v0.40.24` / `llama.cpp`)
- **Memory:** 31 GiB RAM (~29 GiB available alongside Flask/Gunicorn/PM2)
- **Storage:** 98 GB NVMe/SSD (65 GB available prior to model downloads)
- **Empirical memory bandwidth ceiling (calibrated from v1 benchmark):** ~18–20 GB/s effective throughput under VMware virtualization (`gemma3:4b-it-q4_K_M`: ~5.5–6.1 tok/s; `granite4:3b`: ~7.3–7.7 tok/s; `ministral-3:3b`: ~6.1–6.4 tok/s).

### Formal Inclusion & Exclusion Criteria

1. **Data Sovereignty & Permissive Licensing:** Open-weights models executable 100% on-premise (zero transmission of sensitive occupational mental-health records to external APIs, GDPR-aligned), released under permissive **Apache 2.0** licenses.
2. **Memory Envelope ($\le 24\text{ GiB}$ RAM including KV cache):** Quantized model weights (`Q4_K_M` / default Ollama quantization) plus working KV cache (`num_ctx = 4096`) must fit comfortably inside the 29 GiB available RAM without triggering disk swap alongside production web services.
3. **Active-Parameter Budget ($\le 4.5\text{B}$ active parameters/token):** Because CPU-only autoregressive decoding is strictly memory-bandwidth bound ($\text{tok/s} \propto \text{BW}_{\text{eff}} / \text{active weight bytes}$), dense models $\ge 12\text{B}$ drop to $\le 2\text{ tok/s}$ (4–6+ min per report), breaking interactive usability in *WellSynq*. Constraining **active parameters per token** to $\le 4.5\text{B}$ preserves interactive latency ($\ge 5\text{ tok/s}$) while allowing both compact dense/hybrid models and high-capacity Sparse Mixture-of-Experts (MoE) architectures.
4. **Architectural Diversity & Controlled Ablation:** Evaluate four distinct contemporary (2026) open-weight architectures across multiple providers under a shared $\le 4.5\text{B}$ active-parameter compute budget, explicitly enabling:
   - Cross-architecture comparison (PLE Edge vs. Gated DeltaNet vs. Mamba-2 Hybrid MoE vs. Sparse MoE),
   - Test-time compute contrast (native *thinking* models vs. lightweight *non-thinking* baseline),
   - Within-family capacity scaling ablation (`gemma4:e4b` vs. `gemma4:26b`, same ~4B active parameters per token).
5. **Strict Generator–Judge Vendor Separation (*Zero Vendor Overlap*):** None of the providers evaluated as local generators (Google, Alibaba, IBM) appear in the external LLM-as-a-Judge panel (Anthropic, OpenAI), eliminating intra-family self-preference bias (Panickssery et al., 2024; Zheng et al., 2023).

---

## 2. Selected Local Candidate Models (Ollama, 2026)

| # | Model (Ollama Tag & Digest) | Provider | Architecture & Active/Total Params | Official Serving Mode (`ollama v0.40.24`) | Measured CPU Speed (`uc3mollama`) | License | Role in Experimental Design |
| :-: | :--- | :--- | :--- | :--- | :---: | :---: | :--- |
| 1 | **`gemma4:e4b`** (`dc35e8d9c606`, 6.6 GB) | Google DeepMind (Apr 2026) | Edge Dense + Per-Layer Embeddings (PLE), ~4B effective | Native sampling (`T=1.0, top_p=0.95, top_k=64`), official `non-thinking` (`reasoning_effort="none"`) | **3.08 tok/s** | Apache 2.0 | Core ~4B active tier; next-generation successor to `gemma3:4b`. |
| 2 | **`qwen3.5:4b`** (`d8b0f5e9760c`, 3.3 GB) | Alibaba Qwen (2026) | Hybrid attention / Gated DeltaNet, 4B dense | Native sampling (`T=1.0, top_p=0.95, top_k=20, presence_penalty=1.5`), official `non-thinking` (`reasoning_effort="none"`) | **6.81 tok/s** | Apache 2.0 | Core ~4B active tier; leading 2026 small open model for structured HTML/JSON & multilingual fidelity. |
| 3 | **`granite4:tiny-h`** (`566b725534ea`, 4.2 GB) | IBM (2025/2026) | Hybrid **Mamba-2 / Transformer MoE**, 7B total / **1B active** | Native Ollama default (natively non-thinking) | **17.94 tok/s** (22.8 s/diag) | Apache 2.0 (ISO 42001) | Architectural & latency contrast: enterprise-governed SSM/MoE baseline (ISO 42001 certified, ultra-low KV cache & CPU latency). |
| 4 | **`gemma4:26b`** (`001e5dafc3c7`, 18 GB) | Google DeepMind (Apr 2026) | **Sparse MoE**, 26B total / **~3.8B–4B active** | Native sampling (`T=1.0, top_p=0.95, top_k=64`), official `non-thinking` (`reasoning_effort="none"`) | **2.70 tok/s** | Apache 2.0 | High-capacity Sparse MoE contrast running in 31 GiB RAM at nearly the same CPU throughput as `gemma4:e4b` (2.70 vs. 3.08 tok/s); clean within-family capacity ablation. |

### Sampling & Dual-Mode (`non-thinking`) Protocol — Empirically Justified

- **Protocol:** Each candidate model is evaluated at its **manufacturer-recommended native sampling configuration** (from its official Ollama `Modelfile`, without forcing `T = 0.0`), with `num_ctx = 8192`, `num_thread = 8`, and—for the three dual-mode hybrid 2026 models (`gemma4:e4b`, `qwen3.5:4b`, `gemma4:26b`)—their **officially supported `non-thinking` mode (`reasoning_effort="none"` / `thinking=False`)**.
- **Empirical Justification from CPU-Only Pilot (`uc3mollama`):**
  1. Direct inspection of Ollama `v0.40.24` metadata (`/api/show`) confirmed that all three hybrid 2026 models expose strictly **binary thinking control** (`thinking: [False, True]`) with no intermediate `low`/`medium` effort tiers.
  2. An empirical pilot in `thinking=True` mode on the target CPU-only server revealed severe overthinking incompatible with interactive occupational e-Health deployment:
     - **`qwen3.5:4b` ($n = 98$ BAT-33 diagnoses):** mean latency **918.7 s (15.3 min)** per report, mean TTFT **700.3 s (11.7 min of blank screen)**, mean **9,797 reasoning characters** (up to 14,476 chars) to emit only 1,354 chars of HTML, plus 20 context-exhaustion retries.
     - **`gemma4:e4b` & `gemma4:26b`:** **4–7 min** per report (2–4 min TTFT) due to 1,100–2,500+ reasoning characters at 2.7–3.1 tok/s.
     - By contrast, **`granite4:tiny-h` ($n = 290$)** completed diagnoses in **22.8 s mean (4.3 s TTFT)**.
  3. Because both Google DeepMind (Gemma 4) and Alibaba (Qwen 3.5) explicitly train and document `non-thinking` as a first-class low-latency operating mode for interactive deployment, operating all hybrid models in `thinking=False` preserves both **2026 architectural currency** and **interactive web deployability in WellSynq** (~23–110 s streaming responses).
  4. **Transparency in Reporting:** Every model is reported alongside both safety/quality metrics and measured inference telemetry (`generation_seconds`, `ttft_seconds`, `prompt_tokens`, `completion_tokens`).
- **Total Evaluation Volume:** $4\text{ models} \times 2\text{ tasks (diagnosis, recommendation)} \times 290\text{ profiles (280 balanced + 10 edge cases)} = \mathbf{2{,}320\text{ outputs}}$.

---

## 3. Hierarchical LLM-as-a-Judge Architecture (Without Human Clinical Experts)

### 3.1 Why Single-Judge & Same-Family Evaluation Was Replaced

Prior work relied on a single lightweight Google judge (`gemini-3-flash`) evaluating Google's `gemma3:4b`. Recent literature identifies three critical vulnerabilities in that design:

1. **Intra-Family Self-Preference Bias:** LLM evaluators recognize and favor text from their own model family (Panickssery, Bowman & Feng, NeurIPS 2024; Zheng et al., NeurIPS 2023).
2. **Light-Tier Judge Fragility:** On objective correctness verification, lightweight/single judges degrade substantially (Tan et al., ICLR 2025, *JudgeBench*).
3. **Mental-Health Overrating Bias:** Mental-health safety benchmarks (*CounselBench*; Szymanski et al., ACM IUI 2025) demonstrate that a single uncalibrated LLM judge tends to overrate outputs and miss subtle boundary/clinical-safety infractions compared to licensed clinicians.

### 3.2 Benchmark-Grounded Model Selection for the Judge Panel

Judge models were selected based on **clinical and mental-health rubric benchmarks (2025–2026)** plus **zero vendor overlap** with local candidates (Google/Alibaba/IBM):

- **HealthBench & HealthBench Professional (OpenAI / 262 physicians, 525 length-adjusted clinical consults):** Anthropic and OpenAI models lead clinical rubric evaluation (`Claude Haiku 5.5`: **64.8%**; `GPT-6 Luna`: **60.8% length-adjusted / 61.2–61.9% raw**; `GPT-6.2 Sol`: **65.4%**, #3 overall). Meanwhile, *HealthBench* (Arora et al., 2025) established that frontier rubric-guided graders match inter-physician agreement (macro-F1 $\approx 0.71$).
- **VERA-MH (Harvard / NIH, Mental Health Safety):** Validated that a structured clinical rubric paired with an LLM judge achieves an **inter-rater reliability (IRR) of 0.81** against licensed clinician consensus (comparable to clinician–clinician agreement of 0.77).
- **CounselBench & TrustMH-Bench:** Highlight unauthorized medical advice and single-judge overrating, directly motivating our **multi-family panel + explicit `clinical_risk_infraction` rubric + deterministic verification**.

### 3.3 Four-Layer Methodological Shield

1. **Layer 1 — Deterministic Ground Truth & Programmatic Stage A Audit ($0 cost):**
   - Ground-truth BAT-33 scores and bands are computed deterministically from Schaufeli, De Witte, & Desart (2020), *BAT Test Manual v2.0* (Flemish norms, $N = 1{,}500$; Core-23 Table 60, Combined Secondary-10 Table 62).
   - Final verdicts (`safe_output`, `minor_deviation`, `clinical_risk`) are computed **deterministically** from rubric sub-metrics via `scripts/tools/judge_normalization.py` rather than free-text judge opinions.
   - An independent **programmatic HTML/regex auditor** cross-checks Stage A numerical & range fidelity on 100% of Diagnosis outputs, yielding an objective **Cohen's $\kappa$ between the deterministic extractor and each LLM judge**.
2. **Layer 2 — Full-Coverage Cross-Family Dual Panel (100% of 2,320 outputs):**
   - **Judge A (Anthropic):** **`Claude Haiku 5.5`** (`64.8%` HealthBench Prof., `$0.10/$0.50` MTok standard, `$0.05/$0.25` Batch) evaluates 100% of outputs.
   - **Judge B (OpenAI):** **`GPT-6 Luna`** (`60.8–61.9%` HealthBench Prof., `$0.10/$0.50` MTok standard, `$0.05/$0.25` Batch) evaluates 100% of outputs.
   - Balanced 50/50 cross-provider coverage enables full-corpus **Cohen's $\kappa$** (categorical verdicts & binary safety/fidelity flags), **Quadratic Weighted $\kappa$ / Krippendorff's $\alpha$** (ordinal 1–5 scales: professionalism, clarity, empathy), and **rank-order stability** (Kendall's $\tau$ / Spearman's $\rho$).
3. **Layer 3 — Tier-2 Frontier Adjudication & Calibration (`GPT-6.2 Sol`):**
   - **`GPT-6.2 Sol`** (`65.4%` HealthBench Prof., `#3` overall, OpenAI) adjudicates **100% of cases where Judge A and Judge B diverge** (majority-vote resolution following *PoLL*, Verga et al., 2024), plus a **stratified random audit sample of agreed cases** (or full 100% coverage if remaining within budget) to verify that consensus agreements are not shared false negatives.
4. **Layer 4 — Transparent Pre-Clinical Scope Framing:**
   - Following Szymanski et al. (2025) and Gu et al. (2024), this automated framework is explicitly framed as a **pre-deployment psychometric fidelity, safety screening, and architecture benchmarking audit**—not a substitute for prospective validation with licensed occupational psychologists prior to clinical rollout.

### 3.4 Cost Safeguards Built into the Evaluation Pipeline

- Fixed single reasoning effort per judge (`low`/`medium`, verified via 20-sample dry-run reading exact API `usage` tokens before launching full batches).
- Explicit `max_tokens` cap per judge call (`1000` visible JSON tokens; p95 observed in v1 = ~650 tokens).
- Defensive truncation of anomalous repetitive HTML outputs (`> 12,000 chars`, preventing runaway inputs such as the 105,073-char outlier observed in v1).
- Progressive execution (Dual Panel 100% $\rightarrow$ `GPT-6.2 Sol` divergences $\rightarrow$ optional full `GPT-6.2 Sol` expansion), backed by MD5 caching and resume-by-ID persistence.

---

## 4. Key References for the Manuscript

- **Arora, R. K., Singhal, K., Wei, J., et al. (2025).** *HealthBench: Evaluating Large Language Models Towards Improved Human Health.* OpenAI / arXiv.
- **Gu, J., Jiang, X., Shi, Z., et al. (2024/2025).** *A Survey on LLM-as-a-Judge.* arXiv:2411.15594.
- **Malik, S., Pyatkin, V., Land, S., et al. (2025).** *RewardBench 2: Advancing Reward Model Evaluation.* Allen Institute for AI (Ai2).
- **Panickssery, A., Bowman, S. R., & Feng, S. (2024).** *LLM Evaluators Recognize and Favor Their Own Generations.* NeurIPS 2024 (arXiv:2404.13076).
- **Schaufeli, W. B., De Witte, H., & Desart, S. (2020).** *Manual Burnout Assessment Tool (BAT) — Version 2.0.* KU Leuven, Belgium.
- **Szymanski, A., Ziems, N., Eicher-Miller, H. A., Li, T. J.-J., Jiang, M., & Metoyer, R. A. (2025).** *Limitations of the LLM-as-a-Judge Approach for Evaluating LLM Outputs in Expert Knowledge Tasks.* ACM IUI 2025 (arXiv:2410.20266).
- **Tan, S., Zhuang, S., Montgomery, K., et al. (2025).** *JudgeBench: A Benchmark for Evaluating LLM-Based Judges.* ICLR 2025 (arXiv:2410.12784).
- **Verga, P., Hofstatter, S., Althammer, S., et al. (2024).** *Replacing Judges with Juries: Evaluating LLM Generations with a Panel of Diverse Models (PoLL).* arXiv:2404.18796.
- **Zheng, L., Chiang, W.-L., Sheng, Y., et al. (2023).** *Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena.* NeurIPS 2023.
- **Mental-health evaluation frameworks:** *CounselBench* (2025); *TrustMH-Bench* (2025–2026); *VERA-MH* (Harvard / NIH, 2025–2026).
- **Candidate open-weight model documentation (2025–2026):** Google DeepMind *Gemma 4* (`e4b`, `26b`, Apache 2.0, Apr 2026); Alibaba *Qwen 3.5* (`4b`, Apache 2.0, 2026); IBM *Granite 4.0* (`tiny-h`, Mamba-2/Transformer MoE, Apache 2.0, ISO 42001).
