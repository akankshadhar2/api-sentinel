# Workstream 3: Agent, Retrieval Memory and Execution Feedback

**Technical documentation** · design, usage, cost and troubleshooting

| | |
|---|---|
| **Research question** | Does retrieval memory and execution feedback improve LLM-based API compatibility analysis and regression-test generation? |
| **Source code** | `src/api_sentinel/agent/`, `src/api_sentinel/memory/` |
| **Demonstration** | `demo/app.py` |
| **Tests** | `tests/test_agent/` (offline) |
| **Configurations** | `experiments/configs/agent/` |
| **Results** | `results/agent/` |
| **Research report** | [`README_WS3.md`](../README_WS3.md) |

Workstream 1 and Workstream 2 components are used unchanged, through their documented integration surfaces.

## Contents

1. [Architecture](#1-architecture)
2. [Design decisions](#2-design-decisions)
3. [Prompt sections added by the agent](#3-prompt-sections-added-by-the-agent)
4. [Experiments and metrics](#4-experiments-and-metrics)
5. [Results summary](#5-results-summary)
6. [Tutorial](#6-tutorial)
7. [Cost](#7-cost)
8. [Troubleshooting](#8-troubleshooting)
9. [Limitations](#9-limitations)

## 1. Architecture

```mermaid
flowchart LR
    subgraph WS1[Workstream 1]
        A[V1 and V2 specifications] --> B[analyze]
        B --> C[changes.jsonl<br/>impacts.jsonl<br/>handoff.json]
    end
    subgraph WS3[Workstream 3 agent: one task per change]
        D[1 Retrieve memory] --> E[2 Generate tests]
        E --> F[3 Execute on V1 and V2]
        F --> G[4 Execution feedback<br/>V1 only]
        G --> E
        F --> H[5 Store verified tests]
    end
    C --> D
    M[(SQLite memory<br/>changes, impacts,<br/>verified tests)] --> D
    H --> M
    F --> R[report.md, changes.jsonl,<br/>metrics.json, memory.sqlite]
```

Steps 2 and 3 are Workstream 2's `TestGenerator` (with validation and one validator-driven repair) and `verify_test`.

| Module | Responsibility |
|---|---|
| `memory/store.py` | SQLite store with two relations: `changes` (change record, features, label and label provenance, impact) and `tests` (test, outcome, verified flag, evidence). Schema version `memory-0.1`. |
| `memory/features.py` | Deterministic features: change type, family, normalized direction, method, path, location and tokens. |
| `memory/retrieval.py` | Weighted similarity (structural features and TF-IDF), leave-one-pair-out exclusion, top-k selection. |
| `memory/seed.py` | Seeding from the benchmark (re-verified reference tests) and from Workstream 1 hand-offs. |
| `memory/evaluation.py` | Retrieval-quality evaluation without any LLM. |
| `agent/workflow.py` | The agent: tool calls, feedback loop, final test selection, trace and result rows. |
| `agent/context.py` | The prompt sections added by the agent (memory and execution feedback) and their integrity rules. |
| `agent/clients.py` | `ContextClient` (adds context without editing other workstreams' prompts), `RecordingClient`, `ReplayClient`. |
| `agent/tasks.py` | Tasks built from the benchmark or from Workstream 1 hand-offs. |
| `agent/experiment.py` | Experimental conditions, metrics, paired comparison and provenance. |
| `agent/impact_memory.py` | Workstream 1 impact classification with and without retrieved precedents. |
| `agent/report.py` | Results report of a run (tables, per-change CSV and figure), computed from the run's files. |
| `agent/cli.py` | Command-line interface (`python -m api_sentinel.agent`). |

## 2. Design decisions

| Decision | Rationale |
|---|---|
| **Fixed tool policy instead of free-form LLM planning** | Runs are reproducible, the number of model calls is bounded (at most `1 + max_feedback_rounds` generations, each with Workstream 2's repair limit), and validation and execution can never be skipped. The LLM writes tests; deterministic tools establish what is true. |
| **Context added by wrapping the LLM client** | Workstream 1 and 2 prompts are versioned and frozen (`METHODOLOGY_FREEZE.md`). `ContextClient` appends a clearly headed section to the user message they rendered, so no prompt file or teammate code changes, and the conditions without memory or feedback are byte-identical to Workstream 2's prompts. |
| **Structural and lexical similarity instead of embeddings** | Every score decomposes into named parts, results are deterministic, and retrieval works offline at no cost. Change type and direction carry most of the signal; TF-IDF over messages, paths and field names breaks ties. |
| **Leave-one-pair-out retrieval** | The memory is seeded with the whole benchmark, but a query never sees its own specification pair, so memory can help only by transfer from other APIs. The stricter `exclusion: path` also hides items on the same operation path. |
| **Only verified tests serve as examples** | A remembered test is shown to the model only if it was executed on V1 and V2 with a conclusive outcome; reference tests are re-executed when the memory is seeded. Tests that failed on V1 are retained for analysis but never shown. |
| **Execution feedback reports V1 only** | Showing V2's behavior would let the agent find a regression by reading the answer. V1 is the baseline the tests must describe, so V1 observations can repair wrong tests without revealing the outcome. Enforced by `test_feedback_never_shows_v2_results`. |
| **Labels require provenance** | `label_source` must be `provisional_gold` or `human`. Predictions from rules, LLMs or oasdiff are never stored as labels; the store enforces this. |
| **Recorded responses (cassettes)** | Every live response is recorded, and replaying the cassette reproduces a run offline exactly. A prompt absent from the cassette is an error, never a guess; with `llm.replay_misses: error`, a call that failed during the live run, and was therefore never recorded, replays as the same failure. |

## 3. Prompt sections added by the agent

**Retrieval memory** (test generation), up to *k* = 3 changes with up to two verified tests each:

```
## Memory: verified tests from similar past API changes (retrieved by the agent)
These come from OTHER APIs ... Use them only as patterns ... Do NOT copy paths, parameters, fields or values that
the V1 definition above does not contain ...
### Past change 1 (similarity 0.52): optional_property_added (response) on GET /users/{user_id}
Verified test (outcome on that API: COMPATIBLE): {"assertions": [...], "category": "compatibility", "request": {...}}
```

**Execution feedback**, after a round that produced an invalid test, a test that is wrong about V1, or a test that
failed to run on V1:

```
## Execution feedback from the previous round (V1 only)
### Tests that need fixing
- {test}  Problem: wrong about V1. Actual V1 response: status 200, body {"id": 2, "name": "Bob", ...};
  failed on V1: assertion 0: ...
### Tests that worked (keep or improve)
```

**Precedents** (impact classification): the *k* most similar changes from other pairs with their reviewed labels,
introduced as context that is not evidence about the change under analysis and must never be cited as evidence.

## 4. Experiments and metrics

| Experiment | Command | Model access |
|---|---|---|
| Retrieval quality (*k* = 1, 3, 5; pair and path exclusion) | `python -m api_sentinel.agent retrieval-eval --k 3` | none |
| Integration check, all four conditions | `python -m api_sentinel.agent run experiments/configs/agent/offline.yaml` | none |
| Memory × feedback ablation, gpt-4.1 | `python -m api_sentinel.agent run experiments/configs/agent/gpt41_benchmark.yaml` | OpenAI API |
| Memory × feedback ablation, local model | `bash scripts/experiments/run_agent_ollama.sh` | local (Ollama) |
| End to end: Workstream 1 hand-off → generation → execution | `python -m api_sentinel.agent run experiments/configs/agent/gpt41_end_to_end.yaml` | OpenAI API |
| Impact classification with and without precedents | `python -m api_sentinel.agent impact-memory experiments/configs/agent/gpt41_impact_memory.yaml` | OpenAI API |
| Results report for any run | `python -m api_sentinel.agent report results/agent/<run>` | none |

**Conditions.** The first configured condition is the reference for all paired tests.

| Condition | Memory | Execution feedback | Description |
|---|:---:|:---:|---|
| `baseline` | off | off | Workstream 2's system unchanged (same prompt, model and settings) |
| `feedback` | off | on | One round of V1 execution feedback |
| `memory` | on | off | Retrieved verified tests from other pairs; online memory |
| `memory_feedback` | on | on | Both mechanisms |

**Metrics.** Each condition reports Workstream 2's metrics, computed by `test_generation/evaluation.py` from rows in
its exact format: first-answer validity, validity after repair, inconclusive rate, coverage, detection precision,
recall and F1, and false positives. Workstream 3 adds the following:

| Metric | Definition |
|---|---|
| `feedback_triggered_rate` | Share of tasks with at least one feedback round |
| `tests_recovered_by_feedback` | Conclusive tests in the final suite that the first round did not produce |
| `memory_hit_rate`, `mean_memory_hits`, `mean_top_similarity` | Use of retrieval |
| `same_type_top_hit_rate` | Share of tasks whose top memory hit has the query's change type |
| `mean_context_chars` | Size of the added context |
| `verified_tests_stored` | Verified tests added to the memory during the run |

`comparison.md` reports paired exact McNemar tests against the baseline on two outcomes per change: detection
correct (detected equals seeded regression) and covered (at least one conclusive test).

**Units of analysis.** In benchmark mode the unit is a benchmark change, with ground truth `seeded_regression`. In
hand-off mode the unit is a specification pair, because Workstream 1 may split or merge changes differently from the
benchmark records; a pair is a seeded regression when any of its changes is.

## 5. Results summary

The full analysis is in [`README_WS3.md`](../README_WS3.md).

**Retrieval quality** (`results/agent/retrieval/`, leave-one-pair-out, 23 queries). Family-level precision@1 is
0.895 against 0.168 for random retrieval. Type-level precision@1 is 0.000 under pair exclusion and 0.333 under path
exclusion, because changes on the same mock API outrank same-type changes on other APIs.

**Memory × feedback ablation.**

| Experiment | Metric | baseline | feedback | memory | memory + feedback |
|---|---|:---:|:---:|:---:|:---:|
| A: Qwen2.5-14B, prompt v1 | Regressions detected (of 16) | 7 | 10 | 5 | **11** |
| | Recall / precision / F1 | 0.438 / 1.000 / 0.609 | 0.625 / 0.909 / 0.741 | 0.312 / 0.833 / 0.455 | **0.688** / 0.917 / **0.786** |
| | False alarms (of 7) | 0 | 1 | 1 | 1 |
| B: gpt-4.1, prompt v2 | Regressions detected (of 16) | 12 | 12 | 13 | **14** |
| | Recall / precision / F1 | 0.750 / 1.000 / 0.857 | 0.750 / 1.000 / 0.857 | 0.812 / 0.929 / 0.867 | **0.875** / 0.933 / **0.903** |
| | False alarms (of 7) | 0 | 0 | 1 | 1 |

No paired McNemar test is significant at α = 0.05. Run directories:
`results/agent/agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981/` and
`results/agent/agent-gpt41-benchmark-20261204T034905Z-5ae6f4a0/`, with recorded responses in
`results/agent/cassettes/`. The end-to-end and impact-memory configurations have not been run, and no result is
claimed for them.

## 6. Tutorial

### 6.1 Installation

Requirements: Python 3.11 or later (tested with 3.12 on Windows 11) and about 200 MB of disk space. No GPU is needed
except for the local-model experiment.

```bash
python -m venv .venv
source .venv/bin/activate              # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
export PYTHONPATH=src                  # PowerShell: $env:PYTHONPATH = "src"
export PYTHONUTF8=1                    # Windows: read files as UTF-8 (PowerShell: $env:PYTHONUTF8 = "1")
python -m pytest -q tests/test_agent   # Workstream 3 tests, offline, about 10 seconds
```

For live OpenAI runs, copy `.env.example` to `.env` and set `OPENAI_API_KEY`. The `.env` file is excluded from
version control.

### 6.2 Demonstration

**Interactive dashboard.** `python demo/ws3_dashboard/server.py --open` serves the results of both experiments, runs
the agent on any benchmark change in any configuration with each step streamed to the page (recorded gpt-4.1 answers
offline, or live gpt-4.1 with an API key), and queries the retrieval memory live. See `demo/ws3_dashboard/README.md`.

**Command line.**

```bash
python demo/app.py --list                  # sample inputs and all benchmark pairs
python demo/app.py users-email-removed     # offline: replays the recorded gpt-4.1 run
```

The demonstration runs one specification pair through four steps: change analysis (Workstream 1), retrieval memory,
test generation with execution and feedback, and a summary that compares the verdict with the benchmark's ground
truth. By default it replays recorded gpt-4.1 responses (`results/agent/cassettes/demo.jsonl`), which cover the six
sample pairs with the default settings, so no API key is required. For `users-email-removed` the expected result is
two `CONFIRMED_REGRESSION` tests asserting that `/email` is present (they hold on V1 and fail on V2), a `COMPATIBLE`
negative test, and the assessment *correct*. The sample `users-nickname-added` reproduces the known false-alarm
pattern discussed in `README_WS3.md`, Section 4.4. Pairs or settings without a recording fall back to an offline
placeholder model that exercises the workflow without producing meaningful tests.

Each run writes `report.md`, `trace.json`, `changes.jsonl` and `memory.sqlite` to
`results/_scratch/demo/<pair>-<UTC timestamp>/`.

Live demonstration with the OpenAI API:

```bash
python demo/app.py users-email-removed --provider openai
python demo/app.py users-email-removed --provider openai --no-memory --no-feedback   # Workstream 2 alone
```

### 6.3 Running and reproducing experiments

Every run writes `config.yaml`, `metadata.json` (git commit and dirty state, package versions, benchmark and prompt
hashes, model and replay status), per-condition `changes.jsonl`, `metrics.json`, `error_analysis.csv` and
`memory.sqlite`, and `comparison.md` and `comparison.csv`. A recorded run is reproduced offline as follows:

```bash
python -m api_sentinel.agent run experiments/configs/agent/gpt41_benchmark.yaml \
    --set llm.record_cassette=null --set llm.replay_cassette=results/agent/cassettes/gpt41_benchmark.jsonl
python -m api_sentinel.agent show results/agent/<run>
python -m api_sentinel.agent report results/agent/<run>
```

### 6.4 Local model

Install [Ollama](https://ollama.com), then run `ollama pull qwen2.5:14b` (about 9 GB) and
`ollama create qwen2.5-14b-16k -f experiments/configs/agent/ollama/Modelfile`. The Modelfile fixes a 16k context;
the default is shorter and silently truncates prompts that include memory and feedback. Ollama serves an
OpenAI-compatible API, so the unchanged OpenAI client is directed to it with
`OPENAI_BASE_URL=http://127.0.0.1:11434/v1`, which `scripts/experiments/run_agent_ollama.sh` sets. The 14B model needs
a GPU with about 12 GB of memory; on an RTX 5080 Laptop GPU the four-condition run takes about three hours.

### 6.5 Persistent memory file

```bash
python -m api_sentinel.agent memory-build results/_scratch/memory.sqlite \
    --handoff-root results/final_annotation_free/annotation-free-eval-20261128T2000Z/runs/synthetic-e2e-analyze-v3-20261128T195708Z
python -m api_sentinel.agent memory-stats results/_scratch/memory.sqlite
```

## 7. Cost

Prices are OpenAI list prices for gpt-4.1 at the time of writing ($2 per million input tokens and $8 per million
output tokens) and should be checked against current pricing.

| Activity | Measured usage | Cost |
|---|---|---|
| Memory × feedback ablation, gpt-4.1 (four conditions, 23 changes) | 70 calls; 205,614 input and 59,844 output tokens | about $0.89 |
| Demonstration recording, gpt-4.1 (six sample pairs) | 15 calls; 58,087 input and 12,035 output tokens | about $0.21 (about $0.035 per pair) |
| Memory × feedback ablation, Qwen2.5-14B (local) | 249 calls | none (local hardware) |
| Retrieval evaluation, tests, offline demonstration and replays | no model calls | none |

The end-to-end and impact-memory configurations are estimated at $1–3 and about $0.50 respectively.

## 8. Troubleshooting

| Symptom | Cause and resolution |
|---|---|
| `No OpenAI credentials found` | Create `.env` from `.env.example` and set `OPENAI_API_KEY`, or use a replay cassette. |
| `AuthenticationError: Incorrect API key` although `.env` is correct | An `OPENAI_API_KEY` set in the system environment takes precedence over `.env`. Remove or update the system variable. |
| A long run stopped (sleep, crash, interruption) | Run the same command again. Every response is written to the cassette and synced to disk as it arrives, so the re-run answers all recorded calls from it and sends only the missing ones. A half-written last line is skipped and that call is repeated. |
| `Prompt ... is not in cassette` | Replay requires the exact recorded configuration. Revert the configuration change or record again with a live model. |
| `UnicodeDecodeError: 'charmap' codec ...` (Windows) | Set `PYTHONUTF8=1`. |
| Two `tests/test_dataset_sampling.py` failures on Windows | Workstream 1's sampling writer emits CRLF line endings on Windows while the committed files use LF. Unrelated to Workstream 3; the tests pass on Linux and macOS. |
| Many byte-identity or fingerprint test failures after cloning on Windows | Git converted line endings. Run `git config core.autocrlf false`, then `git rm --cached -r . && git reset --hard`. |
| `Benchmark specs do not match their apps` | A benchmark application changed; run `python -m api_sentinel.test_generation export-specs` (Workstream 2). |
| Every test is `INVALID_TEST` | Expected with the offline placeholder model. With a real model, inspect `first_errors` in `error_analysis.csv`. |
| `memory schema memory-0.0, expected memory-0.1` | The memory file was created by another version; rebuild it with `memory-build`. |

## 9. Limitations

- The benchmark has 23 pairs, most with a distinct change type, so retrieval has few same-type neighbors and paired
  tests have low statistical power. Results are evidence on a controlled benchmark, not on production APIs.
- The similarity weights were set before evaluation; tuning them would require a separate development split.
- Pairs that share a mock API (for example the `users-*` pairs) share paths, which makes `exclusion: pair` easier
  than an unseen API would be; `exclusion: path` is the stricter setting.
- Impact-memory labels are the benchmark's provisional labels rather than reviewed gold labels.
- The agent policy is fixed; a model-driven planner could select tools adaptively, at the cost of reproducibility.
- One feedback round is used by default; each additional round costs at most `generation.max_attempts` calls.
