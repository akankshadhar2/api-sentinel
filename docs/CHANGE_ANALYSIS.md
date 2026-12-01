# API change analysis

> Methodology (research questions, metrics, weighting, leakage controls): `docs/EXPERIMENT_METHODOLOGY.md`.
> **Owner:** Akanksha. **Status:** implemented and tested; **no evaluation results exist.** Human gold labels are not
> available yet, so no accuracy, precision, recall or F1 has been computed, and none may be reported from these runs.
> oasdiff severity is never treated as a label.

## Architecture

```
data/real/pilot/v0.1/candidate_changes  ─┐   (2,318 contract-scope semantic changes; 246 metadata-only excluded)
annotations/pilot_v0.1/resolved_evidence ├─► analysis/inputs.py ─► data/analysis/pilot_v0.1/
data/real/pilot/v0.1/provenance         ─┘    (analysis/records.py)     dev.jsonl            30  development
                                                                        eval_unlabeled.jsonl 180 HELD OUT
                                                                        manifest.json
                     experiments runner (existing) ── method.type ──┬─ structured_rules  (analysis/rules.py)
                     python -m api_sentinel.experiments run CFG     ├─ llm_compatibility (prompt compatibility_classification/v1)
                                                                    └─ llm_impact        (prompt impact_reasoning/v3; v1 = original, v2 = superseded)
                     results/<run>/ config.yaml, metadata.json, predictions.jsonl, metrics.json, error_analysis.csv

annotations (after human annotation) ─► analysis/evaluation.py build-gold ─► gold/eval_{representative,targeted}.jsonl
```

| File | Role |
|---|---|
| `src/api_sentinel/analysis/records.py` | Analysis record: change type, direction, affected operations, raw-finding IDs, resolved evidence, **citable evidence items**, explicit `missing` list, and the LLM allowlist view |
| `src/api_sentinel/analysis/rules.py` | Approach A: 55 documented rules (`rules-v1`), generated table in `docs/CHANGE_ANALYSIS_RULES.md` |
| `src/api_sentinel/analysis/llm_outputs.py` | Strict per-record JSON schemas and validators (structure, grounding, consistency) |
| `src/api_sentinel/analysis/predictors.py` | Approaches A, B, C as runner predictors |
| `src/api_sentinel/analysis/inputs.py` | Builds the dev and held-out input splits |
| `src/api_sentinel/analysis/evaluation.py` | Gold pipeline: final decisions from annotator and adjudication files, completeness gate, weight verification against the sampling frame, agreement (κ) per sample set |
| `src/api_sentinel/analysis/baselines.py` | oasdiff severity baseline at the semantic-change level (max-level aggregation; explicit abstentions) |
| `src/api_sentinel/experiments/compare.py` | Compares runs on identical records: provenance, agreement, McNemar |
| `scripts/experiments/run_offline_dev.sh`, `run_final_eval.sh` | The offline dev suite and the final held-out evaluation suite |
| `src/api_sentinel/prompts/{compatibility_classification,impact_reasoning}/v1.yaml`, `impact_reasoning/v2.yaml`, `impact_reasoning/v3.yaml` | Versioned prompts (SHA-256 recorded per run). **Frozen for final evaluation:** `compatibility_classification/v1` and `impact_reasoning/v3`. v2 was adopted by amendment A1 after a dev-only OpenAI check; v3 superseded it by amendment A2 (it defines `evidence_basis` for failing behaviors and forbids unsupported runtime claims). v1 and v2 are kept unchanged (`docs/METHODOLOGY_FREEZE.md` §12). |
| `experiments/configs/change_analysis_*.yaml` | Dev, offline (fake provider) and final-evaluation configs for all six approaches |

### Changes to the shared experiment infrastructure (backward compatible)

Needed because the runner previously required a gold label on every record:

