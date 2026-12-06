# Retrieval Memory and Execution Feedback for LLM-Based API Regression Testing

**Technical report · API Sentinel, Workstream 3**

---

## Executive summary

LLM-generated regression tests can confirm an API breaking change only if they first run correctly against the
current service. API Sentinel's test generator (Workstream 2) writes every test from scratch and discards any test
that is wrong about the baseline. Workstream 3 adds two capabilities on top of it:

- **Retrieval memory.** Execution-verified tests from similar past API changes are supplied to the model as examples.
- **Execution feedback.** Tests that fail against the baseline (V1) service are returned to the model, with the
  observed V1 response, for one repair round. Nothing about the new version (V2) is revealed.

Both capabilities were evaluated in a 2 × 2 ablation on a benchmark of 23 API changes (16 seeded regressions and
7 compatible changes) with two models. The combination of memory and feedback delivered the best regression
detection with both models:

| Model | Configuration | Regressions found | Recall | Precision | F1 | False alarms |
|---|---|:---:|:---:|:---:|:---:|:---:|
| gpt-4.1 | Baseline (Workstream 2) | 12 / 16 | 0.750 | 1.000 | 0.857 | 0 / 7 |
| gpt-4.1 | Memory + feedback | **14 / 16** | **0.875** | 0.933 | **0.903** | 1 / 7 |
| Qwen2.5-14B | Baseline (Workstream 2) | 7 / 16 | 0.438 | 1.000 | 0.609 | 0 / 7 |
| Qwen2.5-14B | Memory + feedback | **11 / 16** | **0.688** | 0.917 | **0.786** | 1 / 7 |

## Key findings

1. **Memory and feedback together perform best with both models.** F1 rises from 0.857 to 0.903 with gpt-4.1 and
   from 0.609 to 0.786 with Qwen2.5-14B, at the cost of one false alarm.
2. **Feedback lets the model correct its own tests without seeing the answer.** With Qwen2.5-14B (memory + feedback),
   the share of conclusive tests rises from 0.386 in the first round to 0.628 in the feedback round.
3. **Examples must match the required output format.** With Qwen2.5-14B, memory alone lowered recall to 0.312
   because the examples used a different parameter encoding. With gpt-4.1 and the revised prompt, memory alone
   raised recall to 0.812.
4. **Retrieval is accurate and inexpensive.** Family-level precision@1 is 0.895, against 0.168 for random
   retrieval. The retriever is deterministic, explainable and requires no model calls.
5. **The evidence is directional.** On 23 paired cases, no difference is statistically significant at α = 0.05.

## Contents

