# Retrieval Memory and Execution Feedback for LLM-Based API Regression Testing

**Workstream 3 of API Sentinel** · Amitha · COMS E6998-007 (LLM-based Generative AI), Fall 2026
Branch `feature/agent-memory` · Code: `src/api_sentinel/agent/`, `src/api_sentinel/memory/` · Demo: `demo/app.py`

> This document covers only Workstream 3. The system it builds on (Workstream 1: change detection and impact
> reasoning; Workstream 2: regression-test generation and execution) is described in [`README.md`](README.md),
> [`docs/CHANGE_ANALYSIS.md`](docs/CHANGE_ANALYSIS.md) and [`docs/TEST_GENERATION.md`](docs/TEST_GENERATION.md).
> Engineering details, the tutorial and troubleshooting are in [`docs/AGENT_MEMORY.md`](docs/AGENT_MEMORY.md).

---

## Abstract

LLM-generated regression tests are useful only when they execute correctly against the baseline service, and a
model that writes each test from scratch repeats the same mistakes from change to change. This work extends API
Sentinel's test-generation pipeline with an agent that (i) retrieves execution-verified tests of similar past API changes from a
SQLite memory and (ii) returns the observed behavior of the *baseline* (V1) service to the model in one bounded
repair round, without revealing anything about V2. On the 23-pair benchmark with a local open-weight model
(Qwen2.5-14B, temperature 0), execution feedback raised seeded-regression recall from 0.438 to 0.625 and the share
of changes covered by at least one conclusive test from 0.652 to 0.783. Memory and feedback together reached recall
0.688 (F1 0.786 vs 0.609) and coverage 0.870, the best of the four conditions. Memory alone *lowered* recall to
0.312. Failure analysis traces this to a representation mismatch: retrieved examples show parameter values in decoded
form, the model copied that form, and parameter-encoding errors nearly doubled (33 → 62 in the first round). Every
non-baseline condition also produced one false alarm (false-positive rate 0 → 0.143). With 23 paired units no
difference is significant at α = 0.05 (smallest p = 0.0625: coverage, memory + feedback vs baseline). The retriever
itself is accurate at the change-family level (precision@1 0.895 vs 0.168 for random retrieval). All model responses
are recorded, and the full experiment replays offline to identical metrics.

---

## 1. Introduction

A web API is a contract: clients written against version 1 of an OpenAPI specification assume the endpoints,
parameters and response fields it describes. When a provider releases version 2, some differences break those
clients and some do not. API Sentinel addresses this in three stages. Workstream 1 detects the differences between two
specifications and classifies their compatibility impact; Workstream 2 asks a large language model (LLM) to write
regression tests for each change and executes them against the V1 and V2 services, so that a break is *confirmed by
behavior* rather than predicted.

Workstream 2 treats every change in isolation and discards any test the model gets wrong. Two failure modes follow:

1. **No transfer.** The model is never shown how a similar change was tested successfully before, so it repeats the
   same structural mistakes (malformed path parameters, assertions on fields the API never had) from change to change.
2. **No correction.** A test whose assertions fail on V1 is wrong about the baseline API and is discarded, even though
   the V1 response that disproved it is exactly the information needed to write a correct test.

This workstream adds an agent with two mechanisms, a **retrieval memory** of previously verified cases and an
**execution-feedback loop**, and measures their effect.

**Research question.** *Does retrieval memory and execution feedback improve LLM-based API compatibility analysis and
regression-test generation?*

**Contributions.**

1. A SQLite **memory** of API changes, impact assessments and execution-verified tests, with explicit label
   provenance, and a deterministic, explainable **similarity retriever** with leave-one-pair-out exclusion (§3.2).
2. An **agent** that orchestrates the existing Workstream 1 and 2 components as tools under a fixed, auditable policy,
   and an **execution-feedback loop** that returns the observed *V1* behavior, never V2, to the model (§3.3–3.4).
3. A **controlled 2×2 ablation** (memory × feedback) on the 23-pair benchmark with paired significance tests, a
   retrieval-quality evaluation, and an end-to-end configuration from Workstream 1's hand-off (§4–5).