| Change | Why | Effect on existing baselines |
|---|---|---|
| `dataset.labeled` (default `true`) | Inference-only runs on the unlabeled dev subset | None: default unchanged. An unlabeled split **refuses** records that carry a `gold_label`. |
| Unlabeled runs: `gold_label`/`correct` = null; `metrics.json` = `{"evaluated": false, …}` with prediction counts only; empty `error_analysis.csv` | Must not compute accuracy/F1 without gold | None |
| Prediction rows gain `details` (method output: rule fired, evidence references, validation errors, prompt fingerprints) and `api_identity` when present | Record evidence references and invalid outputs | `details` is null for the old baselines |
| `predictors.LAZY_REGISTRY` with `structured_rules`, `llm_compatibility`, `llm_impact` | Registration without a circular import | None |
| `FakeClient` returns a deterministic schema-conforming object for non-label schemas | Offline tests of the new components | Byte-identical output for the original label schema |
| `prompts.render_variables` | Render from an explicit, allowlisted variable set | None |
| `experiment.stage` (`development` default \| `final_evaluation`) and `check_stage` | Keep dev runs off held-out records; final runs need labeled data and a clean git tree | None: existing records have no `split_role` |
| `evaluation.weights` (default null): design-weighted metrics (linearized variance with FPC, Rao–Wu bootstrap; `experiments/survey.py`), weight and design validation before predicting; rows keep `sampling` for rescoring | Weighted pool estimates for the API-balanced sample | None unless enabled |
| `compare` CLI command | Approach comparison | None |
| Registry entries `hybrid_rules_llm`, `oasdiff_severity_semantic`; `method.evidence_mode` (default `full`) on the LLM components | Optional approaches 5 and 6 | Default rendering is byte-identical (tested) |
| `provenance.git_info`: do not strip the first status column | Bug fix: the first dirty file name lost its first characters | Recorded `dirty_files` are now correct |

**No shared schema (`src/api_sentinel/schemas/`) was changed.** Analysis records are dataset-specific and carry
`direction: null` and `change_type: null` where the shared enums would force a value. Proposal for review: allow
nullable direction/change type in the shared `ChangeRecord` (see `docs/PILOT_REPORT.md` §10).

## The approaches

Approaches A–C are below. The oasdiff severity baseline, the hybrid method and the no-evidence ablation are specified in
`docs/EXPERIMENT_METHODOLOGY.md` §3.

### A. Structured rule baseline (`structured_rules`)

- **Ordered rules, first match wins.** 55 rules, each with conditions, prediction, rationale, evidence used, known limitations and
  confidence (`docs/CHANGE_ANALYSIS_RULES.md`).
- **Inputs:**
  - the taxonomy change type;
  - direction;
  - rule-ID *facets* that say *what* changed (e.g. success vs non-success status, `any-of-removed`);
  - resolved evidence: the parent `required` list for removed response properties, and type sets plus `format` for type changes.
- **No oasdiff severity, ever** (tested).
- **No match means abstain** (`rule_abstained`, not counted as a runner error), with reason `direction_unknown` or
  `no_rule_matched`. Direction is never guessed.
- **Every prediction cites the evidence items it used.**

### B. LLM-only compatibility classifier (`llm_compatibility`)

- **Input:** `llm_view(record)` only: API identity, change type, direction, tool description, affected operations,
  evidence items, missing info. **No** gold label, disposition, annotator field, oasdiff severity or rule ID; `llm_view`
  raises if any forbidden key appears.
- **Output** (`compatibility-output-1`):
  - `prediction`
  - `rationale`
  - `evidence_references`
  - `affected_client_behavior`
  - `potential_failure_mode`
  - `assumptions`
  - `uncertainty`
  - `confidence` (low/medium/high)

### C. LLM impact reasoner (`llm_impact`)

- **Output** (`impact-output-1`):
  - `what_changed`, with evidence references;
  - `affected_clients`, each marked direct or inferred;
  - `failing_behaviors` (previously valid behavior, failure mode, why, evidence basis, likelihood, references);
  - `direct_evidence`;
  - `inferred_impact`, each with its assumptions;
  - `assumptions` and `missing_context`;
  - `compatibility_assessment` (used as the predicted label) and `confidence`.
- **Consistency is enforced:**
  - `POTENTIALLY_BREAKING` may not claim a failure for all clients;
  - `BREAKING` needs one, and that one must rest on direct specification evidence;
  - `NON_BREAKING` allows only "unlikely" failures;
  - every inferred impact states its assumptions.

## How evidence grounding is enforced

1. **Closed evidence set.** Each record lists its citable items with stable IDs:
   - `base.element` and `revision.element` (pointer, status, value);
   - `difference` (structural diff);
   - `base.parent` and `revision.parent`;
   - `base.operation` and `revision.operation`;
   - `change.description` (tool wording, *not* spec text);
   - `operations.affected`.

   Items exist only when the resolver produced them. Absence (`not_found`) is shown as evidence; unresolved sides
   (`not_located`/`ambiguous`) carry no value.
2. **Decode-time restriction.** The JSON schema sent with each request restricts every `evidence_references` item to
   an `enum` of that record's IDs.
3. **Post-validation.** This covers every provider, including the fake one:
   - exact keys and types, enum values, non-empty strings;
   - references must be a subset of the supplied IDs;
   - at least one *specification* item must be cited whenever any exists;
   - no duplicate references;
   - the impact consistency rules above.

   Any violation means `invalid_response`. It is recorded with `validation_errors` and the raw output, is never
   repaired, and counts toward `max_consecutive_errors`.
