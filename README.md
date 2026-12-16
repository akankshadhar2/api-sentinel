# API Sentinel

**Memory-augmented LLM testing for API compatibility.** API Sentinel takes two versions of an OpenAPI
specification and finds the changes that can break existing clients. It explains who they affect, writes
regression tests with an LLM, and **proves each break by running those tests** against the old (V1) and new (V2)
service.

COMS E6998-007 · Introduction to LLM-Based Generative AI Systems · Columbia University · Fall 2026

| Team member | Workstream | Research question |
|---|---|---|
| **Akanksha Dhar** | WS1: Change analysis | Does LLM impact reasoning beat structured rules and the diff tool's severity at classifying API changes? |
| **Sriya Rallabandi** | WS2: Test generation | How well can LLMs write valid regression tests that expose breaks, and how do context and prompting change test quality? |
| **Amitha Raj** | WS3: Memory and agent | Do retrieval memory of verified cases and execution feedback improve LLM test generation and compatibility analysis? |

> **Demo recording:** [Watch on Google Drive](https://drive.google.com/file/d/1ZlFOPHXBb9p9sVQfkeNf5Q7OmIAqYd60/view?usp=sharing)<br>
> **Slides and report:** [Project folder on Google Drive](https://drive.google.com/drive/folders/18RyJFdy88pivMMXTdj4HqYwlwjVW6fmJ?usp=sharing)

---
## Contents

1. [The problem](#1-the-problem)
2. [Architecture](#2-architecture)
3. [Quick start: run the demo in 2 minutes](#3-quick-start-run-the-demo-in-2-minutes)
4. [Installation and configuration](#4-installation-and-configuration)
5. [Workstream 1: Change analysis (Akanksha Dhar)](#5-workstream-1-change-analysis-akanksha-dhar)
6. [Workstream 2: Test generation (Sriya Rallabandi)](#6-workstream-2-test-generation-sriya-rallabandi)
7. [Workstream 3: Memory and agent (Amitha Raj)](#7-workstream-3-memory-and-agent-amitha-raj)
8. [Combined results](#8-combined-results)
9. [Demo guide](#9-demo-guide)
10. [Reproducing the experiments](#10-reproducing-the-experiments)
11. [Data](#11-data)
12. [Tests](#12-tests)
13. [Cost](#13-cost)
14. [Troubleshooting](#14-troubleshooting)
15. [Limitations and future work](#15-limitations-and-future-work)
16. [Repository layout](#16-repository-layout)
17. [Documentation index](#17-documentation-index)

---

## 1. The problem

```
V1  GET /users/{user_id}  → 200 {"id": 1, "name": "Alice", "email": "alice@example.com"}
V2  GET /users/{user_id}  → 200 {"id": 1, "name": "Alice"}
```

V2 still returns `200 OK` and is still a valid response. A mobile app that reads `user.email` now crashes, and no
server alarm fires. Removed fields, newly required parameters, type changes and tighter patterns are each a single line
in a spec diff, and each one can break SDKs and downstream services.

| Existing option | What it does well | Gap |
|---|---|---|
| Structural diff tools (oasdiff, openapi-diff) | Fast, deterministic, give a severity level | Cannot say which clients break or prove a runtime failure |
| LLM-only review | Explains impact in plain language, writes tests | Predictions can be wrong and tests invalid; nothing checks them |
| Manual contract tests and reviews | Trusted | Slow; covers only what someone thought to test |

**Our approach.** Rules find the change, an LLM explains its impact and writes the tests, and execution confirms
the break.

**Key principle.** A diff is only a *possible* break, and an LLM prediction is only a *hypothesis*. A change is
reported as breaking only when a test passes on V1 and fails on V2. Invalid or inconclusive tests are never reported
as breaks.

---

## 2. Architecture

```
 V1 spec ─┐
          ├─► 1. DETECT     oasdiff 1.39.0 (pinned) → semantic normalization → evidence resolution   [WS1]
 V2 spec ─┘          │
                     ▼
              2. ANALYZE    rules-v1 (55 rules) · oasdiff severity · GPT-4.1 impact reasoner (v3)   [WS1]
                     │      hand-off: changes.jsonl + impacts.jsonl + handoff.json
                     ▼
              3. TEST       GPT-4.1 writes JSON tests → validate on V1 spec → repair once           [WS2]
                 & VERIFY   → execute on V1 and V2 FastAPI services → deterministic judge → verdict
                     ▲
                     │      similar verified tests (RAG)      one retry with V1's real response
              4. REMEMBER   SQLite memory ◄──── agent ────► execution feedback (never shows V2)      [WS3]
```

How the stages connect:

- **WS1 → WS2.** All stages share one `ChangeRecord` schema (`src/api_sentinel/schemas/change.py`). The `analyze`
  command writes `changes.jsonl`, `impacts.jsonl` and `handoff.json`. `test_generation import-handoff` maps WS1's
  hash IDs to benchmark change IDs by case, rule and operation.
- **WS2 → WS3.** The agent calls WS2's Python surface (spec context, `TestGenerator`, validate, execute, judge) as
  tools. It follows a fixed, auditable policy and needs at most 4 LLM calls per change. WS2 code and frozen prompts
  are not modified.
- **Reproducibility.** Every LLM response is recorded to a cassette. Every run records the git commit, prompt hash,
  dataset or benchmark hash, model version and config, and it can be replayed offline to identical metrics.

---

## 3. Quick start: run the demo in 2 minutes

No API key, network or paid calls are needed. Everything below replays recorded gpt-4.1 runs.

```bash
git clone https://github.com/akankshadhar2/api-sentinel.git && cd api-sentinel
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Web UI (recommended): all 23 benchmark pairs, every workstream
python demo_ui/server.py                       # open http://127.0.0.1:8765

# Command-line demo: one pair through the complete pipeline
python demo/app.py --list                      # sample inputs and all pairs
python demo/app.py users-email-removed         # offline replay of the recorded gpt-4.1 run
```

To let the UI re-run the real pipeline (execution, no LLM), point it at this checkout:

```bash
SENTINEL_CHECKOUT=$PWD SENTINEL_PYTHON=$PWD/.venv/bin/python python demo_ui/server.py
```

To enable **live** gpt-4.1 runs (paid, about 1–2¢ per pair), add `SENTINEL_ALLOW_LIVE=1` and put `OPENAI_API_KEY` in
`.env`. The UI shows a cost estimate and asks for confirmation before every paid run.

---

## 4. Installation and configuration

**Prerequisites**

- Python ≥ 3.11
- Node.js (optional; only for the front-end unit test)
- [oasdiff 1.39.0](https://github.com/oasdiff/oasdiff), only to analyze *new* spec pairs. The demo and the committed
  results do not need it. See `docs/OASDIFF.md`.
- Ollama with Qwen2.5-14B (optional; only for the local-model WS3 experiment). About 9 GB of disk; needs a GPU or
  Apple silicon.

**Install**

```bash
pip install -r requirements.txt          # pinned versions used for the committed results
# equivalent: pip install -e ".[llm,openai,dev,testgen]"
```

**Configure secrets.** Copy `.env.example` to `.env`; `.env` is git-ignored. Never commit real keys.

```bash
cp .env.example .env
# OPENAI_API_KEY=...       only for paid gpt-4.1 runs
# ANTHROPIC_API_KEY=...    only for configs with model.provider: anthropic
# OPENAI_BASE_URL=http://127.0.0.1:11434/v1  and  OPENAI_API_KEY=ollama   for the free local model
```

All tests, the demo and every recorded result work **without any key**.

---

## 5. Workstream 1: Change analysis (Akanksha Dhar)

**RQ1.** Does LLM-based impact reasoning improve API compatibility classification over structured rules and the
diff tool's own severity?

### What it does

| Step | What happens | Code (`src/api_sentinel/`) |
|---|---|---|
| 1. Diff | The pinned oasdiff binary compares V1 and V2; raw output is kept byte-for-byte | `dataset/oasdiff_runner.py` |
| 2. Normalize | Findings from one edit (e.g. a shared `$ref` schema) are grouped into one semantic change, only when the spec proves it | `dataset/normalize.py`, `taxonomy.py` |
| 3. Evidence | Before/after values and JSON pointers are resolved from both specs | `dataset/evidence.py`, `analysis/records.py` |
| 4. Classify | rules-v1 (55 ordered rules, abstains if none match), oasdiff severity (reference), GPT-4.1 impact reasoner (`impact_reasoning/v3`) | `analysis/rules.py`, `baselines.py`, `predictors.py` |
| 5. Hand off | Label, impact and evidence written for WS2 | `analysis/analyze.py` |

### Guardrails

- **Allowlisted input.** The LLM never sees the gold label, oasdiff severity or rule ID.
- **Grounded citations.** Output may cite only this record's evidence IDs, enforced while decoding and re-checked
  afterwards.
- **No repair.** Invalid output is rejected; the final label falls back to rules, then `unclassified`.

### Dataset (real-world pilot)

- **Sources:** 6 public API vendors (Stripe, GitHub, Twilio, DigitalOcean, Xero, Netlify).
- **Size:** 15 historical version pairs, **2,564 changes**, 2,318 of them contract-level.
- **Annotation sample:** a stratified, seeded sample of 180 records (150 representative + 30 targeted) was
  prepared. It was **not annotated**, so there is no accuracy figure on real APIs.

### Results

**Experiment 01: synthetic benchmark (23 cases).** Accuracy is the share of cases labelled correctly.

| Classifier | End-to-end (through oasdiff) | Per-change records |
|---|:---:|:---:|
| **rules-v1** | **0.913** (21/23) | **0.870** |
| LLM impact v3 (gpt-4.1) | 0.783 | 0.783 |
| oasdiff severity | 0.783 | 0.739 |
| LLM v3 with rules fallback | 0.826 | – |

**Experiment 02: real-world APIs (210 sampled change records).**

- 203 LLM outputs passed validation (96.7%).
- Agreement between rules and LLM was 73.9%; between oasdiff and LLM, 48.3%.

**Finding:** a hybrid works best. Deterministic rules classify most accurately, and the LLM adds evidence-grounded
reasoning about *which clients break and how*. WS2 uses that reasoning (see the `spec_impact` condition in
§6).

**Results location:** `results/final_annotation_free/annotation-free-eval-20261128T2000Z/`. It contains
`FINAL_EXPERIMENT_SUMMARY.md`, `REPRODUCE.md`, `tables/`, `figures/` and `RUN_MANIFEST.json`.

### Commands

```bash
# Any two OpenAPI 3 specs (JSON/YAML): rules + oasdiff severity, offline and free
python -m api_sentinel.analysis analyze old.yaml new.yaml --out results/_scratch/analyze/my-pair
# + LLM impact reasoner (PAID: one request per contract change, capped by --max-llm-calls)
python -m api_sentinel.analysis analyze old.yaml new.yaml --llm impact --provider openai --model gpt-4.1-2025-04-14 \
    --out results/_scratch/analyze/my-pair
# Output: report.md, results.jsonl, changes.jsonl, impacts.jsonl, handoff.json

python -m api_sentinel.dataset verify              # dataset integrity (offline)
python -m api_sentinel.analysis rules-doc          # regenerate docs/CHANGE_ANALYSIS_RULES.md
python -m api_sentinel.experiments run experiments/configs/change_analysis_rules_dev.yaml
python -m api_sentinel.experiments reproduce results/<run> --strict   # re-run, verify identical inputs
python -m api_sentinel.experiments rescore results/<run>              # recompute metrics, no model calls
python -m api_sentinel.experiments compare results/<run_a> results/<run_b>
```

---

## 6. Workstream 2: Test generation (Sriya Rallabandi)

**RQ2.** How effectively can LLMs generate valid regression tests that expose compatibility issues, and how do
context and prompting change test quality?

### What it does

| Step | What happens | Code (`src/api_sentinel/test_generation/`) |
|---|---|---|
| 1. Context | Change record, V1/V2 operation definitions and (optionally) WS1 impact go into the prompt | `spec_context.py`, `handoff.py`, `impact_adapter.py` |
| 2. Generate | gpt-4.1 (`test_generation/v2`) writes 3–6 structured JSON tests per change: request, assertions, predicted V2 outcome | `generator.py` |
| 3. Validate | Each test is checked against the V1 spec (operation exists, params conform, pointers can exist) | `validator.py` |
| 4. Repair | One re-prompt with the validator's errors | `pipeline.py` |
| 5. Execute & judge | Tests run on FastAPI V1 and V2; passes on V1 + fails on V2 = `CONFIRMED_REGRESSION` | `executor.py`, `comparator.py` |

### Guardrails

- **Tests are data, not code.** They can be validated before anything runs.
- **Deterministic judge.** Assertions are evaluated in code, not by the LLM.
- **No false breaks.** Invalid or inconclusive tests are never counted as regressions.

### Benchmark v0.1 (`benchmark/v0.1/`)

- **23 controlled cases.** Each is a FastAPI app with runnable V1 and V2 versions.
- **16 seeded regressions**, verified by 31 hand-written reference tests.
- **7 compatible changes**, including false-positive traps.
- It includes silent `200 OK` breaks. A synthetic benchmark is needed because real API version pairs have no
  runnable V1/V2 servers.

### Results (gpt-4.1, one run per condition, $1.84 for all five runs)

| Condition | Breaks found (/16) | Recall | Precision | Valid on 1st try | LLM calls |
|---|:---:|:---:|:---:|:---:|:---:|
| Hand-written tests (reference) | 16 | 1.00 | 1.00 | – | 0 |
| Change only | 13 | 0.81 | 1.00 | 74% | 32 |
| + API spec | 12 | 0.75 | 1.00 | 88% | 31 |
| + spec + worked example | 13 | 0.81 | 1.00 | 91% | 28 |
| **+ spec + WS1 impact analysis** | **14** | **0.88** | **1.00** | **93%** | 28 |
| + spec, no repair step | 14 | 0.88 | 1.00 | 92% | 23 |

- **Zero false alarms in every condition,** including both trap cases.
- **Spec context improves first-attempt validity.** It rises from 74% to 88–93%.
- **Repair fixes formatting, not detection.** It raises final validity from 92% to 99% but does not raise recall.
- **WS1's impact analysis gives the best recall** (14/16), at about 1.6¢ per change.
- **The misses need runtime data, not better prompts.** They are silent 200-OK breaks and data-dependent cases
  where the model picked IDs that do not exist.
- **Some differences are noise.** One case is 0.06 recall, and each condition ran once.

**Results location:** `results/test_generation/testgen-gpt41-<condition>-*/`. Each run directory holds
`metrics.json`, `changes.jsonl` and the config.

### Commands

```bash
M="python -m api_sentinel.test_generation"
$M --help
bash scripts/experiments/run_test_generation.sh                    # all conditions, gpt-4.1 (PAID), then compare
CONDITIONS="minimal spec" bash scripts/experiments/run_test_generation.sh
python scripts/experiments/cost_report.py                          # token spend per run
```

The full documentation is in `docs/TEST_GENERATION.md`.

---

## 7. Workstream 3: Memory and agent (Amitha Raj)

**RQ3.** Do retrieval memory of verified cases and execution feedback improve LLM-based compatibility analysis and
test generation?

### What it does

| Step | What happens | Code (`src/api_sentinel/`) |
|---|---|---|
| 1. Retrieve | Up to 3 similar past changes (fixed weighted score: change type, direction, location, method, text) supply verified tests as examples (RAG) | `memory/retrieval.py`, `features.py` |
| 2. Generate & run | WS2's generator writes tests; they are validated, run on V1 and V2 and judged | `agent/workflow.py` |
| 3. Feedback | Invalid or V1-wrong tests get one retry showing V1's real response | `agent/workflow.py` |
| 4. Store | Tests that worked are saved with provenance and reused for other APIs | `memory/store.py`, `seed.py` |
| 5. Record | Every LLM call is recorded to a cassette for exact offline replay | `agent/clients.py`, `experiment.py` |

### Guardrails

- **No same-pair leakage.** Retrieval is leave-one-pair-out.
- **No answer leakage.** Feedback shows V1 only, never V2.
- **Bounded cost.** A fixed policy with at most 4 LLM calls per change.

### Results

**Retrieval quality.** The top match is the same kind of change 89.5% of the time (precision@1), against 16.8%
for random retrieval.

**Memory × feedback ablation, gpt-4.1 (prompt v2, 23 cases).** Cells show breaks found out of 16 · recall.

| | No feedback | Feedback |
|---|:---:|:---:|
| **No memory** | 12/16 · 0.75 | 12/16 · 0.75 |
| **Memory** | 13/16 · 0.81 | **14/16 · 0.88** |

With both on, F1 rose from 0.857 to 0.903, with 1 false alarm. Feedback also cut tests that were wrong about V1 from
11.8% to 1.2%.

**Local model, Qwen2.5-14B (prompt v1).**

| | No feedback | Feedback |
|---|:---:|:---:|
| **No memory** | 7/16 · 0.44 | 10/16 · 0.63 |
| **Memory** | 5/16 · 0.31 | **11/16 · 0.69** |

F1 rose from 0.609 to 0.786. Memory *alone* hurt Qwen because the retrieved examples used a different format; feedback
fixed it.

**Full pipeline: WS1 hand-off → WS2 → WS3, gpt-4.1.**

| Condition | Breaks found | Recall | Precision | F1 | False alarms |
|---|:---:|:---:|:---:|:---:|:---:|
| Baseline (no memory, no feedback) | 12/16 | 0.750 | 0.923 | 0.828 | 1/7 |
| **Memory + feedback** | **14/16** | **0.875** | **1.000** | **0.933** | **0/7** |

Retrieved precedents did **not** change WS1's impact-classification accuracy (0.696 in both conditions).

**Case studies:**

- In `orders-id-uuid`, the model was shown V1's 404 and tested for it, and V2 returned 422, which confirmed the
  break.
- `articles-page-size-default` was caught only with memory on.

**Results location:** `results/agent/` (run directories and cassettes). The full write-up is in
[`README_WS3.md`](README_WS3.md), with design and tutorial in `docs/AGENT_MEMORY.md`.

### Commands

```bash
python -m pytest -q tests/test_agent                                                   # offline, ~10 s
python -m api_sentinel.agent retrieval-eval --k 3                                      # free
python -m api_sentinel.agent run experiments/configs/agent/offline.yaml                # free integration check
python -m api_sentinel.agent run experiments/configs/agent/gpt41_benchmark.yaml        # PAID ablation
python -m api_sentinel.agent run experiments/configs/agent/gpt41_end_to_end.yaml       # PAID full pipeline
python -m api_sentinel.agent impact-memory experiments/configs/agent/gpt41_impact_memory.yaml
bash scripts/experiments/run_agent_ollama.sh                                           # free, local Qwen
python -m api_sentinel.agent report results/agent/<run>
# Replay a paid run offline from its cassette (identical metrics, no key):
python -m api_sentinel.agent run experiments/configs/agent/gpt41_benchmark.yaml \
    --set llm.record_cassette=null --set llm.replay_cassette=results/agent/cassettes/gpt41_benchmark.jsonl
```

---

## 8. Combined results

All rows use the same 23 benchmark cases (16 real breaks, 7 safe).

- For label-only systems, `POTENTIALLY_BREAKING` counts as a flag.
- A false alarm is a safe change that got flagged.

| System | Recall | Precision | False alarms | Test evidence? |
|---|:---:|:---:|:---:|:---:|
| Diff-only (oasdiff level) | 0.94 | 0.94 | 1 | No |
| Diff-only (rules-v1) | 0.94 | 0.88 | 2 | No |
| LLM-only (impact v3) | 0.94 | 0.83 | 3 | No |
| Hybrid: diff + impact + executed tests (WS1 → WS2) | 0.88 | 1.00 | 0 | **Yes** |
| Full pipeline + memory + feedback (WS1 → WS2 → WS3) | 0.75 → **0.88** | 0.92 → **1.00** | 1 → **0** | **Yes** |

If only `BREAKING` counts as a flag, label-only recall drops to 0.81 (oasdiff), 0.62 (rules) and 0.50 (LLM).

**Takeaway.** Label-only systems point at *possible* breaks and either miss regressions or raise false alarms. The
full pipeline confirmed 14 of 16 breaks with 0 false alarms, and every alert comes with a failing test.

**Takeaways by research question:**

1. **RQ1.** Rules classify best (91.3%). GPT-4.1 adds evidence-grounded impact reasoning about which clients
   break.
2. **RQ2.** LLMs can write tests that prove breaks. With spec + impact context, 14/16 were confirmed with 0 false
   alarms.
3. **RQ3.** Memory + feedback make tests more reliable. Tests that were wrong about V1 fell from 12% to 1%, and on
   WS1's real output the full pipeline found 14/16 breaks with 0 false alarms.

---

## 9. Demo guide

### Web UI (`demo_ui/`)

```bash
python demo_ui/server.py        # http://127.0.0.1:8765
```

The UI is plain HTML/CSS/JS served by a standard-library Python server. There is no build step and no internet
dependency, so it works offline.

**Steps on the Run page:**

1. Pick an API pair (e.g. `users-email-removed`).
2. Pick a source and press **Run**.
3. **Compare APIs.** The V1/V2 diff is highlighted.
4. **Understand impact.** Shows the rules, oasdiff and GPT-4.1 impact outputs, each with "what ran in the backend".
5. **Tests and verdicts.** Every generated test with its V1 and V2 results and outcome.
6. **Verdict card.** `BREAKING: confirmed by N tests` or `no break confirmed`.

**Other pages:**

- Change analysis
- Evaluation (results tables, confusion matrices)
- Research
- Settings (sources, SHA-256 provenance, replay check)

| Source | What runs | Needs |
|---|---|---|
| Recorded WS1+WS2+WS3 (default) | Plays back gpt-4.1 runs for all 23 pairs; the Memory and Feedback toggles select one of four conditions | nothing |
| Re-execute tests (offline) | Re-runs the recorded tests against fresh V1/V2 services (no LLM) | `SENTINEL_CHECKOUT` |
| Live gpt-4.1 | The real pipeline end to end; shows a cost estimate and requires confirmation | `SENTINEL_ALLOW_LIVE=1` + key |

The UI labels every result as **recorded, re-executed or live**. Offline modes remove API keys from the
subprocess environment. `python demo_ui/verify_replays.py` checks that every replay matches its recording.

### CLI (`demo/app.py`)

```bash
python demo/app.py users-email-removed                              # offline replay
python demo/app.py users-email-removed --provider openai            # live gpt-4.1 (paid)
python demo/app.py users-email-removed --no-memory --no-feedback    # WS2 alone, for comparison
```

**Sample inputs:** `demo/sample_inputs.json` (6 representative pairs).

**Expected output** for `users-email-removed`:

- WS1 flags the `email` response property as removed;
- memory retrieves 3 similar verified cases;
- the generated tests pass on V1 and fail on V2;
- the verdict is **BREAKING**, matching the ground truth.

> **Demo recording:** _[placeholder: link to the recorded walkthrough of the live system]_

---

## 10. Reproducing the experiments

Every run directory stores:

- `config.yaml`
- `metadata.json` (git commit, model version, prompt hash, dataset/benchmark hash, seed, timing, token usage)
- `predictions.jsonl` or `changes.jsonl`
- `metrics.json`
- `error_analysis.csv`

Paid runs also keep a cassette of every LLM response.

| What | Command | Cost |
|---|---|---|
| WS1 final evaluation | see `results/final_annotation_free/annotation-free-eval-20261128T2000Z/REPRODUCE.md` | paid (gpt-4.1) or replay |
| WS1 offline dev suite | `bash scripts/experiments/run_offline_dev.sh` | free |
| WS2 ablation | `bash scripts/experiments/run_test_generation.sh` | ≈ $1.84 |
| WS3 ablation | `python -m api_sentinel.agent run experiments/configs/agent/gpt41_benchmark.yaml` | ≈ $0.89, or free with the cassette |
| WS3 local model | `bash scripts/experiments/run_agent_ollama.sh` | free (local GPU) |
| Re-score any run | `python -m api_sentinel.experiments rescore results/<run>` | free |

**Pinned versions:**

- model `gpt-4.1-2025-04-14`, temperature 0
- oasdiff 1.39.0
- Python packages in `requirements.txt`
- prompts in `src/api_sentinel/prompts/<task>/<version>.yaml`, never edited after use

**Reproduction limits:**

- Live LLM output is not bit-for-bit deterministic even at temperature 0. Use the cassettes for exact replay.
- Two WS3 calls timed out during the live run and are replayed as the same failures.

---

## 11. Data

| Path | Contents |
|---|---|
| `benchmark/v0.1/` | 23 synthetic cases: V1/V2 specs, FastAPI V1/V2 apps, reference tests, ground truth |
| `data/real/` | Real-world pilot: frozen version selection, raw oasdiff findings, normalized candidate changes, provenance (commit SHAs, URLs, checksums) |
| `data/analysis/` | WS1 input splits: `dev.jsonl` (30 records, used for prompt/rule development) and `eval_unlabeled.jsonl` (180 held-out records) |
| `data/sample/`, `data/synthetic/` | Hand-written sample records and synthetic change records |
| `annotations/pilot_v0.1/` | Annotation sample, guidelines, assignments, resolved evidence |

- **Spec cache.** The raw upstream spec files are git-ignored, and `scripts/dataset/run_pilot.sh` re-downloads them.
  They are checksum-verified against the provenance files.
- **Evaluation hygiene.** Nothing was tuned on the held-out split, and the dev split is disjoint from it.
- **Further reading.** `data/README.md`, `docs/DATASET_RESEARCH.md`, `docs/SAMPLING_METHODOLOGY.md`.

---

## 12. Tests

```bash
python -m pytest -q                        # whole project: unit + integration, offline, no API key
python -m pytest -q tests/test_agent       # WS3 only
python -m pytest demo_ui/tests -q          # demo smoke tests: bundle, server endpoints, front-end logic
SENTINEL_CHECKOUT=$PWD SENTINEL_PYTHON=$PWD/.venv/bin/python python -m pytest demo_ui/tests -q   # + real re-execution
```

What the tests cover:

- **Dataset:** normalization, sampling, store idempotency.
- **Change analysis:** rules, output validation, prompt versions.
- **Experiment runner:** consecutive-error stop, reproduce/rescore, metrics.
- **Test generation:** validator, executor, judge, hand-off.
- **Agent:** memory, retrieval, feedback, cassette replay.
- **Demo UI server:** rejects unsafe or unknown pair names, refuses live runs without explicit confirmation, and the
  recorded data contains no secrets.
- **Live provider tests:** opt-in and skipped without a key.

---

## 13. Cost

The figures use OpenAI list prices for gpt-4.1 ($2 per million input tokens, $8 per million output tokens).

| Run | Cost |
|---|---|
| WS2: five conditions × 23 changes | $1.84 total (about 1.6¢ per change) |
| WS3: memory × feedback ablation, 4 × 23 | about $0.89 (70 calls) |
| One live demo pair | about 1–2¢ |
| Demo replay, tests, re-scoring | $0 |

---

## 14. Troubleshooting

| Symptom | Fix |
|---|---|
| UI says "Live GPT-4.1 is disabled" | Expected. Restart with `SENTINEL_ALLOW_LIVE=1` and set `OPENAI_API_KEY` in `.env`. |
| Re-execute sources are greyed out | Start the server with `SENTINEL_CHECKOUT=$PWD SENTINEL_PYTHON=$PWD/.venv/bin/python`. |
| `ModuleNotFoundError: api_sentinel` | Activate the venv and run `pip install -r requirements.txt`, or set `export PYTHONPATH=src`. |
| `oasdiff version mismatch` | Install exactly oasdiff 1.39.0. Only needed for new spec pairs. |
| Replay error "prompt not in cassette" | The config or prompt differs from the recorded run. Replays never guess, so use the committed config. |
| Port 8765 is in use | `python demo_ui/server.py --port 9000` |
| Ollama runs out of memory | Use the 16k-context Modelfile in `experiments/configs/agent/ollama/`. The model needs about 9 GB. |
| Windows encoding errors | Set `PYTHONUTF8=1`. |

---

## 15. Limitations and future work

**Limitations**

- **Benchmark size.** It has 23 runnable cases, and each setup was run once, so the differences are not
  statistically significant.
- **Model and service scope.** Only gpt-4.1 and Qwen2.5-14B (WS3) were tested, and only against mock services.
- **Who labelled.** The benchmark and its labels were written by the team. The real-API annotation sample was not
  labelled, so there is no real-world accuracy.
- **Breaks we cannot catch yet.** Two breaks need runtime data: silent 200-OK content changes and data-dependent
  IDs.

**Next steps, guided by the error analysis**

- Run each setup several times and report confidence intervals.
- Give the generator real V1 IDs and example responses.
- Write tests that span several calls and compare V1 and V2 response content.
- Grow the benchmark to about 40 cases and try real API versions.

---

## 16. Repository layout

```
api-sentinel/
├── README.md                  this file
├── README_WS3.md              Workstream 3 research write-up
├── requirements.txt           pinned dependencies   ·  pyproject.toml  ·  .env.example (no secrets)
├── src/api_sentinel/          shared implementation used by experiments AND demos
│   ├── dataset/               WS1: spec collection, oasdiff, normalization, evidence, sampling
│   ├── analysis/              WS1: rules, baselines, LLM predictors, output validation, analyze command
│   ├── schemas/               shared ChangeRecord contract
│   ├── test_generation/       WS2: generator, validator, executor, judge, benchmark runner
│   ├── memory/                WS3: SQLite memory, retrieval
│   ├── agent/                 WS3: agent workflow, record/replay clients, experiments
│   ├── experiments/           runner, LLM providers, metrics, reproduce/rescore/compare
│   └── prompts/               versioned, frozen prompt templates
├── demo/                      CLI demo (app.py) + sample_inputs.json
├── demo_ui/                   web demo (server.py, static/, bundle.py, tests/, verify_replays.py)
├── benchmark/v0.1/            23 runnable V1/V2 cases
├── data/  annotations/        real-world pilot dataset and annotation sample
├── experiments/configs/       reproducible configs for every experiment
├── scripts/                   dataset and experiment launch scripts
├── results/                   committed runs: final_annotation_free/ (WS1), test_generation/ (WS2), agent/ (WS3)
├── docs/                      design, methodology, tutorials
└── tests/                     unit + integration tests
```

---

## 17. Documentation index

| Document | Topic |
|---|---|
| `docs/CHANGE_ANALYSIS.md` | WS1 design and evaluation |
| `docs/CHANGE_ANALYSIS_RULES.md` | All 55 rules (generated) |
| `docs/SCHEMAS.md` | Shared change-record contract |
| `docs/OASDIFF.md` | oasdiff installation and usage |
| `docs/PILOT_REPORT.md`, `docs/DATASET_RESEARCH.md` | Real-world dataset |
| `docs/SAMPLING_METHODOLOGY.md`, `docs/ANNOTATION_GUIDELINES.md` | Annotation sample and label definitions |
| `docs/EXPERIMENT_METHODOLOGY.md`, `docs/METHODOLOGY_FREEZE.md` | Experiment protocol and frozen decisions |
| `docs/TEST_GENERATION.md` | WS2 design, benchmark, commands |
| `docs/AGENT_MEMORY.md`, `README_WS3.md` | WS3 design, tutorial, full results |
| `docs/reproducibility.md` | Provenance and replay |
| `demo_ui/README.md` | Web demo details |

**Acknowledgements:**

- [oasdiff](https://github.com/oasdiff/oasdiff) for the structural diff.
- OpenAI gpt-4.1 and Qwen2.5-14B (via Ollama) as the LLMs.
- FastAPI and HTTPX for the mock services and test execution.
- Public OpenAPI specifications from Stripe, GitHub, Twilio, DigitalOcean, Xero and Netlify.