4. A **reproducibility layer**: every LLM response is recorded to a cassette, so each experiment can be replayed
   offline exactly, and interrupted runs resume without repeating completed calls (§3.6).

All of this integrates with the other workstreams without modifying their code or their frozen prompts (§3.5).

## 2. Related work

- **Retrieval-augmented generation.** Conditioning generation on retrieved documents (Lewis et al., 2020) is the basis
  of the memory. Unlike open-domain RAG, the memory stores *executed and verified* artifacts with provenance, and the
  retriever uses structured features of the query rather than dense embeddings.
- **Feedback and self-correction.** Self-Refine (Madaan et al., 2023) iterates on model-generated feedback, and
  Reflexion (Shinn et al., 2023) feeds verbal feedback from task outcomes back to an agent. Here the feedback is
  *grounded in execution* against the baseline service and deliberately restricted so it cannot reveal the quantity
  being measured (the V2 behavior).
- **Tool-using agents.** ReAct (Yao et al., 2023) interleaves reasoning with tool calls chosen by the model. The agent
  here instead uses a fixed tool policy, trading adaptivity for reproducibility, bounded cost and the guarantee that
  verification steps cannot be skipped.
- **LLM-based test generation.** Prior work combines LLMs with test execution, e.g. CodaMosa (Lemieux et al., 2023)
  uses an LLM to escape coverage plateaus in search-based unit-test generation. Workstream 2 applies LLMs to black-box
  HTTP regression tests; this work studies what memory and feedback add on top of it.
- **Breaking-change detection.** Tools such as oasdiff compare OpenAPI specifications structurally. Workstream 1 builds
  on oasdiff; this workstream turns its output into behavioral evidence.

## 3. Method

### 3.1 Problem formulation