4. **Prompts** instruct the model to:
   - use only the supplied evidence;
   - not invent client or server behavior;
   - separate BREAKING from POTENTIALLY_BREAKING with an explicit test;
   - state its assumptions (A1–A4 from the annotation guidelines) and uncertainty;
   - return only JSON.

## Data splits and leakage controls

| Split | Records | Use |
|---|---|---|
| `dev.jsonl` | 30: the 10 annotator-calibration records + 20 from the pool **outside** the 180-record annotation sample (spread over change types and identities; evidence resolved at build time from the checksum-verified spec cache) | Debugging rules and prompts |
| `eval_unlabeled.jsonl` | The 180 annotation-sample records, unlabeled, with hidden `sample_set`/`design_weight` | **Held out.** Not run, inspected or tuned on until gold exists |

Dev and held-out records are disjoint (tested). One rule change was made after inspecting **dev** output: type rules now
compare `format`, so adding `format: uuid` to a request is no longer treated as a widening. No change was based on held-out data.

## Example outputs (real dev records; rule baseline; not validated against gold)

| Record | Evidence (resolved) | Rule → prediction |
|---|---|---|
| `stripe-api--2026-08--2026-09#c-7828d1282236`: response enum value `touch_n_go` added, **935** operations | `difference`: enum `added_values: [card_present, interac_present, touch_n_go]` | `response.enum.value_added` → POTENTIALLY_BREAKING (high); cites base/revision element and difference |
| `digitalocean-api-v2--2026-08--2026-09#c-6a7dc35f4511`: optional response property `ip` removed | `element: removed`; base parent says not required | `response.property.removed_optional` → POTENTIALLY_BREAKING (medium) |
| `digitalocean-api-v2--2026-08--2026-09#c-e64183b49303`: response `vpc_uuid` format narrowed none → uuid | `difference`: `/format` added `uuid` | `response.type.narrowed` → NON_BREAKING (medium) |
| `digitalocean-api-v2--2026-08--2026-09#c-a4ddff4d9ed0`: security scope `nfs:read` added | `difference`: added `nfs:read`, removed `nfs:list` (a rename) | `security.added` → BREAKING (medium). The rule's documented limitation covers renames. |
| `digitalocean-api-v2--2026-08--2026-09#c-bc32ee2e057a`: response `allOf` member swapped | `ref_changed`: `pagination` → `pages_pagination` | `allof.changed` → POTENTIALLY_BREAKING (low) |

Dev distribution (descriptive only): 5 BREAKING, 8 POTENTIALLY_BREAKING, 17 NON_BREAKING, 0 abstained.
The LLM components ran only with the **fake** provider (no API key is configured), so their dev outputs are
schema-valid placeholders, **not results**.

## Commands

```bash
python -m api_sentinel.analysis build-inputs          # dev + held-out inputs (idempotent)
python -m api_sentinel.analysis rules-doc --force     # regenerate the rule table doc
bash scripts/experiments/run_offline_dev.sh           # all six approaches on dev (offline, free) + comparison
python -m api_sentinel.experiments run experiments/configs/change_analysis_llm_compat_dev_openai.yaml \
    --set model.name=<openai-model-id> --set dataset.limit=4                                          # paid, OpenAI
python -m api_sentinel.experiments inspect results/change_analysis_dev_openai/<run>                   # review a run
python -m api_sentinel.experiments run experiments/configs/change_analysis_llm_compat_dev.yaml       # paid, needs .env
python -m api_sentinel.experiments run experiments/configs/change_analysis_llm_impact_dev.yaml       # paid, needs .env
python -m api_sentinel.experiments reproduce results/change_analysis_dev/<run> --strict
python -m api_sentinel.experiments compare <run_a> <run_b> ...
# after annotation + adjudication, and after freezing + committing the methodology:
python -m api_sentinel.analysis build-gold            # exits 3 and writes no splits while anything is pending
bash scripts/experiments/run_final_eval.sh [--llm]
```

## Before evaluation against human annotations

The offline infrastructure is complete: the severity baseline, weighted metrics, the gold pipeline, the stage guard,
comparison, hybrid and ablation. What remains:

1. **Live LLM dev runs.** These need an API key (30 calls per config). Inspect the invalid-output rate and evidence
   references, and fix prompts **on dev only** (create v2; never edit v1).
2. **Freeze and commit** the rules (`rules-v1` or a dev-motivated v2), prompt versions, model, effort and the hybrid threshold.
3. **Annotate and adjudicate, then run `build-gold`.** It must report `complete`.
4. **Run `run_final_eval.sh`.** It covers the representative set (unweighted + weighted) and the targeted set (unweighted).
5. **Define a human rubric for impact-reasoning explanations** (RQ4). This is not implemented.