1. [Problem](#1-problem)
2. [Approach](#2-approach)
3. [Evaluation](#3-evaluation)
4. [Analysis](#4-analysis)
5. [Related work](#5-related-work)
6. [Limitations](#6-limitations)
7. [Reproducing the results](#7-reproducing-the-results)
8. [Conclusion and future work](#8-conclusion-and-future-work)

[References](#references) · [Appendix A: Code map](#appendix-a-code-map) · [Appendix B: Artifacts](#appendix-b-artifacts)

---

## 1. Problem

A web API is a contract. When a provider releases version 2 of an OpenAPI specification, some differences break
existing clients and others do not. API Sentinel handles this in stages: Workstream 1 detects and classifies the
differences between two specifications, and Workstream 2 asks an LLM to write regression tests for each change and
runs them against the V1 and V2 services, so that a break is confirmed by observed behavior.

Workstream 2 has two structural limitations:

| Limitation | Consequence |
|---|---|
| **No transfer between changes** | The model never sees how a similar change was tested successfully, so it repeats the same mistakes, such as malformed path parameters or assertions on fields the API never had. |
| **No correction** | A test that fails on V1 is discarded, even though the V1 response that disproved it is exactly the information needed to fix it. |

Workstream 3 addresses the first limitation with retrieval memory and the second with execution feedback, and
measures each separately and in combination.

## 2. Approach

### 2.1 Architecture

For every API change, the agent runs a fixed sequence of tool calls and records a trace of each step.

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

*Generate tests* is Workstream 2's generator, including its validator and one validator-driven repair. *Execute* is
Workstream 2's `verify_test`. At most one feedback round is taken, so each change needs at most four LLM calls. The
final suite keeps every conclusive test from all rounds, deduplicated, up to Workstream 2's limit of six tests.
Verified tests are written back to memory and become available to later changes from other specification pairs.

A fixed policy was chosen over model-driven planning because it makes runs reproducible, bounds the number of model
calls and guarantees that validation and execution are never skipped. The model is used only to write tests;
deterministic tools establish what is true.

### 2.2 Test outcomes

A test is a single HTTP request with a set of assertions. Workstream 2's judge assigns each executed test one verdict:

| Verdict | Meaning |
|---|---|
| `CONFIRMED_REGRESSION` | A contract assertion holds on V1 and fails on V2 |
| `BEHAVIOR_CHANGED` | All assertions hold on V1; only non-contract assertions fail on V2 |
| `COMPATIBLE` | All assertions hold on V1 and on V2 |
| `INCONCLUSIVE` | An assertion fails on V1, so the test is wrong about the baseline |
| `INVALID_TEST` | Rejected by the validator before execution |
| `EXECUTION_ERROR` | Transport or runner failure |

A change counts as **detected** when at least one of its tests is `CONFIRMED_REGRESSION`. Ground truth is the
benchmark's `seeded_regression` flag, which is backed by hand-written reference tests.

### 2.3 Retrieval memory

- **Store.** A SQLite database (`memory/store.py`, schema `memory-0.1`) holds API changes, impact assessments and
  tests. Labels require a recorded source (`provisional_gold` or `human`); predictions are never stored as labels.
  A test is marked verified only if its outcome was conclusive.
- **Seeding.** The memory is seeded with every benchmark change and its reference tests. Each reference test is
  re-executed and kept only if it reproduces its expected conclusive verdict: 30 of 31 qualify. The excluded test
  deliberately asserts a wrong field to check the harness.
- **Similarity.** Structured features of the change are combined with lexical similarity. Weights were fixed before
  any evaluation:

  $$\mathrm{sim}(q, m) = \frac{3T + D + 0.5L + 0.5P + 0.25M + 2\cos(q, m)}{7.25}$$

  *T* is 1 for the same change type and 0.5 for the same family; *D*, *L*, *P* and *M* indicate a matching
  direction, location, parameter location and HTTP method; cos is the TF-IDF cosine similarity over the change
  message, path, field names and values. Hits below 0.35 are discarded, and up to three changes with verified tests
  are returned.
- **Leakage control.** Retrieval never returns a change from the query's own specification pair. A stricter mode
  also excludes changes on the same operation path.

### 2.4 Execution feedback

When a round produces a test that is invalid, wrong about V1 or failed to run on V1, the agent returns that test to
the model with its validator errors or the **observed V1 response** (status and body) and the failed assertions,
along with the tests that worked.

**No V2 information is ever included.** Neither V2 responses nor verdicts are shown, and a test that failed only on
V2 is neither returned nor listed, because it may be the regression itself. Feedback can make a test correct about
the baseline, but it cannot reveal the answer. Unit tests enforce this guarantee.

### 2.5 Integration and reproducibility

- **No changes to other workstreams.** Memory and feedback are added by wrapping the LLM client (`ContextClient`),
  which appends a section to the prompt the other workstream already rendered. With both capabilities disabled, the
  prompt is byte-identical to Workstream 2's.
- **Recorded responses.** `RecordingClient` writes every model response to a JSONL cassette as it arrives.
  `ReplayClient` re-runs an experiment from the cassette without any model, and interrupted runs resume without
  repeating completed calls.
- **Provenance.** Each run directory stores the resolved configuration, git commit, package versions, benchmark and
  prompt hashes, model name and replay status.
- **Team demo UI.** The shared demo UI (`demo_ui/`) plays back the gpt-4.1 run of Section 3.3 for all 23 pairs. Its
  Memory and Feedback toggles select the four conditions, and its Memory and Comparison pages show the retrieved
  changes, feedback rounds and the ablation table.

## 3. Evaluation

### 3.1 Setup

**Benchmark.** Workstream 2's benchmark `benchmark/v0.1`: 23 specification pairs, each with V1 and V2 FastAPI
services and one seeded change, covering endpoint removal and parameter, property, enum, constraint, status-code and
security changes. Sixteen changes are regressions and seven are compatible.

**Configurations.** All four configurations share the same model, prompt and settings within an experiment.

| Configuration | Retrieval memory | Execution feedback |
|---|:---:|:---:|
| Baseline (Workstream 2, unchanged) | – | – |
| Feedback | – | ✓ |
| Memory | ✓ | – |
| Memory + feedback | ✓ | ✓ |

**Models.** The two experiments differ in model, prompt version and benchmark revision, so comparisons between them
are descriptive.

| | Experiment A | Experiment B |
|---|---|---|
| Model | Qwen2.5-14B-Instruct (Q4_K_M), local via Ollama | `gpt-4.1-2025-04-14`, OpenAI API |
| Decoding | Temperature 0, 16,384-token context | Temperature 0 |
| Test-generation prompt | `test_generation/v1` | `test_generation/v2` |
| Benchmark revision | `14cffa562c39` | `ab143d9ca27b` |
| Configuration file | `experiments/configs/agent/ollama_benchmark.yaml` | `experiments/configs/agent/gpt41_benchmark.yaml` |

Experiment B uses exactly the settings of Workstream 2's gpt-4.1 run, so its baseline is directly comparable.

**Metrics.** Detection recall, precision, F1 and false-positive rate are computed by Workstream 2's own evaluation
code. Generation quality is measured by first-answer validity and by the validity, inconclusive rate and coverage of
the final suite. Workstream 3 adds tests recovered by feedback, memory hit rate and mean top-1 similarity.

**Statistics.** Paired exact McNemar tests compare each configuration with the baseline on two outcomes per change:
whether detection was correct, and whether the change was covered by at least one conclusive test.

### 3.2 Retrieval quality

Retrieval involves no LLM and is deterministic. Queries are evaluated leave-one-pair-out; a retrieved change is
relevant if it has the same change type (strict) or the same family.

**Table 1.** Retrieval quality under pair exclusion and the stricter path exclusion.

| Exclusion | k | Type P@k | Type hit@k | Type MRR | Random (type) | Family P@k | Family hit@k | Family MRR | Random (family) |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| pair | 1 | 0.000 | 0.000 | 0.000 | 0.046 | **0.895** | 0.895 | 0.895 | 0.168 |
| pair | 3 | 0.222 | 0.667 | 0.250 | 0.046 | 0.842 | 0.947 | 0.912 | 0.168 |
| pair | 5 | 0.200 | 1.000 | 0.333 | 0.046 | 0.579 | 0.947 | 0.912 | 0.168 |
| path | 1 | 0.333 | 0.333 | 0.333 | 0.049 | 0.895 | 0.895 | 0.895 | 0.150 |
| path | 3 | 0.278 | 0.833 | 0.556 | 0.049 | 0.772 | 0.947 | 0.912 | 0.150 |
| path | 5 | 0.200 | 1.000 | 0.597 | 0.049 | 0.516 | 0.947 | 0.912 | 0.150 |

Family-level retrieval is strong. Type-level top-1 retrieval fails under pair exclusion because changes on the same
mock API share paths and field names and therefore outrank same-type changes on other APIs; path exclusion raises
type-level precision@1 to 0.333. Only 6 queries have a same-type candidate, against 19 with a same-family candidate.

### 3.3 Ablation results

**Table 2.** Experiment A (Qwen2.5-14B).

| Metric | Baseline | Feedback | Memory | Memory + feedback |
|---|:---:|:---:|:---:|:---:|
| Regressions detected (of 16) | 7 | 10 | 5 | **11** |
| Recall | 0.438 | 0.625 | 0.312 | **0.688** |
| Precision | **1.000** | 0.909 | 0.833 | 0.917 |
| F1 | 0.609 | 0.741 | 0.455 | **0.786** |
| False-positive rate (of 7) | **0.000** | 0.143 | 0.143 | 0.143 |
| First-answer validity | **0.295** | **0.295** | 0.282 | 0.255 |
| Final-suite validity | 0.606 | 0.771 | 0.570 | **0.785** |
| Inconclusive rate | 0.350 | 0.189 | 0.368 | **0.164** |
| Coverage | 0.652 | 0.783 | 0.696 | **0.870** |
| Compatibility-test coverage | 0.348 | 0.696 | 0.391 | **0.826** |
| Tests recovered by feedback | – | 21 | – | 27 |
| Memory hit rate | – | – | 0.739 | 0.739 |
| Mean top-1 similarity | – | – | 0.524 | 0.524 |

**Table 3.** Experiment B (gpt-4.1).

| Metric | Baseline | Feedback | Memory | Memory + feedback |
|---|:---:|:---:|:---:|:---:|
| Regressions detected (of 16) | 12 | 12 | 13 | **14** |
| Recall | 0.750 | 0.750 | 0.812 | **0.875** |
| Precision | **1.000** | **1.000** | 0.929 | 0.933 |
| F1 | 0.857 | 0.857 | 0.867 | **0.903** |
| False-positive rate (of 7) | **0.000** | **0.000** | 0.143 | 0.143 |
| First-answer validity | 0.900 | 0.900 | 0.892 | **0.934** |
| Final-suite validity | 0.988 | 0.988 | **0.989** | 0.977 |
| Inconclusive rate | 0.118 | 0.036 | 0.102 | **0.012** |
| Coverage | 1.000 | 1.000 | 1.000 | 1.000 |
| Compatibility-test coverage | 0.913 | 0.957 | 0.957 | **1.000** |
| Tests recovered by feedback | – | 6 | – | 5 |
| Memory hit rate | – | – | 0.739 | 0.739 |
| Mean top-1 similarity | – | – | 0.524 | 0.524 |

The Experiment B baseline reproduces Workstream 2's independent gpt-4.1 result exactly: 12 of 16 regressions at a
precision of 1.000.

<table>
<tr>
<td align="center"><img src="results/agent/agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981/report/figure.svg" width="100%"><br><b>Figure 1.</b> Main metrics per configuration, Experiment A (Qwen2.5-14B).</td>
<td align="center"><img src="results/agent/agent-gpt41-benchmark-20261204T034905Z-5ae6f4a0/report/figure.svg" width="100%"><br><b>Figure 2.</b> Main metrics per configuration, Experiment B (gpt-4.1).</td>
</tr>
</table>

### 3.4 Generation quality by round

Because the final suite of a feedback configuration keeps conclusive tests from both rounds, Table 4 counts every
generated test per round to separate better generation from selection. The first round of the feedback configuration
is identical to the baseline and is omitted.

**Table 4.** Outcomes of all generated tests, by round.

| Experiment | Configuration | Round | Tests | Confirmed regression | Compatible | Behavior changed | Inconclusive | Invalid | Conclusive share |
|---|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| A | Baseline | 1 | 103 | 12 | 28 | 3 | 21 | 39 | 0.417 |
| A | Feedback | 2 | 89 | 23 | 22 | 2 | 15 | 27 | 0.528 |
| A | Memory | 1 | 103 | 7 | 30 | 2 | 21 | 43 | 0.379 |
| A | Memory + feedback | 1 | 101 | 8 | 29 | 2 | 21 | 41 | 0.386 |
| A | Memory + feedback | 2 | 86 | 18 | 36 | 0 | 12 | 20 | **0.628** |
| B | Baseline | 1 | 89 | 22 | 53 | 3 | 10 | 1 | 0.876 |
| B | Feedback | 2 | 28 | 9 | 13 | 2 | 3 | 1 | 0.857 |
| B | Memory | 1 | 91 | 29 | 51 | 1 | 9 | 1 | 0.890 |
| B | Memory + feedback | 1 | 91 | 29 | 52 | 1 | 9 | 0 | **0.901** |
| B | Memory + feedback | 2 | 25 | 9 | 12 | 1 | 1 | 2 | 0.880 |

In Experiment A, the feedback round produces better tests than the first round, so the gain is not merely selection
of the better of two attempts. In Experiment B, 88 of 89 baseline tests are already valid, and feedback works on the
small remainder.

### 3.5 Statistical significance

**Table 5.** Paired exact McNemar tests against the baseline (two-sided). *Better* and *worse* count changes.

| Experiment | Configuration | Outcome | Better | Worse | p |
|---|---|---|:---:|:---:|:---:|
| A | Feedback | Detection correct | 3 | 1 | 0.625 |
| A | Feedback | Covered | 3 | 0 | 0.250 |
| A | Memory | Detection correct | 2 | 5 | 0.453 |
| A | Memory | Covered | 4 | 3 | 1.000 |
| A | Memory + feedback | Detection correct | 5 | 2 | 0.453 |
| A | Memory + feedback | Covered | 5 | 0 | 0.062 |
| B | Feedback | Detection correct | 0 | 0 | 1.000 |
| B | Memory | Detection correct | 1 | 1 | 1.000 |
| B | Memory + feedback | Detection correct | 2 | 1 | 1.000 |

No difference reaches significance at α = 0.05. The strongest effect is the coverage gain of memory with feedback in
Experiment A: five changes gained, none lost (p = 0.062). In Experiment B every change is covered in every
configuration, so the coverage test is uninformative.

## 4. Analysis

### 4.1 Execution feedback

In Experiment A, feedback improved recall, coverage and the inconclusive rate with and without memory, and accounts
for most of the overall gain. In `tickets-priority-enum-removed`, where V2 drops the enum value `medium`, the model
first supplied the parameter as bare text rather than the JSON string `"medium"`. The validator rejected the test and
Workstream 2's single repair did not fix it. The feedback round reported the error, the model corrected the request,
and the test held on V1 and failed on V2 (`200` on V1, `422` on V2). No configuration without feedback detected this
regression.

In Experiment B the baseline already covers every change with a conclusive test. Feedback lowers the inconclusive
rate from 0.118 to 0.036 but changes no detection outcome on its own.

### 4.2 Retrieval memory

In Experiment A, memory alone lowered recall from 0.438 to 0.312. Retrieval quality is not the cause: 17 of 23
changes received at least one hit. The cause is presentation. Workstream 2's output schema expects parameter values
as JSON text, whereas the memory examples showed decoded values (`"path_params": {"user_id": 1}`). The model imitated
the examples: parameter-encoding errors rose from 33 to 62, invalid tests from 39 to 43, and confirmed regressions fell
from 12 to 7. Adding feedback recovers the loss, because the feedback round reports exactly these validator errors
while the examples still steer the model toward the right kind of test.

In Experiment B, memory no longer degrades generation: first-answer validity is unchanged (0.892 against 0.900),
recall rises from 0.750 to 0.812, and no encoding errors occur. The experiment cannot separate the effect of the
stronger model from that of the revised prompt. In `articles-page-size-default`, memory retrieved a similar paging
change from another API; the model then asserted that a twentieth item is present, which holds on V1 and fails on V2.
No configuration without memory found this regression.

### 4.3 Combined effect

In `orders-id-uuid`, an integer path parameter becomes a UUID. In both experiments the first-round tests requested
order identifiers that do not exist on V1, which returned an undocumented `404`, so the tests were inconclusive. In
Experiment B with memory and feedback, the model took the reported `404` as the expected V1 behavior and asserted
it. V2, which now validates the identifier as a UUID, returned `422`, and the test confirmed the regression.

### 4.4 False alarms

In Experiment A each configuration other than the baseline reported one false alarm; in Experiment B only the two
memory configurations did.

| Experiment | Change | Cause |
|---|---|---|
| A | `users-nickname-added` | The test treats the absence of a newly added optional field as part of the contract. |
| B | `search-limit-relaxed` | The test treats V1's rejection of `limit=51`, which V2 now accepts, as part of the contract. |

Both tests encode behavior specific to V1 as contract. Because such a test is correct about V1, V1-only feedback
cannot catch it by design. A judge rule that prevents an added optional field or a relaxed constraint from violating
the contract would remove both false alarms.

### 4.5 Remaining misses

Two regressions were missed by every configuration in both experiments. In `products-category-param-removed`, V2
silently ignores the category filter, which only a test on response content can detect. In
`tickets-status-enum-added`, only ticket 3 changes in V2, and the generated tests requested tickets 1 and 2. Both
require knowledge of the running service's data rather than more context about the change.

## 5. Related work

- **Retrieval-augmented generation** (Lewis et al., 2020) conditions generation on retrieved documents. Here, the
  memory stores executed and verified artifacts with provenance, retrieved by structured features rather than dense
  embeddings.
- **Self-correction.** Self-Refine (Madaan et al., 2023) uses model-generated feedback, and Reflexion (Shinn et al.,
  2023) uses verbal feedback from task outcomes. The feedback here is grounded in execution and restricted so that it
  cannot reveal the quantity being measured.
- **Tool-using agents.** ReAct (Yao et al., 2023) lets the model choose tools. This agent uses a fixed policy, trading
  adaptivity for reproducibility and bounded cost.
- **LLM-based test generation.** CodaMosa (Lemieux et al., 2023) combines LLMs with search-based unit-test
  generation. This work targets black-box HTTP regression tests.
- **Breaking-change detection.** oasdiff compares OpenAPI specifications structurally; Workstream 1 builds on it, and
  this workstream turns its output into behavioral evidence.

## 6. Limitations

- **Scale.** 23 pairs, mostly with distinct change types, give few same-type neighbors and limited statistical power.
- **Single runs.** Each experiment was run once at temperature 0. The two experiments differ in model, prompt and
  benchmark revision. Recorded responses make each run exactly reproducible, but a fresh gpt-4.1 run may differ
  slightly.
- **Order dependence.** Online memory adds verified tests during the run, so memory configurations depend on case
  order; `memory.online: false` removes this.
- **Unrecorded failures.** Two calls in Experiment A timed out and are absent from the cassette; replay with
  `llm.replay_misses=error` reproduces them as failures.
- **Labels.** `seeded_regression` is defined by the benchmark author and verified by reference tests, not by
  independent annotation.
- **Shared mock APIs.** Pairs on the same mock API make pair exclusion easier than an unseen API would be;
  `exclusion: path` is the stricter setting.
- **Hand-set weights.** Similarity weights were set in advance; tuning them would need a separate development split.

## 7. Reproducing the results

**Setup and offline checks.**

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
export PYTHONPATH=src PYTHONUTF8=1                      # PowerShell: $env:PYTHONPATH="src"; $env:PYTHONUTF8="1"
python -m pytest -q tests/test_agent                    # Workstream 3 tests (offline)
python -m api_sentinel.agent retrieval-eval --k 3       # Table 1
python demo_ui/server.py                                # team demo UI (all workstreams), http://127.0.0.1:8765
python demo/app.py users-email-removed                  # end-to-end demonstration
python demo/ws3_dashboard/server.py --open             # interactive dashboard
```

**Replaying both experiments** without any model, reproducing every reported metric:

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
```

**Live runs.** Experiment A runs locally after `ollama pull qwen2.5:14b` with
`bash scripts/experiments/run_agent_ollama.sh`. Experiment B requires `OPENAI_API_KEY` in `.env` and runs with
`python -m api_sentinel.agent run experiments/configs/agent/gpt41_benchmark.yaml`. Both are resumable.

## 8. Conclusion and future work

Workstream 3 added a retrieval memory and an execution-feedback loop to API Sentinel's regression-testing pipeline,
inside an agent that reuses the existing validation and execution tools and leaves the other workstreams' code and
prompts unchanged.

Returning only the baseline's observed behavior allowed the model to repair many of its own tests, and memory
combined with feedback was the strongest configuration with both models, raising recall from 0.438 to 0.688 with
Qwen2.5-14B and from 0.750 to 0.875 with gpt-4.1. Memory alone hurt the weaker model only because its examples used
a different format, a concrete and inexpensive problem to fix. The effects are consistent in direction but not
statistically significant on 23 cases.

Next steps:

- Render memory examples in the exact output format the model must produce.
- Evaluate on a larger benchmark with repeated runs.
- Add a judge rule against contract assertions that encode V1-specific behavior.
- Give test generation access to the running service's data.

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
| `demo/` | `app.py` (end-to-end command-line demonstration), `sample_inputs.json`, `ws3_dashboard/` (interactive dashboard with live agent runs) |
| `experiments/configs/agent/` | `offline.yaml`, `ollama_benchmark.yaml`, `gpt41_*.yaml`, `ollama/Modelfile` |
| `scripts/experiments/` | `run_agent.sh` (gpt-4.1), `run_agent_ollama.sh` (local model) |
| `tests/test_agent/` | Unit, integration, experiment, report and demonstration tests (offline) |

## Appendix B: Artifacts

| Artifact | Location |
|---|---|
| Retrieval evaluation (Table 1) | `results/agent/retrieval/` |
| Experiment A run and report | [`results/agent/agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981/`](results/agent/agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981/report/results.md) |
| Experiment A recorded responses | `results/agent/cassettes/ollama_qwen14b_benchmark.jsonl` |
| Experiment B run and report | [`results/agent/agent-gpt41-benchmark-20261204T034905Z-5ae6f4a0/`](results/agent/agent-gpt41-benchmark-20261204T034905Z-5ae6f4a0/report/results.md) |
| Experiment B recorded responses | `results/agent/cassettes/gpt41_benchmark.jsonl` |
| Demonstration recording (six sample pairs, gpt-4.1) | `results/agent/cassettes/demo.jsonl` |

Each run directory contains, per configuration, `changes.jsonl`, `metrics.json` and `error_analysis.csv`, together
with `comparison.md`, `metadata.json`, `config.yaml` and a generated `report/` with `results.md`, `per_change.csv`
and `figure.svg`.