A **task** is one API change *c* between specifications *S₁* and *S₂*, with runnable services *A₁* and *A₂*. A test
*t* is a single HTTP request with a set of assertions (structured data, never code). Executing *t* on *A₁* and *A₂*
yields a verdict (Workstream 2's judge):

| Verdict | Condition |
|---|---|
| `INVALID_TEST` | rejected by the deterministic validator (not executable against *S₁*) |
| `INCONCLUSIVE` | some assertion fails on *A₁*: the test is wrong about the baseline |
| `EXECUTION_ERROR` | transport or runner failure |
| `COMPATIBLE` / `BEHAVIOR_CHANGED` | all assertions hold on *A₁*; none / only non-contract ones fail on *A₂* |
| `CONFIRMED_REGRESSION` | a contract assertion holds on *A₁* and fails on *A₂* |

A change is **detected** when at least one test is `CONFIRMED_REGRESSION`. Ground truth is the benchmark's
`seeded_regression` flag, which is defined by observed V2 behavior and checked by hand-written reference tests.

### 3.2 Retrieval memory

**Store.** A SQLite database (`memory/store.py`, schema `memory-0.1`) with two relations: `changes` (the change
record, its features, an optional label with mandatory `label_source` ∈ {`provisional_gold`, `human`}, and an optional
impact assessment) and `tests` (a test, its verdict, its evidence, and a `verified` flag set only for conclusive
verdicts). Predictions from rules or LLMs are rejected as labels by construction.

**Seeding.** The memory is seeded with every benchmark change and its hand-written reference tests. Each reference
test is **re-executed** at seeding time and stored only if its actual verdict equals its expected verdict and is
conclusive (30 of 31 qualify; the excluded test intentionally asserts a wrong field to check the harness).

**Similarity.** For a query *q* and a remembered change *m*, with features from `memory/features.py`:

  sim(q, m) = [ 3·T + 1·D + 0.5·L + 0.5·P + 0.25·M + 2·cos(q, m) ] / 7.25

where *T* = 1 for the same change type and 0.5 for the same family (endpoint, parameter, property, enum, constraint,
response, security), *D*, *L*, *P*, *M* indicate equal direction (after the shared parameter→request mapping),
location section, parameter location and HTTP method, and cos is the TF-IDF cosine over tokens of the message, path,
field names and before/after values. Weights were fixed before any evaluation. Hits below 0.35 are discarded, and
only changes with at least one verified test are returned (top *k* = 3).

**Leakage control.** Retrieval never returns a change from the query's own specification pair (leave-one-pair-out).
A stricter mode also excludes changes on the same operation path.

### 3.3 Agent policy

For each task the agent executes a fixed sequence of tool calls and records a trace:

```
retrieve_memory → generate_tests → execute_tests → [execution_feedback → generate_tests → execute_tests] → store_memory
```

`generate_tests` is Workstream 2's generator, including its validator and one validator-feedback repair;
`execute_tests` is Workstream 2's `verify_test`. At most one feedback round is taken (configurable), so a task costs at
most four LLM calls. The final suite contains every conclusive test from all rounds (deduplicated by request and
assertions) followed by the non-conclusive tests of the last round that produced tests, capped at six, the same cap
as Workstream 2. Verified tests are written back to memory (online memory) and become retrievable by later tasks of
*other* pairs.

A fixed policy was chosen over model-driven planning because it makes runs reproducible, bounds cost, and guarantees
that validation and execution are never skipped. The model is used only where it adds value: writing tests.

### 3.4 Execution feedback

When a round contains a test that is invalid, wrong about V1, or failed to run on V1, the agent returns to the model:
each such test, the validator errors or the **observed V1 response** (status and body) with the failed assertions,
and the list of tests that worked. **No V2 information is ever included**: neither V2 responses nor verdict labels,
and a test that failed only on V2 is neither fed back nor listed, because it may be the regression itself. Feedback
can therefore make tests *correct about the baseline*; it cannot make them detect a regression by revealing the answer.
This property is enforced by unit tests.

### 3.5 Integration without modifying other workstreams

Workstream 1's prompts are frozen and Workstream 2's code is owned by its author. The agent therefore adds its context
by wrapping the LLM client (`ContextClient`): the memory or feedback section is appended to the user message the other
workstream rendered. With both mechanisms off, the prompt is byte-identical to Workstream 2's. A `git diff` against
both teammates' branches shows no changes to their source files.

### 3.6 Reproducibility

`RecordingClient` appends every request/response pair to a JSONL cassette (keyed by a SHA-256 of system prompt, user
prompt and output schema) and syncs it to disk before continuing; `ReplayClient` re-runs an experiment from the
cassette with no model and fails loudly on any unrecorded prompt. A re-run of an interrupted experiment answers every
recorded call from the cassette, so only missing calls reach the model; a half-written line from a crash is skipped.
Each run directory stores the resolved configuration, git commit and dirty state, package versions, benchmark hash,
prompt hash, model name and replay status.

## 4. Experimental setup

**Benchmark.** Workstream 2's controlled benchmark `benchmark/v0.1`: 23 specification pairs, each with V1 and V2
FastAPI services and one seeded change; 16 changes are seeded regressions and 7 are not. Changes cover endpoint
removal, parameter, property, enum, constraint, status-code and security changes.

**Conditions** (2×2, same model, prompt and settings; the first is the baseline of all paired tests):

| Condition | Memory | Execution feedback |
|---|---|---|
| `baseline` | – | – |
| `feedback` | – | ✓ |
| `memory` | ✓ | – |
| `memory_feedback` | ✓ | ✓ |

`baseline` is Workstream 2's system unchanged: prompt `test_generation/v1`, change plus resolved V1/V2 operation
definitions, 3–6 tests, one validator repair.

**Model.** Qwen2.5-14B-Instruct (14.8 B parameters, Q4_K_M quantization), served locally by Ollama
0.40.19 through its OpenAI-compatible endpoint as `qwen2.5-14b-16k` (Ollama ID `b1044ba61ad2`). It is built from
`qwen2.5:14b` (ID `7cdf5a0187d5`) by `experiments/configs/agent/ollama/Modelfile`: context 16,384 tokens,
temperature 0. Requests use `max_tokens` 4096, a 1,800 s timeout and one retry. Hardware: one NVIDIA RTX 5080 Laptop
GPU (16 GB). A free local model was used because no paid API budget was available. Configurations for `gpt-4.1` are
included (`experiments/configs/agent/gpt41_*.yaml`) but were not run.

**Metrics.** Workstream 2's definitions, computed by its own code on rows in its format: detection recall, precision,
F1 and false-positive rate against `seeded_regression`; first-answer validity (valid tests in the model's first
answer); validity, inconclusive rate and coverage of the final suite; and cost. Because a feedback condition's final
suite keeps conclusive tests from both rounds, final-suite validity is partly selection; raw per-round outcome counts
are therefore reported separately (§5.2). Workstream 3 adds tests recovered by feedback, memory hit rate and mean
top-1 similarity.

**Statistics.** Paired exact McNemar tests on two per-change binary outcomes (detection correct; covered by at least
one conclusive test), each condition against `baseline`. With 23 units only large effects can reach significance;
non-significant differences are reported as such.

**Retrieval evaluation.** Leave-one-pair-out over the 23 seeded changes; a retrieved change is relevant if it has the
same change type (strict) or the same family; precision@k, hit@k and MRR are compared with the precision of a random
retriever on the same candidate pool.

## 5. Results

### 5.1 Retrieval quality

No LLM is involved; the numbers are deterministic (`results/agent/retrieval/`, produced by
`python -m api_sentinel.agent retrieval-eval`). "Answerable" queries have at least one relevant candidate (6 at type
level, 19 at family level).

| Exclusion | k | Type P@k | Type hit@k | Type MRR | Random P (type) | Family P@k | Family hit@k | Family MRR | Random P (family) |
|---|---|---|---|---|---|---|---|---|---|
| pair | 1 | 0.000 | 0.000 | 0.000 | 0.046 | 0.895 | 0.895 | 0.895 | 0.168 |
| pair | 3 | 0.222 | 0.667 | 0.250 | 0.046 | 0.842 | 0.947 | 0.912 | 0.168 |
| pair | 5 | 0.200 | 1.000 | 0.333 | 0.046 | 0.579 | 0.947 | 0.912 | 0.168 |
| path | 1 | 0.333 | 0.333 | 0.333 | 0.049 | 0.895 | 0.895 | 0.895 | 0.150 |
| path | 3 | 0.278 | 0.833 | 0.556 | 0.049 | 0.772 | 0.947 | 0.912 | 0.150 |
| path | 5 | 0.200 | 1.000 | 0.597 | 0.049 | 0.516 | 0.947 | 0.912 | 0.150 |

At family level, precision@1 is 0.895 against 0.168 for random retrieval. At type level, top-1 retrieval fails under
pair exclusion: changes on the *same mock API* (sharing paths and field names, e.g. three `users-*` pairs) outrank
same-type changes on other APIs through the direction, method and lexical terms. Excluding same-path items raises
type-level P@1 to 0.333. The weights were not tuned on this evaluation.

### 5.2 Memory × feedback ablation

Run `agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981` covers all four conditions with 23 changes each. The generated tables are in
[`results/agent/agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981/report/results.md`](results/agent/agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981/report/results.md), and per-change rows are in `report/per_change.csv`. Final-suite
metrics are computed by Workstream 2's `compute_metrics`:

| Metric | baseline | feedback | memory | memory + feedback |
|---|---|---|---|---|
| Seeded regressions detected (TP / 16) | 7 | 10 | 5 | **11** |
| Detection recall | 0.438 | 0.625 | 0.312 | **0.688** |
| Detection precision | **1.000** | 0.909 | 0.833 | 0.917 |
| Detection F1 | 0.609 | 0.741 | 0.455 | **0.786** |
| False-positive rate (7 non-regressions) | **0.000** | 0.143 | 0.143 | 0.143 |
| First-answer validity | **0.295** | **0.295** | 0.282 | 0.255 |
| Final-suite validity | 0.606 | 0.771 | 0.570 | **0.785** |
| Final-suite inconclusive rate | 0.350 | 0.189 | 0.368 | **0.164** |
| Coverage (changes with ≥ 1 conclusive test) | 0.652 | 0.783 | 0.696 | **0.870** |
| Compatibility-test coverage | 0.348 | 0.696 | 0.391 | **0.826** |
| Tests recovered by feedback | – | 21 | – | 27 |
| Memory hit rate (≥ 1 hit above 0.35) | – | – | 0.739 | 0.739 |
| Mean top-1 similarity | – | – | 0.524 | 0.524 |

**Raw generation quality per round.** To separate generation from selection, every test the model produced is
counted per round:

| Condition | Round | Tests | Confirmed regression | Compatible | Behavior changed | Inconclusive | Invalid | Conclusive |
|---|---|---|---|---|---|---|---|---|
| baseline | 1 | 103 | 12 | 28 | 3 | 21 | 39 | 43 (0.417) |
| feedback | 2 | 89 | 23 | 22 | 2 | 15 | 27 | 47 (0.528) |
| memory | 1 | 103 | 7 | 30 | 2 | 21 | 43 | 39 (0.379) |
| memory + feedback | 1 | 101 | 8 | 29 | 2 | 21 | 41 | 39 (0.386) |
| memory + feedback | 2 | 86 | 18 | 36 | 0 | 12 | 20 | 54 (0.628) |

`feedback` round 1 is identical to `baseline`: same prompt, same deterministic answer. The feedback round writes
better tests than the first round (conclusive 0.417 → 0.528 without memory, 0.386 → 0.628 with memory). The
improvement is therefore not only a matter of keeping the better of two attempts.

**Paired tests against `baseline`** (exact McNemar, two-sided). "Better" and "worse" count changes:

| Condition | Outcome | Better | Worse | p |
|---|---|---|---|---|
| feedback | detection correct | 3 | 1 | 0.625 |
| feedback | covered | 3 | 0 | 0.250 |
| memory | detection correct | 2 | 5 | 0.453 |
| memory | covered | 4 | 3 | 1.000 |
| memory + feedback | detection correct | 5 | 2 | 0.453 |
| memory + feedback | covered | 5 | 0 | 0.062 |

No difference reaches α = 0.05. The strongest effect is the coverage gain of memory + feedback: 5 changes gained,
none lost.

**Per-change detection.** Three seeded regressions were detected in every condition: `accounts-code-pattern-changed`,
`items-delete-removed` and `reports-api-key-required`. Four were detected in none: `orders-id-uuid`,
`products-category-param-removed`, `tickets-status-enum-added` and `users-create-phone-required`. Compared with
`baseline`, memory + feedback additionally detects five: `articles-page-size-default`, `products-price-string`,
`tickets-priority-enum-removed`, `users-email-removed` and `users-phone-nullable`. It loses
`profiles-bio-maxlength`.

**Cost.** All runs were free because the model ran locally. LLM calls, input tokens and output tokens per condition:

| Condition | LLM calls | Input tokens | Output tokens |
|---|---|---|---|
| baseline | 42 | 110,922 | 62,929 |
| feedback | 79 | 228,919 | 112,288 |
| memory | 44 | 135,117 | 58,090 |
| memory + feedback | 84 | 278,205 | 107,592 |

Feedback nearly doubles the calls: one extra generation, with its validator repair, for each change that needs it.
Memory adds 13–16 % input tokens per call. Median live generation latency was 62–71 s per call on the laptop GPU. The
report shows a latency of 0 for `baseline` and `feedback` because most of their calls were answered from the cassette
when the run was resumed. The final, resumed run took 2 h 57 min of wall-clock time for all four conditions.

## 6. Discussion

**Execution feedback.** Feedback improved recall, coverage and the inconclusive rate both with and without memory,
and most of the overall gain comes from it. The second-round tests are better than the first-round tests in their own
right: the conclusive share rose from 0.417 to 0.528, invalid tests fell from 39 to 27 and inconclusive tests from 21
to 15. The change `tickets-priority-enum-removed`, in which V2 drops the enum value `medium`, shows the mechanism. In
round 1 the model wrote `GET /tickets?priority=medium` but supplied the parameter as the bare text `medium` rather
than the JSON string `"medium"`. The validator rejected the test and Workstream 2's single repair attempt did not fix
it. The feedback round listed the validator error, the model corrected the request, and the test then held on V1 and
failed on V2 (`status 200 in V1, 422 in V2`). No condition without feedback detected this regression.

**Memory without feedback.** Memory alone lowered recall from 0.438 to 0.312. Retrieval quality does not explain
this: family-level precision@1 is 0.895 (§5.1) and 17 of 23 changes received at least one hit. The cause lies in how
the retrieved examples are presented. Workstream 2's output schema expects parameter values as JSON text
(`value_json`), whereas memory examples are rendered in the executed-test format, in which the values are already
decoded (`"path_params": {"user_id": 1}`). The model imitated the examples and emitted unencoded or mixed values.
Parameter-encoding errors in round 1, counted over both validator attempts, rose from 33 in `baseline` to 62 in
`memory`, and in 10 cases the value contained the literal text `value_json: …`. Invalid tests rose from 39 to 43 and
confirmed regressions fell from 12 to 7. The combination of memory and feedback recovers because the feedback round
reports exactly these validator errors, while the examples still steer the model towards the right kind of test:
compatibility-test coverage reaches 0.826, the highest of the four conditions. Rendering the retrieved examples in the
wire format that the model must produce is a one-function change in `agent/context.py`. The mismatch was found after
the run, and the fix is left as future work rather than tuned on the same 23 cases.

**False alarms.** Each non-baseline condition reports one false positive, on `users-nickname-added`, where V2 adds an
optional response field. Such an addition is compatible, but the offending test marks the absence of the field as a
contract assertion (`{"kind": "field_absent", "pointer": "/nickname", "contract": true}`). The assertion holds on V1
and fails on V2, so Workstream 2's judge reports `CONFIRMED_REGRESSION`. Because the test is correct about V1,
feedback restricted to V1 cannot catch it. A judge rule stating that an added optional field cannot violate the
contract would prevent it, as might passing Workstream 1's impact label to the generator (`generation.include_impact`,
enabled in the end-to-end configuration).

