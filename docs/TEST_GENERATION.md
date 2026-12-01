# Workstream 2: LLM regression-test generation and test-quality evaluation

> Owner: Sriya. Code: `src/api_sentinel/test_generation/`. Tests: `tests/test_generation/` (offline).
> Benchmark: `benchmark/v0.1/` ([README](../benchmark/v0.1/README.md)).
> **Schema status: `0.1-draft`, for team review** (Akanksha: labels and inputs; Amitha: integration surface).

**Research question:** How effectively can LLMs generate valid regression tests that expose API compatibility issues,
and how do context and prompting affect test quality and coverage?

## Pipeline

```
ChangeRecord (Workstream 1)  ─┐
V1/V2 OpenAPI specs           ├─► generator.py   LLM (prompt test_generation/v2, strict JSON output schema)
impact assessment (optional) ─┘        │          → decode to TestCase (models.py)
                                       ▼
                                  validator.py    deterministic checks against the V1 spec and the change
                                       │          invalid → INVALID_TEST (+ one repair re-prompt with the errors)
                                       ▼
                                  executor.py     HTTPX → V1 app, then V2 app (in-process FastAPI or a base URL)
                                       │          closed set of assertions evaluated deterministically
                                       ▼
                                  comparator.py   verdict + V1-vs-V2 evidence
                                       ▼
                                  evaluation.py   validity, coverage, regression detection, false positives, cost
```

**No LLM-generated code is ever executed.** Tests are data. Requests are plain values, assertions come from a closed
set, and every check after generation is deterministic.

## What "confirmed regression" means

A test states what an **existing V1 client relies on**. It is not a prediction about V2.

| Step | Result | Outcome |
|---|---|---|
| Validation fails | never executed | `INVALID_TEST` |
| Transport or runner error on either version | | `EXECUTION_ERROR` |
| Any assertion fails on **V1** | the test is wrong, not the API | `INCONCLUSIVE` |
| A *contract* assertion holds on V1 and fails on V2 | behavioral evidence of a break | `CONFIRMED_REGRESSION` |
| Only *non-contract* assertions fail on V2 | behavior changed, clients unaffected | `BEHAVIOR_CHANGED` |
| Everything holds on V2 | | `COMPATIBLE` |

`predicted_v2` is the LLM's hypothesis. It is scored, and never decides the verdict. Raw response differences
(status, added/removed fields, type changes) are reported as evidence and never decide the outcome on their own.

An assertion is a **contract** assertion (`contract: true`, the default) when a base-conforming client depends on it
(same assumptions A1–A4 as `impact_reasoning/v2`). Rejecting an *invalid* request is not a contract (A1: clients
send only valid requests). The validator enforces this for negative tests.

## `TestCase` schema

| Field | Notes |
|---|---|
| `test_id` | Assigned by the pipeline: `<change_id>-a<attempt>-t<n>` |
| `change_id` | The change this test targets |
| `category` | `positive` \| `negative` \| `boundary` \| `edge_case` \| `compatibility` |
| `title`, `rationale` | |
| `request` | `method`, `path` (template), `path_params`, `query_params`, `headers`, `body` (JSON or null) |
| `assertions` | ≥1 from the closed set below; all must hold on V1 |
| `predicted_v2` | `outcome` (`pass`/`fail`), `failing_assertions` (indexes), `explanation` |

| Assertion `kind` | Parameters | Check |
|---|---|---|
| `status_equals` / `status_in` / `status_class` | `value` / `values` / `"4xx"` | status code |
| `field_present` / `field_absent` | `pointer` (RFC 6901, `/0/id` = first array item) | JSON body has / lacks it |
| `field_type` | `pointer`, `type` | JSON type (`integer` also satisfies `number`) |
| `field_equals` | `pointer`, `value` | exact value |
| `header_present` | `name` | case-insensitive |
| `matches_v1_response_schema` | — | body validates against V1's schema for the observed status |

Every assertion also has `contract` (default `true`). Unknown fields and assertion kinds are rejected.

**LLM wire format.** OpenAI strict structured output forbids free-form objects, so the LLM returns parameters as
`[{name, value_json}]` and the body as `body_json` (JSON text), plus one flat assertion object with nullable fields.
`generator.decode_test` converts these into `TestCase`. See `generator.OUTPUT_SCHEMA`.

## Validation rules (`validator.py`)

Errors make a test `INVALID_TEST`. Warnings are recorded only.

