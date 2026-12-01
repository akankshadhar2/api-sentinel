# Experiment methodology: API change analysis

> **Status (2026-11-24):** all offline infrastructure is implemented and tested. **No human gold labels exist, so no
> accuracy, precision, recall or F1 has been computed for any approach.** No live LLM call has been made. Every
> number in this repository so far is either a dataset statistic or a description of predictions on the
> development subset.

## 1. Research questions

| RQ | Question | Evidence that will answer it |
|---|---|---|
| RQ1 | How well do automated approaches classify the client compatibility of real OpenAPI changes against human judgment? | Per-approach metrics on the held-out representative set: unweighted, plus design-weighted pool estimates |
| RQ2 | Does an interpretable rule set beat the diff tool's own severity? | Structured rules vs the oasdiff severity baseline: same records, McNemar test |
| RQ3 | Do LLMs add value over rules, and does resolved specification evidence matter? | LLM-only classifier vs rules; LLM with evidence vs the **no-evidence ablation** |
| RQ4 | Can an LLM explain impact while keeping direct evidence apart from inference? | Impact reasoner: label metrics, plus the validated-output rate (grounding and consistency). Explanation quality needs a human rubric (§9). |
| RQ5 | Does combining rules and an LLM help? | Hybrid vs its components |

## 2. Labels and dispositions

Three compatibility labels: `BREAKING`, `POTENTIALLY_BREAKING`, `NON_BREAKING`. Their definitions are in
`docs/ANNOTATION_GUIDELINES.md` §2–3, with standard client assumptions A1–A4.

`disposition` is a **separate** decision with three values:
- `labeled`: the record receives one of the three labels;
- `not_a_change`: the record is excluded from label metrics;
- `insufficient_evidence`: the record is excluded from label metrics.

Excluded records are counted and reported. Their design-weighted share estimates the pipeline's false-candidate rate.

## 3. Approaches

All approaches run through the same runner (`python -m api_sentinel.experiments run CFG`), on the same record IDs,
splits and evaluation code.

| # | `method.type` | What it is | Model calls | Version identifiers recorded |
|---|---|---|---|---|
| 1 | `oasdiff_severity_semantic` | **Reference baseline.** oasdiff level mapped to a label, aggregated per semantic change | none | `oasdiff-severity-semantic-1`, the mapping, SHA-256 of every raw-finding index |
| 2 | `structured_rules` | 55 ordered, documented rules (`docs/CHANGE_ANALYSIS_RULES.md`) | none | `rules-v1` + rule-table SHA-256 |
| 3 | `llm_compatibility` | LLM-only classifier with strict, evidence-grounded JSON | 1 per record | prompt template/version/SHA-256, model, effort, output schema version |
| 4 | `llm_impact` | LLM impact reasoner. Its `compatibility_assessment` is the label. | 1 per record | as 3 |
| 5 | `hybrid_rules_llm` (optional) | Rules when the rule's confidence is ≥ `high`, LLM classifier otherwise. The LLM never sees the rule output. | ≤ 1 per record | as 2 + 3, plus the threshold and per-record `details.path` |
| 6 | `llm_compatibility` + `evidence_mode: description_only` (optional ablation) | Approach 3 with every specification evidence item withheld. The model keeps only change type, direction, tool description and operations. | 1 per record | as 3; `evidence_mode` in metadata |

**Frozen prompts for final evaluation:**

| Approach | Prompt |
|---|---|
| `llm_compatibility` (and the hybrid and ablation built on it) | `compatibility_classification/v1` |
| `llm_impact` | `impact_reasoning/v3`, SHA-256 `fbc41a19…` (amendment A2); `impact_reasoning/v1` (`5f07b5f0…`, original) and `impact_reasoning/v2` (`ac91fb57…`, A1, superseded) are kept unchanged |

v2 was adopted by amendment A1 in `docs/METHODOLOGY_FREEZE.md` §12, after a dev-only OpenAI check.

### The oasdiff severity baseline

**Mapping:**

| oasdiff level | Label |
|---|---|
| `ERR` | `BREAKING` |
| `WARN` | `POTENTIALLY_BREAKING` |
| `INFO` | `NON_BREAKING` |

**Aggregation:** the **maximum** level over the semantic change's raw findings (read from
`raw_findings/<pair>.index.jsonl.gz`). One declaration reached through several operations is treated as severe if any
member finding was. The level distribution is kept in `details.level_counts`.

**Abstentions** (never counted as runner errors):

| Reason | When |
|---|---|
| `raw_findings_missing` | A member raw-finding ID is not in the index |
| `level_unknown` | A member finding has no level |
| `severity_mismatch` | The aggregate disagrees with the stored semantic severity (a data-integrity check) |