**Failures shared by all conditions.** For `orders-id-uuid` (an integer path parameter changed to a UUID), the
conditions without memory requested order ids (1, 2 and −1) that do not exist in the V1 service's data. They received
an undocumented 404, so every test was inconclusive, and seeing the 404 in the feedback round did not lead the model to
an existing id. With memory, every test for this change was invalid because of the encoding problem described above.
For `products-category-param-removed`, the baseline prompt caused the model to generate until the 1,800 s timeout on
both attempts, so `baseline` and `feedback` have no tests for it. The memory prompts were answered, but no test
confirmed the regression.

**Answer to the research question.** On this benchmark and model, execution feedback improves LLM-based test
generation on regression recall and on every coverage and validity measure of the final suite, at the cost of one
false alarm and roughly twice the number of LLM calls. Retrieval memory helps only in combination with feedback; on
its own it reduces recall because of the example-format mismatch. Memory with feedback is the best configuration
(F1 0.786 against 0.609, coverage 0.870 against 0.652). With 23 paired cases none of these differences is
statistically significant, so the results indicate a direction rather than establish one.

## 7. Threats to validity

- **Scale.** 23 pairs with mostly one change type each give few same-type neighbors and low statistical power.
- **Model.** One open-weight 14 B model at 4-bit quantization, run once at temperature 0. A stronger model (for
  example `gpt-4.1`, configured but not run) would likely make fewer format errors, which would reduce both the harm
  from memory and the room for feedback to help. Replaying the recorded run reproduces the same metrics in all four
  conditions.
