# Retrieval Memory and Execution Feedback for LLM-Based API Regression Testing

<p align="center"><b>Workstream 3 of API Sentinel</b><br>
Amitha Raj · COMS E6998-007, LLM-based Generative AI · Fall 2026</p>

| | |
|---|---|
| **Research question** | Does retrieval memory and execution feedback improve LLM-based API compatibility analysis and regression-test generation? |
| **Code** | `src/api_sentinel/memory/`, `src/api_sentinel/agent/`, `demo/app.py` |
| **Experiments** | 2 × 2 ablation (memory × execution feedback) on 23 API changes, two models |
| **Companion documents** | [`docs/AGENT_MEMORY.md`](docs/AGENT_MEMORY.md) (design, tutorial, troubleshooting) · [`README.md`](README.md) (whole project) |

---

## Abstract

Regression tests written by a large language model (LLM) are useful only when they execute correctly against the
baseline service, and a model that writes each test from scratch repeats the same mistakes from change to change. This
work extends API Sentinel's test-generation pipeline with an agent that combines two mechanisms: a **retrieval memory**
that supplies execution-verified tests of similar past API changes, and an **execution-feedback loop** that returns the
observed behavior of the baseline (V1) service to the model in one bounded repair round, without revealing anything
about the new version (V2). The two mechanisms are evaluated in a 2 × 2 ablation on a benchmark of 23 API changes,
16 of which are seeded regressions, with two models. With an open-weight model (Qwen2.5-14B), memory combined with
feedback raised regression recall from 0.438 to 0.688 and F1 from 0.609 to 0.786, while memory alone lowered recall
to 0.312; failure analysis attributes this to a mismatch between the format of the retrieved examples and the format
the model must produce. With gpt-4.1, the team's reference model, the combination raised recall from 0.750 to 0.875
and F1 from 0.857 to 0.903, and memory alone no longer degraded generation. In both settings the gains came with one
false alarm, and with 23 paired cases no difference is statistically significant. In the full pipeline, where
Workstream 1's detected changes and impact assessments are handed to the generator, memory with feedback raised recall
from 0.750 to 0.875 and removed the baseline's only false alarm (F1 0.828 to 0.933); retrieved precedents did not
change the accuracy of Workstream 1's impact classification (0.696 in both conditions). The retriever itself reaches a
family-level precision@1 of 0.895, against 0.168 for random retrieval. Every model response is recorded, and every
experiment replays offline to identical metrics.

## Results at a glance

Detection of the 16 seeded regressions; 7 changes are compatible and serve as false-alarm traps.

| Model | Condition | Regressions found | Recall | Precision | F1 | False alarms |
|---|---|:---:|:---:|:---:|:---:|:---:|
| Qwen2.5-14B | Baseline (Workstream 2) | 7 / 16 | 0.438 | 1.000 | 0.609 | 0 / 7 |
| Qwen2.5-14B | Memory + feedback | **11 / 16** | **0.688** | 0.917 | **0.786** | 1 / 7 |
| gpt-4.1 | Baseline (Workstream 2) | 12 / 16 | 0.750 | 1.000 | 0.857 | 0 / 7 |
| gpt-4.1 | Memory + feedback | **14 / 16** | **0.875** | 0.933 | **0.903** | 1 / 7 |
| gpt-4.1, full pipeline | Baseline (Workstream 1 hand-off → Workstream 2) | 12 / 16 | 0.750 | 0.923 | 0.828 | 1 / 7 |
| gpt-4.1, full pipeline | Memory + feedback | **14 / 16** | **0.875** | **1.000** | **0.933** | **0 / 7** |

## Contents