A test confirms that the stored severity equals the max over raw findings for all 2,318 contract-scope changes. In practice
no group mixes levels.

**Limitations.** oasdiff levels describe how the *tool* rates a rule, not client compatibility. Specifically:
- the level is often the same for request and response variants where client impact differs;
- WARN has no fixed meaning;
- every new response enum value is rated without regard to client handling;
- documentation-scoped findings are excluded upstream (metadata scope);
- Stripe's ERR-heavy volume (871 of 1,562 contract changes) reflects many `anyOf` expansions.

The mapping is a heuristic reference point. **It is never ground truth and is never used to create, check or tune labels.**
The legacy `oasdiff_severity` method (for `data/sample/v0.1`) is unchanged.

## 4. Data, splits and sampling

| Split | Records | Role |
|---|---|---|
| `data/analysis/pilot_v0.1/dev.jsonl` | 30: 10 calibration + 20 from **outside** the 180-record annotation sample | **Development only**: debugging, prompt and rule iteration. Never evaluated against gold. |
| `data/analysis/pilot_v0.1/eval_unlabeled.jsonl` | 180 (150 representative + 30 targeted) | **Held out.** Each record carries `split_role: eval_heldout`. |
| `…/gold/eval_representative.jsonl` | Representative records whose final disposition is `labeled` | Final evaluation: unweighted **and** design-weighted |
| `…/gold/eval_targeted.jsonl` | Targeted records whose final disposition is `labeled` | Final evaluation: **unweighted only**, reported separately |

**Sampling.** The representative set is an API-balanced stratified sample (`docs/SAMPLING_METHODOLOGY.md`). Each
record's design weight is w = N_h / n_h = 1 / π. `build-gold` checks every weight against
`annotations/pilot_v0.1/sampling_frame.jsonl`. The weight must equal the frame's weight and satisfy w·π = 1, and the stratum
is attached. Targeted records must carry no weight.

## 5. Annotation, adjudication and gold construction

`python -m api_sentinel.analysis build-gold` reads `annotations/pilot_v0.1/assignments/annotator_{A,B}.jsonl` and
`adjudication_template.csv`. It decides each record as follows:

| Record | Final when | Source |
|---|---|---|
| Single-annotated (150) | `review_status` annotated/adjudicated **and** `annotator` **and** `annotated_at` are set | `single` |
| Double-annotated (30), annotators agree on disposition (and label) | Both rows finished | `double_agreed` |
| Double-annotated, annotators disagree | `adjudicated_disposition` (plus `adjudicated_label` if labeled), `adjudicator` and `adjudicated_at` are all set | `adjudicated` |
| Anything else | — | **pending** |

A label on an excluded disposition, a missing label on `labeled`, or an unknown value is an **error**, never silently
fixed.

**No evaluation files are written while any record is pending.** The command exits with code 3 and writes only
`gold/gold_report.json` with status `incomplete`. `--allow-partial` writes clearly marked splits to `gold_partial/`,
which no shipped config reads.

The report also includes:
- excluded counts per sample set and the pending IDs;
- the adjudication count;
- the weighted excluded share;
- inter-annotator agreement on the shared records: disposition agreement, and label percent agreement plus Cohen's κ where both
  annotators labeled. These are given overall, for the representative part (≤ 24) and for the targeted part (≤ 6);
- SHA-256 of every input file.

## 6. Metrics

**Unweighted** (existing, unchanged):
- accuracy;
- per-class and macro P/R/F1;
- binary P/R/F1 with `BREAKING` as positive;
- a confusion matrix with an abstain column;
- a seeded percentile bootstrap;
- breakdowns by change type and direction.

Abstentions count as wrong and add no false positive. On the representative set these numbers **describe the
API-balanced sample**: Stripe is 24% of it but 67% of the pool.

**Design-weighted** (`evaluation.weights: {field: design_weight, stratum_field: variance_stratum, population_field: variance_stratum_N, sample_field: variance_stratum_n}`; representative set only):
- weighted accuracy, per-class / macro / binary P/R/F1, a weighted confusion matrix in estimated pool records,
  estimated support, and the weighted abstention rate;
- **accuracy:** a design-based linearized variance (stratified SRS without replacement with FPC; certainty strata 0;
  singleton strata collapsed by a pre-declared rule) with a t interval;
- **precision, recall and F1:** Rao–Wu rescaling bootstrap intervals;
- Kish n_eff, included and excluded counts, per-API unweighted results, and stated limitations.

Exact methods are in `docs/METHODOLOGY_FREEZE.md` §5.