- **Order dependence.** Online memory stores verified tests as the run proceeds, in benchmark order, so the memory
  conditions depend on case order. `memory.online: false` removes this.
- **Unrecorded failures.** Two calls timed out and produced no tests, both on `products-category-param-removed` (in
  `baseline` and `feedback`). Failed calls are not written to the cassette, and replay reproduces them as failures
  with `--set llm.replay_misses=error`.
- **Labels.** `seeded_regression` is defined by the benchmark author and verified by reference tests; it is not an
  independent human annotation. Workstream 1's compatibility labels on the benchmark are provisional.
- **Same-API neighbors.** Pairs that share a mock API make pair-level exclusion easier than a new API would be;
  `exclusion: path` is the stricter setting.
- **Selection in the final suite.** Mitigated by reporting raw per-round counts and first-answer validity.
- **Hand-set weights.** Similarity weights were set a priori; tuning them requires a separate development split.

## 8. Reproducing this work

```bash
python -m venv .venv && source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
export PYTHONPATH=src PYTHONUTF8=1                          # PowerShell: $env:PYTHONPATH="src"; $env:PYTHONUTF8="1"
python -m pytest -q tests/test_agent                        # Workstream 3 tests (offline)
python -m api_sentinel.agent retrieval-eval --k 3           # §5.1 (free, deterministic)
python demo/app.py users-email-removed                      # end-to-end demo
```