1. Structure: Pydantic decoding (types, enums, ranges, `predicted_v2` consistency).
2. The operation (method + path template) exists in the **V1** spec.
3. Relevance: same `change_id`, and the same operation as the change.
4. Request conformance to V1: every path parameter present (none extra), required query/header parameters,
   apiKey security headers, no undefined query parameters, values valid for their schemas (string values are
   coerced the way a server would), and a JSON body that is present when required, absent when undefined, and
   schema-valid.
   - `positive` / `boundary` / `edge_case` / `compatibility`: violations are errors.
   - `negative`: must assert a 4xx. When the request is V1-invalid, status assertions must be `contract: false`.
5. Assertion sanity: status assertions consistent with each other. When a single status is expected, every
   `field_present` / `field_type` / `field_equals` pointer must be able to exist in the V1 response schema
   (asserting fields V1 never had is an incorrect assumption).

When validation fails, the generator re-prompts once (`generation.max_attempts: 2`) with its previous answer and
the exact validator errors. Both raw first-attempt validity and validity after repair are reported.

## Context strategies (prompt `test_generation/v2`)

`v2` = `v1` plus one clarified rule: `path` must stay the template (e.g. `/users/{user_id}`) with values in
`path_params`. In the gpt-4.1 smoke run (development, before any experiment) every first-attempt test under `v1` wrote
the concrete path and was rejected. `v1` is kept unchanged (Workstream 3 experiments ran with it).

| Setting | Effect |
|---|---|
| `generation.include_spec` | Resolved V1 and V2 definitions of the affected operation (`$ref`s inlined) |
| `generation.include_impact` | Workstream 1's impact assessment for the change (`impact.source: file`). `impact.path` accepts `{change_id, impact}` JSONL (from `import-handoff` or `impacts`) or the impact reasoner's `predictions.jsonl`. The experiment uses Workstream 1's own `analyze` run (`impact_reasoning/v3`), imported with `import-handoff` |
| `generation.few_shot` | One worked example (`prompts/test_generation/examples/v1.json`) with an API and change type that are **not** in the benchmark |
| `generation.max_attempts` | 1 = no repair; 2 = one validation-feedback repair |

The change is shown through Workstream 1's allowlist (`PROMPT_FIELDS`). Gold labels, oasdiff severity and rule IDs
never reach the prompt (tested).

**Impact assessments for the benchmark** come from Workstream 1's own reasoner, unchanged.

## Interoperability with Workstream 1

`impact_adapter.py` turns each benchmark change into a Workstream 1 analysis record using Workstream 1's own code.
The change becomes a candidate plus one raw finding in oasdiff 1.39.0's message format,
`dataset.evidence.resolve_record` resolves the evidence, and `analysis.records.build_record` builds the record. The
same records feed the impact reasoner (`impacts` command) and are exported for Workstream 1
(`export-records` → `data/synthetic/v0.1/`, unlabeled, `split_role: synthetic`; see its README).