These are ratio estimators for the **contract-scope candidate pool, restricted to records humans labeled** (domain
estimation; weights are not rescaled after exclusions). `metrics.json` labels the scope of each block
(`scope`, `weighted.scope`).

Weights are validated before any prediction. The run is refused if a weight is missing, non-numeric, non-finite or ≤ 0, if a
stratum is missing, or if a targeted record is present.

**Comparison** (`python -m api_sentinel.experiments compare RUN…`):
- refuses runs that differ in dataset SHA-256, split, record IDs, labeled flag, stage or weighting;
- reports each run's provenance;
- gives pairwise prediction agreement;
- for labeled runs, gives an exact McNemar test on per-record correctness (unweighted).

**Not computed without gold:** any accuracy, precision, recall or F1. Unlabeled runs write
`{"evaluated": false, …}` with prediction counts only.

## 7. Leakage prevention

1. **LLM inputs are an allowlist** (`analysis.records.LLM_INPUT_FIELDS`). They exclude gold labels, dispositions, annotator
   fields, oasdiff severity and level, rule IDs, normalization flags and sampling metadata. Attempting to include any of
   these raises an error (tested).
2. **Rules never read oasdiff severity** (tested). The severity baseline is a separate method.
3. **Held-out records can't run in development.** Any record with `split_role: eval_heldout` makes a run fail unless
   `experiment.stage: final_evaluation` is set.
4. **Final evaluation is locked down.** `experiment.stage: final_evaluation` requires labeled data, only held-out records,
   and a **clean committed git tree**, so the recorded commit pins the exact rules, prompts and code.
5. **Dev and held-out are disjoint** (tested). Rule and prompt changes may only be motivated by dev records. To date
   there is one such change, the `format`-aware type rules.
6. **Prompts are frozen.** Published prompt versions are never edited, and `reproduce` refuses a changed prompt SHA-256.

## 8. Reproducibility

Every run records:
- the resolved config and its hash;
- dataset name, version, split, path and SHA-256;
- method description (rule-set or baseline version and fingerprints, evidence mode, hybrid threshold);
- model provider, requested model and responding model(s), and settings;
- prompt template, version, SHA-256 and full text;
- per-record rendered-prompt SHA-256;
- git commit, branch and dirty files;
- environment, timing, token usage and latency;
- errors and invalid outputs with validation errors.

Use `reproduce` (with `--strict` for deterministic methods) and `rescore`. Rescoring also covers the weighted metrics,
because each prediction row stores its `sampling` weight and stratum. Details: `docs/reproducibility.md`.

## 9. Known limitations

- **Small samples.** n ≤ 150 representative and ≤ 30 targeted, with 36 records per large API. Rare change types are thin,
  and κ on ≤ 30 records has wide intervals.
- **Narrow source.** Six APIs, two to three version pairs each, two of which dominate the pool. Weighted estimates refer to
  this pool, not to "APIs in general".
- **Variance estimates are approximate.** The representative sample is systematic within strata; the stratified
  bootstrap and SRS-variance treatment are approximations.
- **Single annotation for most records.** 150 records are annotated once. Only 30 records measure agreement.
- **LLM non-determinism and contamination.** LLM outputs are not deterministic. All six APIs are public, so the specs
  are likely in model training data.
- **Explanation quality isn't evaluated.** The impact reasoner's explanations are only checked for structure,
  grounding and consistency. A human rubric (correctness, grounding, usefulness) is not yet defined.
- **The hybrid uses an untuned threshold.** It uses rule confidence `high`, chosen a priori. Changing it after seeing gold would be leakage.

## 10. Commands

```bash
# Offline development suite (no key, no cost): all six approaches on dev, then a comparison
bash scripts/experiments/run_offline_dev.sh

# Individual runs
python -m api_sentinel.experiments run experiments/configs/change_analysis_severity_dev.yaml
python -m api_sentinel.experiments run experiments/configs/change_analysis_rules_dev.yaml
python -m api_sentinel.experiments run experiments/configs/change_analysis_{llm_compat,llm_impact,hybrid,ablation}_offline.yaml
python -m api_sentinel.experiments compare results/change_analysis_dev/<a> results/change_analysis_dev/<b>

# Integrity checks
python -m api_sentinel.dataset verify && python -m api_sentinel.dataset check-sample

# After annotation + adjudication (refuses while anything is pending)
python -m api_sentinel.analysis build-gold
# After freezing and committing the methodology
bash scripts/experiments/run_final_eval.sh            # severity + rules
bash scripts/experiments/run_final_eval.sh --llm      # + LLM approaches (paid; needs an API key)
```

(Prefix `PYTHONPATH=src` if the editable install is not active.)