**Replay the main experiment offline.** No model is needed. This reproduces every metric of §5.2 from the recorded
responses in `results/agent/cassettes/ollama_qwen14b_benchmark.jsonl`:

```bash
python -m api_sentinel.agent run experiments/configs/agent/ollama_benchmark.yaml \
    --set llm.record_cassette=null \
    --set llm.replay_cassette=results/agent/cassettes/ollama_qwen14b_benchmark.jsonl \
    --set llm.replay_misses=error --set output.results_dir=results/_scratch/agent/replay
python -m api_sentinel.agent report results/_scratch/agent/replay/<run-id>
```

**Re-run live with the same free model.** This takes about 3–4 h on a 16 GB laptop GPU. The run is resumable:
running the same command again continues from the cassette.

```bash
ollama pull qwen2.5:14b
bash scripts/experiments/run_agent_ollama.sh      # creates qwen2.5-14b-16k, runs all four conditions
python -m api_sentinel.agent report results/agent/agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981
```

## 9. Conclusion

This work added a retrieval memory and an execution-feedback loop to an LLM-based API regression-testing pipeline.
Both run inside an agent that calls the existing validation and execution tools under a fixed policy, without changes
to the code or prompts of the other workstreams.

Returning only the observed behavior of the baseline service was enough for the model to repair many of its own
mistakes. Recall rose from 0.438 to 0.625 with feedback and to 0.688 with feedback and memory together, and coverage
rose from 0.652 to 0.870. Memory on its own did not help, because the examples were shown in a different format from
the one the model has to write, a problem that is concrete and cheap to fix. The effects are consistent in direction
but not statistically significant on 23 cases.