1. [Introduction](#1-introduction)
2. [Related work](#2-related-work)
3. [Method](#3-method)
4. [Experimental setup](#4-experimental-setup)
5. [Results](#5-results)
6. [Discussion](#6-discussion)
7. [Threats to validity](#7-threats-to-validity)
8. [Reproducibility](#8-reproducibility)
9. [Conclusion](#9-conclusion)
10. [References](#references) · [Appendix A: Code map](#appendix-a-code-map) · [Appendix B: Artifacts](#appendix-b-artifacts)

---

## 1. Introduction

A web API is a contract. Clients written against version 1 of an OpenAPI specification depend on the endpoints,
parameters and response fields it describes, and when a provider releases version 2, some differences break those
clients while others do not. API Sentinel addresses this problem in three stages. Workstream 1 detects the differences
between two specifications and classifies their compatibility impact. Workstream 2 asks an LLM to write regression
tests for each change and executes them against the V1 and V2 services, so that a break is *confirmed by behavior*
rather than predicted.

Workstream 2 treats every change in isolation and discards any test the model gets wrong. Two limitations follow:

1. **No transfer.** The model is never shown how a similar change was tested successfully before, so it repeats the
   same structural mistakes, such as malformed path parameters or assertions on fields the API never had.
2. **No correction.** A test whose assertions fail on V1 is wrong about the baseline and is discarded, although the V1
   response that disproved it is precisely the information needed to write a correct test.

Workstream 3 addresses both limitations with an agent that adds a retrieval memory of verified cases and an
execution-feedback loop, and measures the contribution of each mechanism separately and in combination.

**Contributions.**

1. A SQLite **memory** of API changes, impact assessments and execution-verified tests with explicit label provenance,
   together with a deterministic and explainable **similarity retriever** with leave-one-pair-out exclusion (§3.2).
2. An **agent** that orchestrates the existing Workstream 1 and 2 components as tools under a fixed, auditable policy,
   and an **execution-feedback loop** that returns the observed V1 behavior, never V2, to the model (§3.3–3.4).
3. A **controlled 2 × 2 ablation** on the 23-change benchmark with two models and paired significance tests, together
   with a retrieval-quality evaluation (§4–5).
4. A **reproducibility layer** in which every LLM response is recorded, so that each experiment replays offline
   exactly and interrupted runs resume without repeating completed calls (§3.6).

The agent integrates with the other workstreams without modifying their code or their frozen prompts (§3.5).

## 2. Related work

**Retrieval-augmented generation.** Conditioning generation on retrieved documents (Lewis et al., 2020) is the basis of
the memory. Unlike open-domain retrieval augmentation, the memory stores *executed and verified* artifacts with their
provenance, and the retriever relies on structured features of the change rather than dense embeddings.

**Feedback and self-correction.** Self-Refine (Madaan et al., 2023) iterates on feedback generated by the model itself,
and Reflexion (Shinn et al., 2023) returns verbal feedback derived from task outcomes to an agent. The feedback used
here is instead *grounded in execution* against the baseline service and deliberately restricted so that it cannot
reveal the quantity under measurement, the behavior of V2.

**Tool-using agents.** ReAct (Yao et al., 2023) interleaves reasoning with tool calls selected by the model. The agent
described here follows a fixed tool policy, trading adaptivity for reproducibility, a bounded number of model calls and
the guarantee that verification steps are never skipped.

**LLM-based test generation.** Prior work combines LLMs with test execution; CodaMosa (Lemieux et al., 2023), for
example, uses an LLM to escape coverage plateaus in search-based unit-test generation. Workstream 2 applies LLMs to
black-box HTTP regression tests, and this work studies what memory and feedback add on top of it.

**Breaking-change detection.** Tools such as oasdiff compare OpenAPI specifications structurally. Workstream 1 builds on
oasdiff, and this workstream converts its output into behavioral evidence.

## 3. Method

### 3.1 Problem formulation

A **task** is one API change *c* between specifications *S₁* and *S₂*, with runnable services *A₁* and *A₂*. A test
*t* is a single HTTP request with a set of assertions, expressed as structured data rather than code. Executing *t* on
*A₁* and *A₂* yields one of the following verdicts, assigned by Workstream 2's judge:

| Verdict | Condition |
|---|---|
| `INVALID_TEST` | Rejected by the deterministic validator; not executable against *S₁* |
| `INCONCLUSIVE` | An assertion fails on *A₁*: the test is wrong about the baseline |
| `EXECUTION_ERROR` | Transport or runner failure |
| `COMPATIBLE` | All assertions hold on *A₁* and on *A₂* |
| `BEHAVIOR_CHANGED` | All assertions hold on *A₁*; only non-contract assertions fail on *A₂* |
| `CONFIRMED_REGRESSION` | A contract assertion holds on *A₁* and fails on *A₂* |

A change is **detected** when at least one of its tests is `CONFIRMED_REGRESSION`. Ground truth is the benchmark's
`seeded_regression` flag, which is defined by observed V2 behavior and checked by hand-written reference tests.

### 3.2 Retrieval memory

**Store.** The memory is a SQLite database (`memory/store.py`, schema `memory-0.1`) with two relations. The `changes`
relation holds the change record, its features, an optional label with a mandatory `label_source`
(`provisional_gold` or `human`) and an optional impact assessment. The `tests` relation holds each test with its
verdict, its evidence and a `verified` flag that is set only for conclusive verdicts. Predictions made by rules or by an
LLM are rejected as labels by construction.

**Seeding.** The memory is seeded with every benchmark change and its hand-written reference tests. Each reference test
is re-executed at seeding time and stored only if its actual verdict equals its expected verdict and is conclusive;
30 of the 31 reference tests qualify, and the excluded test deliberately asserts a wrong field to check the harness.

**Similarity.** For a query change *q* and a remembered change *m*, with features computed by `memory/features.py`:

$$\mathrm{sim}(q, m) = \frac{3T + D + 0.5L + 0.5P + 0.25M + 2\cos(q, m)}{7.25}$$

Here *T* equals 1 for the same change type and 0.5 for the same family (endpoint, parameter, property, enum,
constraint, response or security); *D*, *L*, *P* and *M* indicate an equal direction, location section, parameter
location and HTTP method; and cos is the TF-IDF cosine similarity over tokens of the change message, path, field names
and before and after values. The weights were fixed before any evaluation. Hits scoring below 0.35 are discarded, and
only changes with at least one verified test are returned, up to *k* = 3.

**Leakage control.** Retrieval never returns a change from the query's own specification pair (leave-one-pair-out). A
stricter mode additionally excludes changes on the same operation path.

### 3.3 Agent policy

For each task the agent executes a fixed sequence of tool calls and records a trace of every step.

```mermaid
flowchart LR
    R[Retrieve memory] --> G1[Generate tests]
    G1 --> E1[Execute on V1 and V2]
    E1 -->|all tests conclusive| S[Store verified tests]
    E1 -->|invalid or wrong about V1| F[Execution feedback<br/>V1 only]
    F --> G2[Regenerate tests]
    G2 --> E2[Execute on V1 and V2]
    E2 --> S
```

`Generate tests` is Workstream 2's generator, including its validator and one validator-driven repair, and `Execute`
is Workstream 2's `verify_test`. At most one feedback round is taken, so a task requires at most four LLM calls. The
final suite contains every conclusive test from all rounds, deduplicated by request and assertions, followed by the
non-conclusive tests of the last round that produced tests, capped at six tests as in Workstream 2. Verified tests are
written back to the memory and become retrievable by later tasks from *other* specification pairs.

A fixed policy was preferred to model-driven planning because it makes runs reproducible, bounds the number of model
calls and guarantees that validation and execution are never skipped. The model is used only where it adds value,
namely in writing tests.

### 3.4 Execution feedback

When a round contains a test that is invalid, wrong about V1 or failed to run on V1, the agent returns each such test
to the model together with its validator errors or the **observed V1 response** (status and body) and the failed
assertions, as well as the list of tests that worked. **No V2 information is ever included**: neither V2 responses nor
verdict labels are shown, and a test that failed only on V2 is neither fed back nor listed, because it may be the
regression itself. Feedback can therefore make tests correct about the baseline, but it cannot make them detect a
regression by revealing the answer. Unit tests enforce this property.

### 3.5 Integration without modifying other workstreams

Workstream 1's prompts are frozen and Workstream 2's code is maintained by its author. The agent therefore adds its
context by wrapping the LLM client (`ContextClient`), which appends the memory or feedback section to the user message
rendered by the other workstream. With both mechanisms disabled, the prompt is byte-identical to Workstream 2's, and a
`git diff` against both teammates' branches shows no change to their source files.

### 3.6 Reproducibility

`RecordingClient` appends every request and response to a JSONL cassette, keyed by a SHA-256 hash of the system prompt,
user prompt and output schema, and flushes it to disk before continuing. `ReplayClient` re-runs an experiment from the
cassette without a model and fails on any unrecorded prompt. Re-running an interrupted experiment answers every
recorded call from the cassette, so that only missing calls reach the model. Each run directory stores the resolved
configuration, the git commit and its dirty state, package versions, the benchmark and prompt hashes, the model name
and the replay status.

## 4. Experimental setup

**Benchmark.** Workstream 2's controlled benchmark `benchmark/v0.1` contains 23 specification pairs, each with V1 and
V2 FastAPI services and one seeded change. Sixteen changes are seeded regressions and seven are compatible. The changes
cover endpoint removal and parameter, property, enum, constraint, status-code and security changes.

**Conditions.** Four conditions share the same model, prompt and generation settings within each experiment; the
baseline is the reference for all paired tests.

| Condition | Retrieval memory | Execution feedback |
|---|:---:|:---:|
| `baseline` (Workstream 2's system, unchanged) | – | – |
| `feedback` | – | ✓ |
| `memory` | ✓ | – |
| `memory_feedback` | ✓ | ✓ |

**Models.** The ablation was run twice. The two runs differ in model, in prompt version and in benchmark revision, so
comparisons between them are descriptive.

| | Experiment A | Experiment B |
|---|---|---|
| Model | Qwen2.5-14B-Instruct, Q4_K_M, via Ollama 0.40.19 | `gpt-4.1-2025-04-14` via the OpenAI API |
| Model identifier | `qwen2.5-14b-16k` (Ollama ID `b1044ba61ad2`, from `qwen2.5:14b`, ID `7cdf5a0187d5`) | `gpt-4.1-2025-04-14` |
| Decoding | Temperature 0, context 16,384 tokens, `max_tokens` 4,096 | Temperature 0, `max_tokens` 8,192 |
| Test-generation prompt | `test_generation/v1` | `test_generation/v2` (path kept as a template, values in `path_params`) |
| Benchmark revision (hash) | `14cffa562c39` | `ab143d9ca27b` (aligned with a real oasdiff run) |
| Configuration | `experiments/configs/agent/ollama_benchmark.yaml` | `experiments/configs/agent/gpt41_benchmark.yaml` |
| Hardware | One NVIDIA RTX 5080 Laptop GPU (16 GB) | OpenAI API |

Experiment B uses exactly the settings of Workstream 2's gpt-4.1 "spec" condition, so that its baseline is directly
comparable with Workstream 2's own result.

**Integration experiments.** Two further gpt-4.1 experiments connect memory to Workstream 1. Both read Workstream 1's
committed outputs and run its and Workstream 2's code and prompts unchanged.

| | Experiment C: impact memory | Experiment D: full pipeline |
|---|---|---|
| Question | Do retrieved precedents improve Workstream 1's impact classification? | Do memory and feedback still help when generation starts from Workstream 1's real output? |
| Input | The 23 benchmark changes | Workstream 1's `analyze` hand-off (final annotation-free evaluation run): 27 detected changes on the 23 pairs, each with its gpt-4.1 `impact_reasoning/v3` assessment |
| Conditions | `impact_reasoning/v3` without and with k = 3 reviewed precedents (leave-one-pair-out) | `baseline` and `memory_feedback` |
| Prompt | `impact_reasoning/v3` | `test_generation/v2` with the impact assessment included |
| Labels | The benchmark's provisional impact labels | `seeded_regression`, evaluated per spec pair |
| Configuration | `experiments/configs/agent/gpt41_impact_memory.yaml` | `experiments/configs/agent/gpt41_end_to_end.yaml` |

**Metrics.** Workstream 2's definitions are computed by its own code: detection recall, precision, F1 and false-positive
rate against `seeded_regression`; first-answer validity, the share of valid tests in the model's first answer; and the
validity, inconclusive rate and coverage of the final suite. Because a feedback condition's final suite keeps
conclusive tests from both rounds, final-suite validity partly reflects selection, so raw per-round outcome counts are
reported separately. Workstream 3 adds the number of tests recovered by feedback, the memory hit rate and the mean top-1
similarity.

**Statistics.** Paired exact McNemar tests compare each condition with the baseline on two binary outcomes per change:
whether detection was correct, and whether the change was covered by at least one conclusive test. With 23 units only
large effects can reach significance, and non-significant differences are reported as such.

**Retrieval evaluation.** Retrieval is evaluated leave-one-pair-out over the 23 seeded changes. A retrieved change is
relevant if it has the same change type (strict) or the same family; precision@k, hit@k and mean reciprocal rank are
compared with the precision of a random retriever on the same candidate pool.

## 5. Results

### 5.1 Retrieval quality

Retrieval involves no LLM, and its results are deterministic (`results/agent/retrieval/`). Answerable queries are those
with at least one relevant candidate: 6 at type level and 19 at family level.

**Table 1.** Retrieval quality under leave-one-pair-out (`pair`) and same-path (`path`) exclusion.

| Exclusion | k | Type P@k | Type hit@k | Type MRR | Random (type) | Family P@k | Family hit@k | Family MRR | Random (family) |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| pair | 1 | 0.000 | 0.000 | 0.000 | 0.046 | **0.895** | 0.895 | 0.895 | 0.168 |
| pair | 3 | 0.222 | 0.667 | 0.250 | 0.046 | 0.842 | 0.947 | 0.912 | 0.168 |
| pair | 5 | 0.200 | 1.000 | 0.333 | 0.046 | 0.579 | 0.947 | 0.912 | 0.168 |
| path | 1 | 0.333 | 0.333 | 0.333 | 0.049 | 0.895 | 0.895 | 0.895 | 0.150 |
| path | 3 | 0.278 | 0.833 | 0.556 | 0.049 | 0.772 | 0.947 | 0.912 | 0.150 |
| path | 5 | 0.200 | 1.000 | 0.597 | 0.049 | 0.516 | 0.947 | 0.912 | 0.150 |

At family level, precision@1 is 0.895 against 0.168 for random retrieval. At type level, top-1 retrieval fails under
pair exclusion, because changes on the *same mock API*, which share paths and field names, outrank same-type changes on
other APIs through the direction, method and lexical terms. Excluding same-path items raises type-level precision@1 to
0.333. The weights were not tuned on this evaluation.

### 5.2 Memory × feedback ablation

**Table 2.** Final-suite metrics, Experiment A (Qwen2.5-14B, prompt v1).

| Metric | baseline | feedback | memory | memory + feedback |
|---|:---:|:---:|:---:|:---:|
| Seeded regressions detected (of 16) | 7 | 10 | 5 | **11** |
| Detection recall | 0.438 | 0.625 | 0.312 | **0.688** |
| Detection precision | **1.000** | 0.909 | 0.833 | 0.917 |
| Detection F1 | 0.609 | 0.741 | 0.455 | **0.786** |
| False-positive rate (of 7 compatible changes) | **0.000** | 0.143 | 0.143 | 0.143 |
| First-answer validity | **0.295** | **0.295** | 0.282 | 0.255 |
| Final-suite validity | 0.606 | 0.771 | 0.570 | **0.785** |
| Final-suite inconclusive rate | 0.350 | 0.189 | 0.368 | **0.164** |
| Coverage (changes with ≥ 1 conclusive test) | 0.652 | 0.783 | 0.696 | **0.870** |
| Compatibility-test coverage | 0.348 | 0.696 | 0.391 | **0.826** |
| Tests recovered by feedback | – | 21 | – | 27 |
| Memory hit rate | – | – | 0.739 | 0.739 |
| Mean top-1 similarity | – | – | 0.524 | 0.524 |

**Table 3.** Final-suite metrics, Experiment B (gpt-4.1, prompt v2).

| Metric | baseline | feedback | memory | memory + feedback |
|---|:---:|:---:|:---:|:---:|
| Seeded regressions detected (of 16) | 12 | 12 | 13 | **14** |
| Detection recall | 0.750 | 0.750 | 0.812 | **0.875** |
| Detection precision | **1.000** | **1.000** | 0.929 | 0.933 |
| Detection F1 | 0.857 | 0.857 | 0.867 | **0.903** |
| False-positive rate (of 7 compatible changes) | **0.000** | **0.000** | 0.143 | 0.143 |
| First-answer validity | 0.900 | 0.900 | 0.892 | **0.934** |
| Final-suite validity | 0.988 | 0.988 | **0.989** | 0.977 |
| Final-suite inconclusive rate | 0.118 | 0.036 | 0.102 | **0.012** |
| Coverage (changes with ≥ 1 conclusive test) | 1.000 | 1.000 | 1.000 | 1.000 |
| Compatibility-test coverage | 0.913 | 0.957 | 0.957 | **1.000** |
| Tests recovered by feedback | – | 6 | – | 5 |
| Memory hit rate | – | – | 0.739 | 0.739 |

The baseline of Experiment B reproduces Workstream 2's independent gpt-4.1 run (`testgen-gpt41-spec`) on detection
exactly: 12 of 16 regressions at a precision of 1.000.

<table>
<tr>
<td align="center"><img src="results/agent/agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981/report/figure.svg" width="100%"><br><b>Figure 1.</b> Main metrics per condition, Experiment A (Qwen2.5-14B).</td>
<td align="center"><img src="results/agent/agent-gpt41-benchmark-20261204T034905Z-5ae6f4a0/report/figure.svg" width="100%"><br><b>Figure 2.</b> Main metrics per condition, Experiment B (gpt-4.1).</td>
</tr>
</table>

### 5.3 Generation quality per round

To separate generation from selection, Table 4 counts every test the model produced in each round. The first round of
the `feedback` condition is identical to `baseline` (same prompt and answer) and is omitted.

**Table 4.** Outcomes of all generated tests, by round.

| Experiment | Condition | Round | Tests | Confirmed regression | Compatible | Behavior changed | Inconclusive | Invalid | Conclusive share |
|---|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| A | baseline | 1 | 103 | 12 | 28 | 3 | 21 | 39 | 0.417 |
| A | feedback | 2 | 89 | 23 | 22 | 2 | 15 | 27 | 0.528 |
| A | memory | 1 | 103 | 7 | 30 | 2 | 21 | 43 | 0.379 |
| A | memory + feedback | 1 | 101 | 8 | 29 | 2 | 21 | 41 | 0.386 |
| A | memory + feedback | 2 | 86 | 18 | 36 | 0 | 12 | 20 | **0.628** |
| B | baseline | 1 | 89 | 22 | 53 | 3 | 10 | 1 | 0.876 |
| B | feedback | 2 | 28 | 9 | 13 | 2 | 3 | 1 | 0.857 |
| B | memory | 1 | 91 | 29 | 51 | 1 | 9 | 1 | 0.890 |
| B | memory + feedback | 1 | 91 | 29 | 52 | 1 | 9 | 0 | **0.901** |
| B | memory + feedback | 2 | 25 | 9 | 12 | 1 | 1 | 2 | 0.880 |

In Experiment A the feedback round produces better tests than the first round (conclusive share 0.417 → 0.528 without
memory, 0.386 → 0.628 with memory), so the improvement is not merely the selection of the better of two attempts. In
Experiment B the first round is already almost entirely valid (88 of 89 baseline tests), and the feedback round
operates on the small remainder.

### 5.4 Statistical significance

**Table 5.** Paired exact McNemar tests against `baseline` (two-sided). *Better* and *worse* count changes.

| Experiment | Condition | Outcome | Better | Worse | p |
|---|---|---|:---:|:---:|:---:|
| A | feedback | Detection correct | 3 | 1 | 0.625 |
| A | feedback | Covered | 3 | 0 | 0.250 |
| A | memory | Detection correct | 2 | 5 | 0.453 |
| A | memory | Covered | 4 | 3 | 1.000 |
| A | memory + feedback | Detection correct | 5 | 2 | 0.453 |
| A | memory + feedback | Covered | 5 | 0 | 0.062 |
| B | feedback | Detection correct | 0 | 0 | 1.000 |
| B | memory | Detection correct | 1 | 1 | 1.000 |
| B | memory + feedback | Detection correct | 2 | 1 | 1.000 |

No difference reaches significance at α = 0.05. The strongest effect is the coverage gain of memory with feedback in
Experiment A, with five changes gained and none lost (p = 0.062). In Experiment B every change is covered in every
condition, so the coverage test is uninformative.

### 5.5 Per-change outcomes

**Experiment A.** Three seeded regressions were detected in every condition (`accounts-code-pattern-changed`,
`items-delete-removed`, `reports-api-key-required`) and four in none (`orders-id-uuid`,
`products-category-param-removed`, `tickets-status-enum-added`, `users-create-phone-required`). Relative to the
baseline, memory with feedback additionally detects `articles-page-size-default`, `products-price-string`,
`tickets-priority-enum-removed`, `users-email-removed` and `users-phone-nullable`, and loses `profiles-bio-maxlength`.

**Experiment B.** Two seeded regressions were detected in no condition (`products-category-param-removed`,
`tickets-status-enum-added`). Memory adds `articles-page-size-default`, and memory with feedback adds both
`articles-page-size-default` and `orders-id-uuid`. Both memory conditions report one false alarm, on
`search-limit-relaxed`.

### 5.6 Integration with Workstream 1

**Table 6.** Experiment C: Workstream 1's impact classification (`impact_reasoning/v3`, gpt-4.1) without and with
retrieved precedents, against the benchmark's provisional labels (23 changes).

| metric | no memory | memory |
|---|:---:|:---:|
| accuracy | 0.696 | 0.696 |
| macro-F1 | 0.729 | 0.741 |
| valid outputs | 23 / 23 | 22 / 23 |
| BREAKING predicted as POTENTIALLY_BREAKING | 6 | 5 |
| NON_BREAKING predicted as POTENTIALLY_BREAKING | 1 | 1 |

Precedents changed three predictions. `profiles-bio-maxlength` moved from POTENTIALLY_BREAKING to the correct
BREAKING, `cart-quantity-string` moved from the correct BREAKING to POTENTIALLY_BREAKING, and on
`accounts-code-pattern-changed` the answer labelled the change BREAKING without the failing behavior the prompt requires
for that label, so Workstream 1's validator rejected it. The paired exact McNemar test gives one change gained and one
lost (p = 1.0). Memory therefore does not improve impact classification; the dominant error in both conditions is the
cautious POTENTIALLY_BREAKING for a seeded regression, which precedents do not correct.

**Table 7.** Experiment D: the full pipeline (Workstream 1 hand-off → Workstream 2 generation with the impact
assessment → execution), gpt-4.1, prompt v2, evaluated per spec pair.

| metric | baseline | memory_feedback |
|---|:---:|:---:|
| regressions found | 12 / 16 | **14 / 16** |
| detection recall | 0.750 | **0.875** |
| detection precision | 0.923 | **1.000** |
| detection F1 | 0.828 | **0.933** |
| false alarms | 1 / 7 | **0 / 7** |
| first-answer validity | 0.880 | 0.895 |
| inconclusive (wrong about V1) | 0.125 | **0.000** |
| conclusive tests / generated | 0.851 | 0.969 |
| compatibility-test coverage | 0.870 | 0.957 |
| tests recovered by feedback | – | 3 |
| memory hit rate | – | 0.778 |
| LLM calls | 35 | 48 |

Memory with feedback recovered the same two regressions as in Experiment B, `articles-page-size-default` and
`orders-id-uuid`, and removed the baseline's false alarm on `users-nickname-added`. The two regressions missed in every
other experiment, `products-category-param-removed` and `tickets-status-enum-added`, were missed here as well. Every
test that remained was conclusive about V1. The McNemar test on detection gives three pairs gained and none lost
(p = 0.25).

The baseline of Experiment D is lower than Workstream 2's own gpt-4.1 `spec_impact` run on the benchmark changes
(14 / 16, no false alarm). The two runs differ in their input: Experiment D starts from the 27 changes Workstream 1
actually detected, not from the 23 seeded changes, and a single run at temperature 0 is not fully deterministic. The
comparison is therefore descriptive. Within Experiment D, memory with feedback matches the project's best
test-backed detection result (14 / 16, no false alarm, F1 0.933).

## 6. Discussion

### 6.1 Execution feedback

In Experiment A, feedback improved recall, coverage and the inconclusive rate both with and without memory, and it
accounts for most of the overall gain. The change `tickets-priority-enum-removed`, in which V2 drops the enum value
`medium`, illustrates the mechanism. In the first round the model wrote `GET /tickets?priority=medium` but supplied
the parameter as the bare text `medium` rather than the JSON string `"medium"`; the validator rejected the test, and
Workstream 2's single repair attempt did not fix it. The feedback round reported the validator error, the model
corrected the request, and the test then held on V1 and failed on V2 (`status 200 in V1, 422 in V2`). No condition
without feedback detected this regression.

In Experiment B the baseline already covers every change with a conclusive test, so feedback has little to repair.
It reduces the inconclusive rate from 0.118 to 0.036 but changes no detection outcome on its own.

### 6.2 Retrieval memory

In Experiment A, memory alone lowered recall from 0.438 to 0.312. Retrieval quality does not explain this result,
since family-level precision@1 is 0.895 and 17 of 23 changes received at least one hit. The cause lies in how the
retrieved examples were presented. Workstream 2's output schema expects parameter values as JSON text (`value_json`),
whereas the memory examples were rendered in the executed-test format, in which values are already decoded
(`"path_params": {"user_id": 1}`). The model imitated the examples and emitted unencoded or mixed values:
parameter-encoding errors in the first round rose from 33 in `baseline` to 62 in `memory`, and in 10 cases the value
contained the literal text `value_json: …`. Invalid tests rose from 39 to 43 and confirmed regressions fell from 12
to 7. Memory combined with feedback recovers because the feedback round reports exactly these validator errors, while
the examples still steer the model towards the appropriate kind of test; compatibility-test coverage reaches 0.826,
the highest of the four conditions.

In Experiment B memory no longer degrades generation. First-answer validity is essentially unchanged (0.892 against
0.900), recall rises from 0.750 to 0.812, and no parameter-encoding error occurs in either condition. The result is
consistent with the explanation above, although the experiment cannot separate the effect of the stronger model from
that of the revised prompt. For `articles-page-size-default`, memory retrieved `search-limit-relaxed`, another change
to a list endpoint's paging parameter. The model then requested `GET /articles` without parameters and asserted that a
twentieth item is present, which holds on V1 and fails on V2 (`/19 missing`); neither condition without memory found
this regression.

### 6.3 Interaction of the two mechanisms

The change `orders-id-uuid`, in which an integer path parameter becomes a UUID, shows the two mechanisms acting
together. In both experiments the first-round tests that passed validation requested order identifiers (for example
1, 2 or 0) that do not exist in the V1 service's data, so V1 answered with an undocumented 404 and the tests were
inconclusive. In Experiment A no condition recovered from this. In Experiment B, in the memory-and-feedback condition, the model used the reported 404 as the expected V1
behavior and asserted it; V2, which now validates the identifier as a UUID, answers 422 instead, and the test confirmed
the regression.

### 6.4 False alarms

Each condition other than the baseline reported one false alarm. In Experiment A it occurred on `users-nickname-added`,
where V2 adds an optional response field. The addition is compatible, but the test marks the absence of the field as a
contract assertion (`{"kind": "field_absent", "pointer": "/nickname", "contract": true}`), which holds on V1 and fails
on V2. In Experiment B it occurred, only with memory, on `search-limit-relaxed`: the test sends `limit=51`, which V1
rejects and V2 accepts, and asserts the V1 rejection as part of the contract. Both errors share a pattern: the test
treats behavior specific to V1 as part of the contract. Because such a test is correct about V1, feedback restricted
to V1 cannot detect it by design. A judge rule that prevents an added optional field or a relaxed constraint from
violating the contract would remove both false alarms. Supplying Workstream 1's impact assessment to the generator
(`generation.include_impact`) is not sufficient on its own: the baseline of Experiment D, which includes it, still
reported the `users-nickname-added` false alarm, whereas memory with feedback in the same setting reported none.

### 6.5 Remaining failures

Two seeded regressions were missed by every condition of both experiments. In `products-category-param-removed` the
category filter is silently ignored by V2, and detecting it requires a test on the content of the response rather than
its status or schema. In `tickets-status-enum-added` only ticket 3 becomes `archived` in V2, and the generated tests
requested only tickets 1 and 2. Both cases call for knowledge of the running service's data rather than additional context about
the change. In Experiment A, the baseline prompt for `products-category-param-removed` also caused the model to
generate until the 1,800-second timeout on both attempts, leaving `baseline` and `feedback` without tests for this
change.

### 6.6 Answer to the research question

Execution feedback improves LLM-based regression-test generation. With the weaker model it raises regression recall
and every coverage and validity measure of the final suite; with the stronger model, whose first answers are nearly
always valid, it mainly removes inconclusive tests. Retrieval memory helps when its examples match the format the
model must produce and is most effective in combination with feedback. Memory with feedback is the best configuration
in both experiments, raising F1 from 0.609 to 0.786 with Qwen2.5-14B and from 0.857 to 0.903 with gpt-4.1,
with one false alarm in each case. The gain carries over to the full pipeline, where generation starts from
Workstream 1's real output: memory with feedback raised F1 from 0.828 to 0.933 and removed the only false alarm. Memory
does not help the impact classification itself (Experiment C); its value lies in the tests. With 23 paired cases none
of these differences is statistically significant; the results indicate a consistent direction rather than establish
an effect.

## 7. Threats to validity

- **Scale.** Twenty-three pairs, most with a distinct change type, provide few same-type neighbors and limited
  statistical power.
- **Models and versions.** Each experiment was run once at temperature 0. The two experiments differ in model, prompt
  version and benchmark revision, so differences between them cannot be attributed to the model alone. OpenAI models
  are not fully deterministic at temperature 0; the recorded responses make each run exactly reproducible, but a fresh
  gpt-4.1 run may differ slightly.
- **Order dependence.** Online memory stores verified tests as the run proceeds, in benchmark order, so the memory
  conditions depend on case order. Setting `memory.online: false` removes this dependence.
- **Unrecorded failures.** Two calls in Experiment A timed out and are absent from the cassette; replay with
  `--set llm.replay_misses=error` reproduces them as failures.
- **Labels.** `seeded_regression` is defined by the benchmark author and verified by reference tests, and is not an
  independent human annotation. Experiment C is scored against the benchmark's provisional impact labels, which have
  not been reviewed.
- **Configuration change before the run.** The committed configuration of Experiment D specified prompt v1; it was set
  to v2 before the run so that its baseline matches Experiment B and Workstream 2's gpt-4.1 runs. No other setting was
  changed, and each integration experiment was run once.
- **Same-API neighbors.** Pairs that share a mock API make pair-level exclusion easier than an unseen API would;
  `exclusion: path` is the stricter setting.
- **Selection in the final suite.** Mitigated by reporting raw per-round counts and first-answer validity.
- **Hand-set weights.** The similarity weights were set a priori; tuning them would require a separate development
  split.

## 8. Reproducibility

**Environment and offline checks.**

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
export PYTHONPATH=src PYTHONUTF8=1                      # PowerShell: $env:PYTHONPATH="src"; $env:PYTHONUTF8="1"
python -m pytest -q tests/test_agent                    # Workstream 3 tests (offline)
python -m api_sentinel.agent retrieval-eval --k 3       # Table 1 (deterministic)
python demo/app.py users-email-removed                  # end-to-end demo
```

**Replaying the experiments.** Experiments B, C and D (gpt-4.1) replay from their recorded responses without any model
and reproduce every reported metric. Experiment A (Qwen2.5-14B) was recorded on an earlier development version
(commit `ab15689`), before later prompt changes, so on the current code some prompts no longer match its cassette and
the replay reports missing recorded answers. Its complete results, predictions and metadata are kept in
`results/agent/agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981/`, and a live run repeats the experiment
with the local model (see **Live runs** below).

```bash
# Experiment A (Qwen2.5-14B)
python -m api_sentinel.agent run experiments/configs/agent/ollama_benchmark.yaml \
    --set llm.record_cassette=null \
    --set llm.replay_cassette=results/agent/cassettes/ollama_qwen14b_benchmark.jsonl \
    --set llm.replay_misses=error --set output.results_dir=results/_scratch/agent/replay_a

# Experiment B (gpt-4.1)
python -m api_sentinel.agent run experiments/configs/agent/gpt41_benchmark.yaml \
    --set llm.record_cassette=null \
    --set llm.replay_cassette=results/agent/cassettes/gpt41_benchmark.jsonl \
    --set output.results_dir=results/_scratch/agent/replay_b

python -m api_sentinel.agent report results/_scratch/agent/replay_a/<run-id>

# Experiment C (impact memory)
python -m api_sentinel.agent impact-memory experiments/configs/agent/gpt41_impact_memory.yaml \
    --set llm.record_cassette=null \
    --set llm.replay_cassette=results/agent/cassettes/gpt41_impact_memory.jsonl \
    --set llm.replay_misses=error --set output.results_dir=results/_scratch/agent/replay_c

# Experiment D (full pipeline)
python -m api_sentinel.agent run experiments/configs/agent/gpt41_end_to_end.yaml \
    --set llm.record_cassette=null \
    --set llm.replay_cassette=results/agent/cassettes/gpt41_end_to_end.jsonl \
    --set llm.replay_misses=error --set output.results_dir=results/_scratch/agent/replay_d
```

**Live runs.** Experiment A runs locally with `ollama pull qwen2.5:14b` followed by
`bash scripts/experiments/run_agent_ollama.sh`; the run is resumable. Experiment B requires `OPENAI_API_KEY` in `.env`
and runs with `python -m api_sentinel.agent run experiments/configs/agent/gpt41_benchmark.yaml`. A key set in the
system environment takes precedence over `.env`.

## 9. Conclusion

This work added a retrieval memory and an execution-feedback loop to an LLM-based API regression-testing pipeline.
Both operate inside an agent that calls the existing validation and execution tools under a fixed policy, without
changes to the code or prompts of the other workstreams.

Returning only the observed behavior of the baseline service enabled the model to repair many of its own mistakes,
and memory combined with feedback was the strongest configuration with both models: recall rose from 0.438 to 0.688
with Qwen2.5-14B and from 0.750 to 0.875 with gpt-4.1. Memory alone hurt the weaker model because its examples were
shown in a different format from the one the model must produce, a concrete and inexpensive problem to correct. In
the full pipeline, starting from Workstream 1's detected changes and impact assessments, memory with feedback found 14
of 16 regressions with no false alarm, while retrieved precedents left Workstream 1's impact classification unchanged.
The effects are consistent in direction but not statistically significant on 23 cases.

Future work comprises memory examples rendered in the wire format, a larger benchmark with repeated runs, a judge rule
against contract assertions that encode behavior specific to V1, and test generation informed by the running service's
data. Every result reported here is backed by a run directory and a cassette that replays it exactly.

## References

1. Lemieux, C., Inala, J. P., Lahiri, S. K., & Sen, S. (2023). CodaMosa: Escaping coverage plateaus in test generation
   with pre-trained large language models. *Proceedings of ICSE 2023*.
2. Lewis, P., et al. (2020). Retrieval-augmented generation for knowledge-intensive NLP tasks. *Advances in NeurIPS 33*.
3. Madaan, A., et al. (2023). Self-Refine: Iterative refinement with self-feedback. *Advances in NeurIPS 36*.
4. Shinn, N., et al. (2023). Reflexion: Language agents with verbal reinforcement learning. *Advances in NeurIPS 36*.
5. Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., & Cao, Y. (2023). ReAct: Synergizing reasoning and
   acting in language models. *Proceedings of ICLR 2023*.
6. oasdiff: OpenAPI diff and breaking-change detection. https://github.com/oasdiff/oasdiff

## Appendix A: Code map

| Path | Content |
|---|---|
| `src/api_sentinel/memory/` | `store.py` (SQLite store), `features.py`, `retrieval.py`, `seed.py`, `evaluation.py` |
| `src/api_sentinel/agent/` | `workflow.py` (agent), `context.py` (memory and feedback sections), `clients.py` (context, record and replay clients), `tasks.py`, `experiment.py`, `impact_memory.py`, `report.py`, `cli.py` |
| `demo/` | `app.py` (end-to-end command-line demo), `sample_inputs.json` |
| `experiments/configs/agent/` | `offline.yaml`, `ollama_benchmark.yaml`, `gpt41_*.yaml`, `ollama/Modelfile` |
| `scripts/experiments/` | `run_agent.sh` (gpt-4.1), `run_agent_ollama.sh` (local model) |
| `tests/test_agent/` | Unit, integration, experiment, report and demo smoke tests (offline) |

## Appendix B: Artifacts

| Artifact | Location |
|---|---|
| Retrieval evaluation (Table 1) | `results/agent/retrieval/` |
| Experiment A run directory and report | [`results/agent/agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981/`](results/agent/agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981/report/results.md) |
| Experiment A recorded responses | `results/agent/cassettes/ollama_qwen14b_benchmark.jsonl` |
| Experiment B run directory and report | [`results/agent/agent-gpt41-benchmark-20261204T034905Z-5ae6f4a0/`](results/agent/agent-gpt41-benchmark-20261204T034905Z-5ae6f4a0/report/results.md) |
| Experiment B recorded responses | `results/agent/cassettes/gpt41_benchmark.jsonl` |
| Experiment C run directory | `results/agent/agent-gpt41-impact-memory-impact-20261207T002657Z-b4cc4c20/` |
| Experiment C recorded responses | `results/agent/cassettes/gpt41_impact_memory.jsonl` |
| Experiment D run directory | [`results/agent/agent-gpt41-end-to-end-20261207T002845Z-aecce67f/`](results/agent/agent-gpt41-end-to-end-20261207T002845Z-aecce67f/comparison.md) |
| Experiment D recorded responses | `results/agent/cassettes/gpt41_end_to_end.jsonl` |
| Demonstration recording (six sample pairs, gpt-4.1) | `results/agent/cassettes/demo.jsonl` |

Each run directory contains, per condition, `changes.jsonl`, `metrics.json` and `error_analysis.csv`, together with
`comparison.md`, `metadata.json`, `config.yaml` and a generated `report/` with `results.md`, `per_change.csv` and
`figure.svg`.
