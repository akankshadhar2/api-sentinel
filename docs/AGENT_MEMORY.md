# Workstream 3: agent, retrieval memory and execution feedback

> Owner: Amitha. Code: `src/api_sentinel/agent/`, `src/api_sentinel/memory/`. Demo: `demo/app.py`.
> Tests: `tests/test_agent/` (offline). Configs: `experiments/configs/agent/`. Results: `results/agent/`.
> Workstream 1 and Workstream 2 code is used **unchanged** through its documented integration surfaces.

**Research question:** Does retrieval memory and execution feedback improve LLM-based API compatibility analysis
and regression-test generation?

## Architecture

```
                 Workstream 1 hand-off                     Workstream 3 agent (one task = one change)
 V1 spec ─┐      changes.jsonl  (ChangeRecord)      ┌──────────────────────────────────────────────────────┐
          ├─► analyze ─► impacts.jsonl (impact v3) ─►│ 1 retrieve_memory   SQLite memory, other spec pairs only│
 V2 spec ─┘      handoff.json   (manifest)          │ 2 generate_tests    WS2 TestGenerator (+ validation,    │
                                                    │                     + 1 validator repair)              │
                       memory (SQLite) ◄────────────│ 3 execute_tests     WS2 verify_test on V1 and V2        │
                       changes · impacts · verified │ 4 execution feedback  V1 observations only → back to 2 │
                       tests · provenance  ────────►│ 5 store_memory      verified tests for later tasks     │
                                                    └──────────────────────────────────────────────────────┘
                                                                   │ verdicts, trace, metrics
                                                                   ▼
                                           report.md · changes.jsonl · metrics.json · memory.sqlite
```

| Module | Role |
|---|---|
| `memory/store.py` | SQLite store: `changes` (change record, features, label + label provenance, impact) and `tests` (test, outcome, verified flag, evidence). Schema-versioned (`memory-0.1`). |
| `memory/features.py` | Deterministic features: change type, family, normalized direction, method, path, location, tokens. |
| `memory/retrieval.py` | Weighted similarity (structure + TF-IDF), leave-one-pair-out exclusion, top-k. |
| `memory/seed.py` | Seed from the benchmark (re-verified reference tests) and from Workstream 1 hand-offs. |
| `memory/evaluation.py` | Retrieval quality without any LLM. |
| `agent/workflow.py` | The agent: tool calls, feedback loop, final test selection, trace, rows for metrics. |
| `agent/context.py` | The prompt sections the agent adds (memory, execution feedback) and their integrity rules. |
| `agent/clients.py` | `ContextClient` (adds context to WS1/WS2 prompts without editing them), `RecordingClient`, `ReplayClient`. |
| `agent/tasks.py` | Tasks from the benchmark or from Workstream 1 hand-offs (end to end). |
| `agent/experiment.py` | Conditions (memory/feedback on/off), metrics, paired comparison, provenance. |
| `agent/impact_memory.py` | Workstream 1 impact classification with vs without retrieved precedents. |

## Design decisions (and why)