**Workstream 1 hand-offs** (`python -m api_sentinel.analysis analyze BASE REVISION`, output `handoff.json`,
`changes.jsonl`, `impacts.jsonl`) use hash-based change ids. `import-handoff` (`handoff.py`) matches each of their
ChangeRecords to a benchmark change of the same case by **rule id + operation**, re-keys the impact to the benchmark
id, and writes a report: matched with impact, missing impact (rejected by Workstream 1's validator, with its error),
unmatched benchmark changes, extra (incidental) findings, ambiguous matches and unknown pairs. On Workstream 1's run
over the 23 cases (2026-11-28): 21 with an impact, `cart-quantity-string` rejected, `inventory-description-changed`
unmatched (oasdiff reports nothing), 5 incidental findings.

Direction mapping (shared `ChangeRecord` → analysis record, matching oasdiff's checks catalog):
`request` → `request`, `parameter` → `request`, `response` → `response`, `security` / `global` → `null`.
**Proposed for `docs/SCHEMAS.md`**, since the shared schema allows `parameter` but analysis records do not.

Ground truth stays split. `gold_label` (contract-level compatibility) is owned and reviewed by Workstream 1; the
benchmark's values are provisional. `seeded_regression` (observed V2 behavior, verified by the reference tests) is
what Workstream 2's detection metrics use.

## Metrics (`evaluation.py`, per run)

| Group | Metric | Definition |
|---|---|---|
| Validity | `first_attempt_valid_rate` | valid / generated, first LLM answer only |
| | `valid_rate` | valid / generated, final answer (after repair) |
| | `inconclusive_rate` | INCONCLUSIVE / executed (wrong assumptions about V1) |
| | `conclusive_rate` | COMPATIBLE + BEHAVIOR_CHANGED + CONFIRMED_REGRESSION / generated |
| Coverage | `change_coverage` | changes with ≥1 conclusive test |
| | `compatibility_test_coverage` | changes with ≥1 conclusive `compatibility` test |
| | `mean_categories_per_change` | distinct categories among conclusive tests |
| Detection (change level) | `recall` | seeded regressions with ≥1 CONFIRMED_REGRESSION |
| | `precision`, `f1`, `false_positive_rate` | against `seeded_regression` |
| | `false_positive_tests` | CONFIRMED_REGRESSION tests on compatible changes |
| | `missed_regressions`, `false_alarms` | change IDs, for error analysis |
| Prediction | `v2_outcome_accuracy` | `predicted_v2.outcome` vs. actual, on conclusive tests |
| Cost | `llm_calls`, tokens, generation p50/p95 latency, execution time | |

`error_analysis.csv` has one line per change: outcomes, categories and first validation errors.

## Commands

```bash
pip install -r requirements.txt                       # includes fastapi, httpx, jsonschema
export PYTHONPATH=src
M="python -m api_sentinel.test_generation"

$M check-benchmark                                     # specs fresh + 31 reference tests give expected outcomes
$M run experiments/configs/test_generation/reference.yaml   # human baseline, free
$M run experiments/configs/test_generation/offline.yaml     # plumbing check with the fake LLM, free
$M demo users-email-removed --config experiments/configs/test_generation/gpt41.yaml   # one case, every step (paid)
bash scripts/experiments/run_test_generation.sh       # all conditions with gpt-4.1 (paid), then a comparison
$M show results/test_generation/<run_a> results/test_generation/<run_b>
$M suite                                               # reference tests as a pytest regression suite
$M suite --run results/test_generation/<run>           # a run's generated tests as a pytest suite
$M export-specs                                        # after editing a benchmark app
$M export-records                                      # after any benchmark change (data/synthetic/v0.1)
$M import-handoff <WS1 analyze run dir> --out <impacts.jsonl>   # Workstream 1 impacts -> benchmark change ids
```

Run directories: `config.yaml`, `metadata.json` (git commit and dirty state, package versions, prompt and example
hashes, benchmark hash, impacts hash), `changes.jsonl`, `metrics.json`, `error_analysis.csv`. Offline runs go to
`results/_scratch/` (git-ignored).

## Integration surface (Workstream 3)

Exported from `api_sentinel.test_generation`. These are plain functions with no orchestration state:

```python
gen = TestGenerator(client, GenerationConfig(include_impact=True), model_name)
result = gen.generate(change, v1_spec, v2_spec, impact)   # GenerationResult: every attempt, provenance, tokens
report = validate(test, v1_spec, change)                   # ValidationReport(errors, warnings, ...)
v1 = execute(test, app_or_base_url, "v1", v1_spec.operation(method, path))
verdict = judge(test, v1, v2)                              # TestVerdict(outcome, evidence, v1, v2)
verdict = verify_test(test, v1_spec, v1_factory, v2_factory, change)   # validate + run both + judge
```

For memory, a useful record per test is `TestVerdict` plus the `TestCase` (`pipeline.TestResult.to_dict()`), keyed by
`change_id` and `change_type`. A verified case is one whose outcome is conclusive.

## Answers to `docs/SCHEMAS.md` questions 6–8

**6. Are `operation` + `location` + `before`/`after` enough?** Not on their own. Generation also needs the
operation's resolved V1/V2 definitions, which Workstream 2 extracts from the spec files
(`spec_context.Spec.operation`), so `ChangeRecord` does not need to change. The most useful `Location` fields are
`parameter_in`/`parameter_name` and `status` + `json_pointer`.

**7. Which change types need real `before`/`after`?** None strictly, because the spec slice is provided. They
help most for type changes, enum changes, constraint changes (boundary values) and default-value changes.

**8. Impact-assessment shape.** `impact_reasoning/v2` is sufficient as is. Its `failing_behaviors` map naturally to
compatibility tests, so no `suggested_test_scenarios` field is needed and the frozen prompt stays unchanged.

## Limitations

- A test sends one request. Multi-step scenarios (create, then read) are out of scope for v1.
- Resource ids are unknown to the LLM. Data-dependent breaks are detected only when it varies its inputs (by design).
- `endpoint_added` changes cannot be tested under V1-client semantics.
- The `seeded_regression` labels are author-proposed and need review (see the benchmark README).