Natural next steps are memory examples in the wire format, a larger benchmark, a stronger model, and a judge rule
against contract assertions that require a field to be absent. Every result reported here is backed by a run
directory and a cassette that replays it exactly.

## References

- Lemieux, C., Inala, J. P., Lahiri, S. K., & Sen, S. (2023). CodaMosa: Escaping coverage plateaus in test generation
  with pre-trained large language models. *ICSE 2023*.
- Lewis, P., et al. (2020). Retrieval-augmented generation for knowledge-intensive NLP tasks. *NeurIPS 2020*.
- Madaan, A., et al. (2023). Self-Refine: Iterative refinement with self-feedback. *NeurIPS 2023*.
- Shinn, N., et al. (2023). Reflexion: Language agents with verbal reinforcement learning. *NeurIPS 2023*.
- Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2023). ReAct: Synergizing reasoning and
  acting in language models. *ICLR 2023*.
- oasdiff: OpenAPI diff and breaking-change detection. https://github.com/oasdiff/oasdiff

## Appendix A. Code map

| Path | Content |
|---|---|
| `src/api_sentinel/memory/` | `store.py` (SQLite), `features.py`, `retrieval.py`, `seed.py`, `evaluation.py` |
| `src/api_sentinel/agent/` | `workflow.py` (agent), `context.py` (memory / feedback sections), `clients.py` (context, record, replay), `tasks.py`, `experiment.py`, `impact_memory.py`, `report.py`, `cli.py` |
| `demo/` | `app.py` (end-to-end CLI demo), `sample_inputs.json` |
| `experiments/configs/agent/` | `offline.yaml`, `ollama_benchmark.yaml`, `gpt41_*.yaml`, `ollama/Modelfile` |
| `scripts/experiments/` | `run_agent.sh` (gpt-4.1), `run_agent_ollama.sh` (local, free) |
| `tests/test_agent/` | unit, integration, experiment, report and demo smoke tests (offline) |
| `results/agent/` | retrieval evaluation, experiment runs, cassettes |