| Decision | Reason |
|---|---|
| **Fixed tool policy, not free-form LLM planning.** | Every run is reproducible, cost is bounded (≤ `1 + max_feedback_rounds` generations, each with WS2's repair limit), and the model cannot skip validation or execution. The LLM does what it is good at (writing tests); deterministic tools decide what is true. |
| **Context is added by wrapping the LLM client.** | Workstream 1 and 2 prompts are versioned and frozen (`METHODOLOGY_FREEZE.md`). `ContextClient` appends a clearly headed section to the user message they rendered, so no prompt file or teammate code changes, and the "off" conditions are byte-identical to Workstream 2's prompts. |
| **Structured + lexical similarity, no embedding API.** | Explainable (every score has per-part values), deterministic, free, works offline. The change type and direction carry most of the signal; TF-IDF on messages, paths and field names breaks ties. |
| **Leave-one-pair-out retrieval.** | The memory is seeded with the whole benchmark, but a query never sees its own spec pair, so memory can only help by transfer from other APIs. A stricter `exclusion: path` also hides items on the same operation path. |
| **Only verified tests are examples.** | A remembered test is shown to the model only if it was executed on V1 and V2 with a conclusive outcome (reference tests are re-executed when the memory is seeded). Tests that failed on V1 are kept for analysis but never shown. |
| **Execution feedback shows V1 only.** | Showing V2's behavior would let the agent "find" a regression by reading the answer. V1 is the baseline the tests must describe, so V1 observations can fix wrong tests without leaking the outcome. Tested in `test_feedback_never_shows_v2_results`. |
| **Labels need provenance.** | `label_source` must be `provisional_gold` or `human`. Rule, LLM or oasdiff predictions are never stored as labels (enforced by the store). |
| **Record / replay cassettes.** | Paid runs are recorded; replaying the cassette reproduces the run offline exactly (a prompt not in the cassette is an error, never a guess; `llm.replay_misses: error` replays a call that failed live, and so was never recorded, as the same failure). |

## Prompt sections added by the agent

Memory (test generation), up to `k = 3` changes × 2 verified tests:

```
## Memory: verified tests from similar past API changes (retrieved by the agent)
These come from OTHER APIs ... Use them only as patterns ... Do NOT copy paths, parameters, fields or values that
the V1 definition above does not contain ...
### Past change 1 (similarity 0.52): optional_property_added (response) on GET /users/{user_id}
Verified test (outcome on that API: COMPATIBLE): {"assertions": [...], "category": "compatibility", "request": {...}}
```

Execution feedback (after a round with an invalid, wrong-about-V1 or erroring test):

```
## Execution feedback from the previous round (V1 only)
### Tests that need fixing
- {test}  Problem: wrong about V1. Actual V1 response: status 200, body {"id": 2, "name": "Bob", ...};
  failed on V1: assertion 0: ...
### Tests that worked (keep or improve)
```

Precedents (impact classification): the k most similar other-pair changes with their reviewed label, introduced as
"not evidence about the change above: never cite them as evidence ids".

## Experiments

| Experiment | Command | Cost |
|---|---|---|
| Retrieval quality (k = 1, 3, 5; pair / path exclusion) | `python -m api_sentinel.agent retrieval-eval --k 3 --out ...` | free |
| Plumbing check, all four conditions | `python -m api_sentinel.agent run experiments/configs/agent/offline.yaml` | free |
| **Main:** memory × feedback on the controlled benchmark | `python -m api_sentinel.agent run experiments/configs/agent/gpt41_benchmark.yaml` | paid |
| End to end: WS1 hand-off → WS2 → execution, baseline vs memory+feedback | `python -m api_sentinel.agent run experiments/configs/agent/gpt41_end_to_end.yaml` | paid |
| WS1 impact classification with vs without precedents | `python -m api_sentinel.agent impact-memory experiments/configs/agent/gpt41_impact_memory.yaml` | paid |
| All of the above | `bash scripts/experiments/run_agent.sh` | paid |
| **Main, on a free local model** (Qwen2.5 14B via Ollama) | `bash scripts/experiments/run_agent_ollama.sh` | free |
| Results report (tables, per-change CSV, figure) for any run | `python -m api_sentinel.agent report results/agent/<run>` | free |

**Free local model.** Install [Ollama](https://ollama.com), then `ollama pull qwen2.5:14b` (~9 GB) and
`ollama create qwen2.5-14b-16k -f experiments/configs/agent/ollama/Modelfile` (pins a 16k context: the default is
shorter and silently truncates prompts that include memory and feedback). Ollama serves an OpenAI-compatible API, so
the unchanged OpenAI client is pointed at it with `OPENAI_BASE_URL=http://127.0.0.1:11434/v1` (the run script sets
this). Needs a GPU with ~12 GB of memory for the 14B model; on an RTX 5080 Laptop GPU it generates about 15 tokens/s,
so the four-condition benchmark run takes several hours.

Conditions (`conditions:` in the config; the first one is the baseline of the paired tests):

| Condition | Memory | Execution feedback | Meaning |
|---|---|---|---|
| `baseline` | off | off | Workstream 2's system as is (same prompt, model, settings) |
| `feedback` | off | on | + one round of V1 execution feedback |
| `memory` | on | off | + retrieved verified tests (other pairs; online memory) |
| `memory_feedback` | on | on | both |

**Metrics.** Every condition reports Workstream 2's metrics unchanged (`test_generation/evaluation.py`: first-answer
validity, validity after repair, inconclusive rate, coverage, detection precision/recall/F1, false positives, cost),
computed from rows in its exact format, plus Workstream 3 metrics:

| Metric | Definition |
|---|---|
| `feedback_triggered_rate` | tasks with at least one feedback round |
| `tests_recovered_by_feedback` | conclusive tests in the final suite that the first round did not have |
| `memory_hit_rate`, `mean_memory_hits`, `mean_top_similarity` | retrieval use |
| `same_type_top_hit_rate` | the top memory hit has the query's change type |
| `mean_context_chars` | size of the added context (cost driver) |
| `verified_tests_stored` | knowledge added to memory by the run |

`comparison.md` also has paired exact McNemar tests against the baseline on two per-change outcomes: detection
correct (detected == seeded regression) and covered (≥ 1 conclusive test). With 23–26 units only large effects can
be significant; the per-change rows are kept for error analysis.

**Units.** Benchmark mode: one unit per benchmark change (ground truth `seeded_regression`). Handoff mode: one unit
per spec pair, because Workstream 1 may split or merge changes differently from the hand-written benchmark records;
a pair is a seeded regression when any of its benchmark changes is.

## Results so far

### Retrieval quality (free, deterministic; `results/agent/retrieval/`)

23 queries, leave-one-pair-out. "Answerable" = the pool has at least one relevant item (6 queries at type level,
19 at family level; the benchmark mostly has one change per type).

| Exclusion | k | Type P@k | Type hit@k | Type MRR | Random P (type) | Family P@k | Family hit@k | Family MRR | Random P (family) |
|---|---|---|---|---|---|---|---|---|---|
| pair | 1 | 0.000 | 0.000 | 0.000 | 0.046 | **0.895** | 0.895 | 0.895 | 0.168 |
| pair | 3 | 0.222 | 0.667 | 0.250 | 0.046 | **0.842** | 0.947 | 0.912 | 0.168 |
| pair | 5 | 0.200 | 1.000 | 0.333 | 0.046 | 0.579 | 0.947 | 0.912 | 0.168 |
| path | 1 | 0.333 | 0.333 | 0.333 | 0.049 | 0.895 | 0.895 | 0.895 | 0.150 |
| path | 3 | 0.278 | 0.833 | 0.556 | 0.049 | 0.772 | 0.947 | 0.912 | 0.150 |
| path | 5 | 0.200 | 1.000 | 0.597 | 0.049 | 0.516 | 0.947 | 0.912 | 0.150 |

- Family-level retrieval is 5× better than random at k = 1 and k = 3.
- **Failure case:** with pair exclusion the top-1 hit never has the exact same change type. Changes on the *same API*
  (e.g. three `users-*` pairs share the path `/users/{user_id}` and field names) outrank same-type changes on other
  APIs through the direction, method and lexical parts. Hiding same-path items (`exclusion: path`) raises type-level
  P@1 from 0.00 to 0.33. The weights were fixed before this evaluation and were **not** tuned on it; a weight search
  would need a separate development set (see limitations).

### LLM experiments

**Main run (free, local model).** `ollama_benchmark.yaml` ran all four conditions with Qwen2.5-14B (Ollama,
temperature 0). Results are in `results/agent/agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981/`, with the
generated report in its `report/results.md` and the recorded responses in
`results/agent/cassettes/ollama_qwen14b_benchmark.jsonl`.

| | baseline | feedback | memory | memory + feedback |
|---|---|---|---|---|
| Regressions detected (of 16) | 7 | 10 | 5 | 11 |
| Recall / precision / F1 | 0.438 / 1.000 / 0.609 | 0.625 / 0.909 / 0.741 | 0.312 / 0.833 / 0.455 | 0.688 / 0.917 / 0.786 |
| False alarms (of 7) | 0 | 1 | 1 | 1 |
| Coverage | 0.652 | 0.783 | 0.696 | 0.870 |
| Final-suite inconclusive rate | 0.350 | 0.189 | 0.368 | 0.164 |

None of the paired McNemar tests is significant at 0.05; the smallest p is 0.0625 (coverage, memory + feedback). The
analysis, including the failure analysis of memory alone and the false alarm, is in
[`README_WS3.md`](../README_WS3.md) §5.2 and §6. Replaying the cassette with `--set llm.replay_misses=error`
reproduces every metric.

**Not run.** `gpt41_benchmark.yaml`, `gpt41_end_to_end.yaml` and `gpt41_impact_memory.yaml` need a paid OpenAI key
and have not been run, so no claim is made for them. The offline fake-LLM run only proves the plumbing: its tests are
schema-valid noise and all INVALID.

## Step-by-step tutorial

**Prerequisites.** Python ≥ 3.11 (tested with 3.12 on Windows 11), ~200 MB disk for the virtual environment. No GPU.
An OpenAI key only for live runs.

```bash
python -m venv .venv
source .venv/bin/activate              # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                   # only for live runs: set OPENAI_API_KEY=... (never commit .env)
export PYTHONPATH=src                  # PowerShell: $env:PYTHONPATH = "src"
export PYTHONUTF8=1                    # Windows only: read files as UTF-8 (PowerShell: $env:PYTHONUTF8 = "1")
python -m pytest -q tests/test_agent   # Workstream 3 tests, offline, ~10 s
```

**Demo (offline, free).**

```bash
python demo/app.py --list                         # sample inputs (demo/sample_inputs.json) and all pairs
python demo/app.py users-email-removed            # replays the recorded gpt-4.1 run if present, else fake LLM
```

Expected output (fake LLM): the Workstream 1 changes and impact assessment, three memory hits from other APIs, a
first round and one feedback round, and the final verdict, then `report.md`, `trace.json`, `changes.jsonl` and
`memory.sqlite` under `results/_scratch/demo/<pair>-<UTC>/`. With the fake LLM every test is `INVALID_TEST`; that
is expected and shows the validator working.

**Demo (live, paid ≈ $0.01–0.05 per pair with gpt-4.1).**

```bash
python demo/app.py users-email-removed --provider openai
python demo/app.py users-email-removed --provider openai --no-memory --no-feedback   # Workstream 2 alone
python demo/app.py users-email-removed --provider openai --record results/agent/cassettes/demo.jsonl
```

Expected: a `compatibility` test asserting `/email` is a string on `GET /users/1` is `CONFIRMED_REGRESSION`
(it holds on V1, fails on V2), and a 404 test is `COMPATIBLE`. Verdict: BREAKING, confirmed by execution.

**Experiments.** See the table above. Every run writes `config.yaml`, `metadata.json` (git commit and dirty state,
package versions, benchmark hash, prompt hash, model, replay status), per-condition `changes.jsonl`,
`metrics.json`, `error_analysis.csv` and `memory.sqlite`, and `comparison.md` / `comparison.csv`.
Reproduce a recorded run for free:

```bash
python -m api_sentinel.agent run experiments/configs/agent/gpt41_benchmark.yaml \
    --set llm.record_cassette=null --set llm.replay_cassette=results/agent/cassettes/gpt41_benchmark.jsonl
python -m api_sentinel.agent show results/agent/<run>
```

**Persistent memory file** (for inspection, e.g. with `sqlite3`):

```bash
python -m api_sentinel.agent memory-build results/_scratch/memory.sqlite \
    --handoff-root results/final_annotation_free/annotation-free-eval-20261128T2000Z/runs/synthetic-e2e-analyze-v3-20261128T195708Z
python -m api_sentinel.agent memory-stats results/_scratch/memory.sqlite
```

**Cost estimate (gpt-4.1 list price at the time of writing, $2 / M input and $8 / M output tokens; check current pricing).** One generation call is about 3–5k input and
1–2k output tokens (≈ $0.02). The benchmark experiment makes roughly 23 changes × 4 conditions × 1–4 calls
≈ 150–300 calls ≈ $3–6; the end-to-end run ≈ $1–3; impact memory 2 × 23 calls ≈ $0.5.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `No OpenAI credentials found` | Create `.env` from `.env.example` and set `OPENAI_API_KEY`, or use `--provider fake` / a replay cassette. |
| A long run stopped (sleep, crash, Ctrl-C) | Run the same command again. Every LLM answer is written to the cassette (and fsync'ed) as it arrives, so the re-run answers all recorded calls from it and only pays for the missing ones; executing tests is milliseconds. A half-written last line from the crash is skipped and that one call is redone. Incomplete run folders can be deleted. |
| `Prompt ... is not in cassette` | Replay needs the exact recorded configuration. Undo the config change, or record again with a live model. |
| `UnicodeDecodeError: 'charmap' codec ...` (Windows) | Set `PYTHONUTF8=1`. |
| Two `tests/test_dataset_sampling.py` failures on Windows | Workstream 1's sampling writer emits CRLF on Windows; the committed files use LF. Unrelated to Workstream 3; passes on Linux/macOS. |
| Many byte-identity / fingerprint test failures right after cloning on Windows | Git converted line endings. Run `git config core.autocrlf false` in the repo, then `git rm --cached -r . && git reset --hard`. |
| `Benchmark specs do not match their apps` | A benchmark app changed; run `python -m api_sentinel.test_generation export-specs` (Workstream 2). |
| Every test `INVALID_TEST` | Expected with the fake LLM. With a real model, read `error_analysis.csv` (`first_errors`). |
| `memory schema memory-0.0, expected memory-0.1` | A memory file from another version: rebuild it with `memory-build`. |

## Limitations

- The benchmark has 23 pairs and mostly one change type each, so retrieval has few same-type neighbors and paired
  tests have low power. Results are evidence on a controlled benchmark, not on production APIs.
- The similarity weights were set by hand before evaluation. Tuning them would need a separate development split.
- Memory transfer is evaluated leave-one-pair-out; pairs on the same mock API (e.g. `users-*`) share paths, which
  makes `exclusion: pair` easier than a new API would be. `exclusion: path` is the stricter setting.
- Impact-memory labels are the benchmark's provisional labels, not reviewed gold (Workstream 1 skipped annotation).
- The agent policy is fixed. An LLM planner could choose tools adaptively, at the cost of reproducibility.
- One feedback round by default; each round costs at most `generation.max_attempts` extra calls.
