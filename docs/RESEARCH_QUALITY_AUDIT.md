# Research-quality audit: change analysis and evaluation

> **Date:** 2026-11-24. **Scope:** an audit of the uncommitted offline infrastructure on `feature/akanksha-change-analysis`.
> **No code, rule, prompt, schema or data was changed for this audit.** No live LLM call was made and no gold label
> exists. All facts come from the repository, from dev records, or from sampling metadata, and each is marked
> **MEASURED** or **ESTIMATE**. Held-out records were never inspected for tuning. The only uses of the 180 held-out
> records are counts of sampling-design properties (strata, weights).

## 0. Verification (MEASURED)

| Check | Result |
|---|---|
| `pytest -q` | **325 passed** (22.4 s) |
| `python -m api_sentinel.dataset verify` | **15/15 pairs ok**: raw gzip and uncompressed checksums, decompression, row counts |
| `python -m api_sentinel.dataset check-sample` | **12/12 ok**: disjoint sets, π = n_h/N_h, weights sum to 2,318, calibration and assignment checks |
| Protected paths (`data/sample`, `data/real`, `annotations`, shared schemas, prompts, existing results) | Unchanged |
| Working tree | 30 uncommitted paths from the offline-infrastructure phase (plus this audit document); HEAD = origin (`675a0c5`) |

## Summary of findings

| # | Finding | Severity |
|---|---|---|
| F1 | **The stratified bootstrap misstates variance for the weighted estimates.** 9 certainty strata (42 records, π = 1) are resampled, adding variance that does not exist. 6 sampled strata have n_h = 1, so they contribute none. The two errors pull in opposite directions, so the interval error has an unknown sign. | **High**: fix before final evaluation |
| F2 | **There is no weighted paired comparison.** `compare` offers only an unweighted McNemar test, which describes the 150 evaluated records, not the pool. | **High** |
| F3 | **Weighted precision is low.** Kish effective sample size n_eff ≈ **69** of 150. Stripe holds **67%** of the total weight from 36 records, and the maximum weight is 46.5. | **High**: affects how results can be claimed |
| F4 | **The impact explanations have no human evaluation (RQ4).** Only structure, grounding and consistency are validated automatically. | **High** for RQ4 |
| F5 | **The hybrid threshold can't be tuned honestly with current data.** The dev set has no labels, so a sensitivity analysis can only use label-free diagnostics unless dev labels are created. | Medium |
| F6 | **Prompting experiments are thin.** Only zero-shot v1 prompts exist, with effort and evidence ablation as the only knobs. There is no few-shot, self-consistency or reasoning-first variant. | Medium |
| F7 | **The shared `ChangeRecord` can't hold analysis output losslessly.** 9/30 dev records fail validation (7 null direction, 3 null change type; one record has both). Operations, evidence status, pointer anchoring and multiple fingerprints don't fit. | Medium: blocks downstream integration |
| F8 | **The `README.md` status table is stale.** It lists normalization, structured rules and impact reasoning as "Planned". | Low |

## P1 resolution status (updated 2026-11-24)

| P1 item | Finding | Status | Where |
|---|---|---|---|
| Fix weighted variance and CIs | F1 | **RESOLVED** | `src/api_sentinel/experiments/survey.py`, `metrics.weighted_report`; tests in `tests/test_survey_statistics.py` |
| Weighted paired comparison | F2 | **RESOLVED** | `experiments/compare.py` (`weighted_paired`, Holm), `experiments/primary_comparisons.yaml` |
| Methodology freeze record | (post-hoc selection risk) | **RESOLVED** for decisions that can be frozen now; provider, model, effort, prompt variants and impact rubric are explicitly **PENDING** | `docs/METHODOLOGY_FREEZE.md` |
| n_eff and per-API reporting | F3 | **RESOLVED** (reporting). The low precision itself is inherent to the design and is now disclosed with every weighted number. | `metrics.json → weighted.design`, `per_api_unweighted`; the `compare` Markdown header |

**F1 resolution, with two corrections to the audit's own proposal:**
1. **Domain estimation.** The audit formula is only correct with the *design* n_h. The implementation counts every
   sampled record, including those later excluded (`not_a_change` / `insufficient_evidence`), as a zero contribution.
   Conditioning on the remaining domain count gives a different, wrong variance. A hand-calculated test shows the
   difference: 0.0593 vs 0.0778.
2. **Degrees of freedom.** The design df is ≈ **98** (108 sampled units in 10 non-certainty variance strata, minus 10).
   The earlier "≈ 9" was a slip and is corrected in §2.1.

The method is:
- certainty strata are held fixed (zero variance);
- the 6 singleton strata are collapsed by the pre-declared rule, computed from the sampling frame only (map in
  `METHODOLOGY_FREEZE.md` §5, pinned by a test);
- the FPC is applied per variance stratum;
- linearized variance and a t interval for accuracy;
- a paired Rao–Wu bootstrap for precision, recall and F1.

Approximations are documented: SRSWOR for systematic sampling, the collapsed-stratum FPC, linearization, percentile intervals
for F1, and no annotation noise.

**F2 resolution:**
- the weighted paired accuracy difference uses the design-based variance and a Wald t-test (df 98);
- paired Rao–Wu intervals and approximate p-values cover Δ macro-F1 and Δ BREAKING-F1;
- Holm runs over P1–P4;
- the unweighted McNemar is kept for the API-balanced sample and the targeted set, with distinct scope labels, and targeted
  runs are never weighted.

F4–F8 (P2/P3) are unchanged and still open.

---

## 1. Impact-reasoning evaluation (RQ4)

### 1.1 Rubric

**What is scored:** each *validated* impact output. Invalid outputs are counted separately as failures and not scored.

**Scale:** each dimension is scored **0–3** with anchors. Separate yes/no **critical-error flags** override the dimension
scores when results are reported.

| Dimension | 3 | 2 | 1 | 0 |
|---|---|---|---|---|
| **D1 Change understanding**: what changed, where, and in which direction | Element, location, direction and the change itself are all correct and specific | Correct with a minor imprecision (e.g. names the component but not the property) | Partly wrong (e.g. right element, wrong direction or operation) | Wrong or missing |
| **D2 Evidence correctness**: do the cited IDs support each claim? | Every `direct_evidence` statement is supported by its cited items; no claim exceeds the evidence | One minor over-reach or a missing citation | Several unsupported claims, or a key claim rests on `change.description` only | Contradicts the cited evidence, or invents specification content |
| **D3 Client impact**: are the affected client profiles realistic and specific? | Profiles are concrete and plausible (e.g. "generated SDKs with closed enums for `status`"), and scope is correct | Plausible but generic | Over- or under-inclusive (e.g. "all clients" for a client-dependent case) | Unrealistic or irrelevant |
| **D4 Failure scenarios**: previously valid behavior, failure mode, cause | A concrete base-valid interaction, a precise failure and a correct mechanism; or correctly states none | Mostly correct; the mechanism is vague | The scenario is implausible or not previously valid | Missing, or wrong for the change |
| **D5 Reasoning quality**: logical chain, direct/inferred separation, consistency with the assessment | Direct and inferred claims are correctly separated; the assessment follows; no gaps | Minor gap | Inferences presented as direct evidence, or the assessment is weakly justified | Incoherent or self-contradictory |
| **D6 Uncertainty and assumptions** | Names the operative assumptions (A1–A4 or others) and the real missing context; likelihoods are calibrated | Assumptions are present but incomplete | Overconfident, or lists irrelevant uncertainty | No uncertainty where it is clearly needed |

**Critical-error flags** (yes/no):
- **CE1** fabricated specification content;
- **CE2** wrong direction (request/response);
- **CE3** claims a failure for all clients where it depends on client behavior;
- **CE4** an assessment that contradicts the explanation's own failure analysis.

**Reporting.** For each approach report:
- the mean (with CI) and the distribution of each dimension;
- the rate of each critical error;
- the **acceptable-explanation rate**: all dimensions ≥ 2 and no critical error, an a-priori definition.

Do not report a single averaged "quality score" as the primary result.

### 1.2 Independent scoring procedure

1. **Order.** Explanation scoring happens **after** the gold labels for the scored records are final. This stops
   explanations from anchoring the compatibility labels.
2. **Records.** The 30 double-annotated records (24 representative + 6 targeted) are scored by both raters. Optionally,
   the whole representative set is split between raters, with the 30 overlap records used for agreement.
3. **Blinding.** Raters see the record's evidence (the annotator view) and the explanation. They do **not** see which
   approach, model or prompt version produced it. When several systems are compared, items are shuffled across systems
   with a seed. Raters are not shown the gold label while scoring D1–D6; they may consult their own annotation.
4. **Calibration.** Before the main round, use 5 dev explanations (never held-out ones). Revise the anchors once, then freeze them
   with a version, e.g. `impact-rubric-v1`.
5. **Format.** One row per (record, system), with the six scores, four flags, a free-text note and minutes spent. Each
   rater has their own file, as in the current assignments. A template is **not yet created**.

### 1.3 Agreement and adjudication

**Agreement:**
- **D1–D6:** quadratic-weighted Cohen's κ, or Krippendorff's α (ordinal) when more than two raters or missing scores occur. Also report
  exact agreement and agreement within ±1.
- **CE flags:** Cohen's κ, plus **Gwet's AC1**, because flags will be rare and κ is unstable at low prevalence.
- **Interpretation:** with ≤ 30 overlap items, report agreement *with bootstrap CIs* and treat κ < 0.6 on any dimension
  as a rubric problem to fix in a revision. Do not drop the dimension silently.

**Adjudication.** Adjudicate when the score difference is ≥ 2 on any dimension or any CE flag disagrees. The adjudicator
records the final score and a rationale, and both raters' originals are kept. Single-rated items stand as scored.
Rubric changes are allowed only between calibration and the main round, never after scores are seen.

**Effort (ESTIMATE):** about 3–5 minutes per explanation, so 30 records × 2 raters × k systems ≈ 3–5 h per system.

---

## 2. Weighted paired comparisons (RQ2, RQ3, RQ5)

### 2.1 Method

For records i in the representative gold set, let c_Ai and c_Bi be 1 when the approach is correct and 0 otherwise.
Abstentions count as incorrect, as in the existing metrics.

**Target:** the pool-level accuracy difference

    Δ = Σ_i w_i (c_Ai − c_Bi) / Σ_i w_i

It is paired by construction: same records, same weights. Because Σw is the same for both approaches, Δ is a weighted
mean of the per-record differences d_i = c_Ai − c_Bi ∈ {−1, 0, 1}.

**Variance (design-based, stratified, with the finite-population correction):**

    Var(Δ̂) = (1/N̂²) Σ_h N_h² (1 − n_h/N_h) s²_{d,h} / n_h ,   N̂ = Σ w_i

- s²_{d,h} is the within-stratum variance of d.
- **Certainty strata** (n_h = N_h) contribute **0**.
- **Single-record strata** (n_h = 1) must be **collapsed** with another stratum. Collapse with the pair's
  largest stratum (same API, same pair), according to a rule fixed *before* seeing results.

**Test.** A Wald test of Δ = 0 using t with design df = (records in non-certainty strata) − (sampled strata after
collapsing). That is ≈ 108 − 10 ≈ 98 here, so t ≈ normal.

**For F1 and other non-linear metrics.** Use a **paired stratified bootstrap** with the Rao–Wu rescaling:
- resample record *pairs* within each non-certainty stratum (n_h − 1 draws, rescaled weights);
- hold certainty strata fixed;
- compute the metric difference on each replicate.

This also corrects **F1** for the existing single-metric stratified bootstrap.

**Multiple comparisons.** Pre-register a small set of primary contrasts:
- RQ2: rules vs severity;
- RQ3: LLM-only vs rules, and LLM vs the no-evidence ablation;
- RQ5: hybrid vs its best component.

Apply Holm–Bonferroni to these. Everything else is exploratory.

### 2.2 How this differs from the existing McNemar test

| | Existing `compare` McNemar | Proposed weighted paired test |
|---|---|---|
| Question | On *these evaluated records*, do the two approaches err asymmetrically? | Is the accuracy difference non-zero *in the pool* the sample represents? |
| Weights | None: each record counts once | Design weights (Stripe 67% of weight) |
| Inference | Conditional on the sample (exact binomial on discordant pairs) | Design-based (stratified, FPC, collapsed strata) |
| Valid for | The API-balanced sample and the targeted set | The representative set only |

**Both should be reported, each labelled.** McNemar stays the right test for the targeted set, which has no weights.

### 2.3 Limitations (ESTIMATES unless marked)

- **Effective sample size.** MEASURED: n_eff ≈ 69. Weighted comparisons therefore have the precision of about 69
  simple-random records.
- **Detectable differences.** With an assumed 20% discordance between two approaches:
  - SE(Δ) ≈ √(0.20/69) ≈ 0.054, so differences below about **15 points** are unlikely to be detected (80% power, α = 0.05).
  - The unweighted McNemar on 150 records detects about **10 points** under the same assumption.
  - On the 30 targeted records, only very large differences (about 25+ points) are detectable.
- **Strata are small and must be collapsed.** About 10 sampled strata remain after collapsing the 6 singleton strata. The
  collapsing rule adds a small, conservative bias to the variance, so it must be fixed in advance.
- **One API dominates.** Weighted results largely reflect Stripe's 36 records. Always show per-API results (unweighted
  within each API) beside the pooled ones.
- **Annotation noise is ignored.** Neither test accounts for label noise, and 150 of 180 records are single-annotated.
  Report κ alongside the results.
- **Exclusions shrink the sample.** Excluded dispositions reduce n further. The domain estimator handles this, but n_eff drops.

---

## 3. Hybrid confidence threshold (RQ5)

**Current setting:** `hybrid_min_rule_confidence: high`.

**Rationale:** each rule's confidence was assigned when the rule was written, from the annotation-guideline definitions.
- `high` means the label follows directly from a guideline criterion with no extra assumption.
- `medium` means it depends on server or client behavior the spec rarely states.
- `low` is a guideline default without evidence.

The rule table has 28 high, 24 medium and 3 low rules (MEASURED). So "high" routes exactly the cases the guidelines treat as
unambiguous to rules, and everything else to the LLM. It was chosen *a priori*, not tuned.

**Dev coverage (MEASURED, 30 dev records):** rule confidence is high for 20, medium for 8 and low for 2. At `high`, about 2/3 of
dev records are decided by rules.

**Development-only sensitivity analysis.** Dev has no labels, so accuracy-based tuning on dev is impossible today.
Proposed, in order of preference:

1. **Label-free diagnostics on dev** (no labels needed; needs the LLM dev run):
   - coverage per threshold;
   - LLM-vs-rule agreement *within* each confidence tier. High agreement in the `medium` tier suggests a lower threshold
     would change little;
   - the LLM invalid-output rate by tier.
2. **Optional dev labels.** One person labels the 20 non-calibration dev records under the guidelines. These are marked
   `dev_labels`: never gold, never in κ, stored separately. Use them only to inspect, not to optimize, threshold behavior.
   n = 20–30 is too small to choose a threshold by accuracy.
3. **Pre-registration.** Freeze `high` as the **primary** hybrid. Optionally pre-declare `medium` as a **secondary sensitivity**
   arm. Both are run on held-out data once, and both are reported. Never pick the better one after seeing gold.

**Protection against held-out leakage:**
- the stage guard blocks development runs on held-out records;
- thresholds live in committed configs;
- final runs require a clean tree, so the threshold in force is pinned by the commit.

**Recommendation:** add the threshold, and any sensitivity arms, to a short "methodology freeze" record before running `build-gold`.

---

## 4. Prompting-strategy experiments (RQ3)

**Supported now:**
- **Prompts:** zero-shot instruction prompts `compatibility_classification/v1` and `impact_reasoning/v1`, with a strict JSON
  schema and per-record evidence-ID enums.
- **Knobs:**
  - `model.effort` (low…max) as a reasoning-depth knob, via `--set`;
  - `method.evidence_mode` (`full` / `description_only`);
  - model choice;
  - hybrid routing.
- **Legacy prompt:** `classify_breaking/v1` uses the sample-dataset fields (`PROMPT_FIELDS`), so it can't run on analysis records and isn't comparable.

**Missing:**

| Strategy | What it needs (no v1 edits) |
|---|---|
| Few-shot | A `$examples` variable in a **new** template (e.g. `compatibility_classification_fewshot/v1`), and a versioned example file drawn **only from dev records** with dev labels (§3.2), recorded by SHA-256 |
| Reasoning-first output | A new template/version plus an output-schema variant whose `analysis` field comes before `prediction` (a new schema version; the validator gains a variant) |
| Self-consistency | `method.n_samples` + aggregation (majority, ties → abstain) in a predictor wrapper. Current Claude models take no temperature, so diversity comes from repeated calls only; cost × k. |
| Checklist / decision-procedure prompt | A new template that walks the BREAKING-vs-POTENTIALLY test step by step |
| Effort sweep | Configs or a script running effort ∈ {low, medium, high} with everything else fixed |

**Proposed reproducible design:**
1. **Stage 1 (dev only, exploratory).** Variants V0 = v1 zero-shot, V1 = few-shot (k = 3, fixed examples), V2 = reasoning-first,
   V3 = checklist, each × effort {low, medium}. Record:
   - validity rate;
   - evidence-citation behavior;
   - agreement with rules;
   - cost and latency;
   - accuracy only on dev labels, and only for inspection.
2. **Freeze.** Pick at most **two** variants by pre-stated criteria (validity ≥ 95%, cost), *not* by held-out performance.
   Record template, version, SHA-256, model snapshot and effort in the methodology freeze.
3. **Stage 2 (held-out, once).** Run the frozen variants plus the v1 baseline. The primary contrast is chosen variant vs v1, with Holm correction (§2.1).
4. **Never edit a published version.** Every change is a new version; `reproduce` already refuses edited prompts.

---

## 5. Downstream integration (Sriya, Amitha)

**Known module needs.** From `docs/SCHEMAS.md` and `README.md`:
- **Amitha** owns regression-test generation.
- **Sriya's** current module scope is **not documented** in the repo since dataset ownership moved. It is likely reporting or the
  demo. *Confirm with Sriya.*

### 5.1 Fields downstream modules need from change analysis

| Field | Source today | Amitha (tests) | Sriya (reporting/demo, to confirm) |
|---|---|---|---|
| Change ID, pair, API identity, base/revision commit + URL | Analysis record | ✓ | ✓ |
| Affected operations (method, path, operationId), all of them | `affected_operations` (first 20) + `n_affected_operations` | ✓ (test targets) | ✓ |
| Side (request/response), status code, media type, parameter `in`/name | `direction`; status and media type only inside pointers or tool text | ✓ **needs structured fields** | – |
| Element pointer, base and revision, with the file it refers to | `evidence.base/revision.pointer` (analyzed file) | ✓ | ✓ |
| Concrete before/after values: enum added/removed, constraint bounds, type/format, required-in-parent | `evidence.difference`, `parent`, summarized `value` | ✓ **critical** | ✓ |
| Evidence status (present / not_found / not_located / ambiguous) | Analysis record | ✓ (skip or flag) | ✓ |
| Prediction, confidence, rationale, evidence references, abstain reason | Run `predictions.jsonl` | ✓ | ✓ |
| `failing_behaviors` (previously valid behavior, failure mode, why, likelihood) | Impact reasoner output | ✓ (test scenario seeds) | ✓ |
| `suggested_test_scenarios` | **Not defined** (open item 8 in SCHEMAS.md) | ✓ | – |
| Provenance (method, rule-set/prompt version, model, commit) | Run `metadata.json` | – | ✓ |

### 5.2 Mismatches with the shared `ChangeRecord` (0.1-draft)

MEASURED on the 30 dev records by validating a direct mapping. **9 of 30 fail.**

| Shared field | Analysis reality | Consequence / required handling |
|---|---|---|
| `direction` (required enum request/response/parameter/security/global) | `null` for endpoint, security and component changes (7/30 dev; 413/2,318 pool) | Needs explicit unknown/not-applicable handling. A mapping (endpoint → `global`, security scope → `security`) is possible but must be documented. Parameter changes are `request` in analysis but `parameter` exists in the shared enum, so this is ambiguous. |
| `change_type` (required enum) | `null` when not in the taxonomy (3/30 dev; 205 pool) | Mapping to `other` loses "not inferable"; keep `rule_id` alongside, or allow null |
| `operation` (one, optional) | One semantic change spans up to 1,420 operations (7/30 dev are multi-operation; 821 pool) | Needs a list (already proposed, PILOT_REPORT §10) |
| `location.json_pointer` ("RFC 6901 pointer within the schema") | URI-fragment, document-absolute pointers (`#/components/...`) into the **analyzed** file (bundled for DigitalOcean, converted for Netlify) | Different form and anchor. Needs a `pointer_base` (spec side + analyzed file) and a convention. |
| `before` / `after` (any JSON, null = ?) | Summarized values with an explicit status | Null can't distinguish "absent in that version" from "unknown". Needs an evidence status. |
| `message` (one) | Up to 3 distinct messages | Lossy |
| `oasdiff_fingerprint` (one) | One per member raw finding | Needs a list (already proposed) |
| (none) | Predictions, impact outputs | No shared contract for analysis **outputs** exists. Downstream needs one. |
| `change_id` / `pair_id` patterns | — | **Compatible** (dotted versions pass; MEASURED) |

**Unknown-value handling requirements for any shared contract:**
- tri-state values (present / absent / unknown), never a bare null;
- direction and change type explicitly unknown, never defaulted;
- abstentions as `prediction: null` plus a reason;
- invalid model outputs flagged, never dropped;
- truncation flags on summarized values;
- pointers always paired with their file and spec side.

**Recommendation (no schema change now).** Write a review proposal for Sriya and Amitha covering:
- nullable direction and change type;
- `affected_operations[]`;
- `evidence_status`;
- `pointer_base`;
- `fingerprints[]`;
- a new shared `AnalysisResult` schema (prediction, evidence references, failing behaviors, `suggested_test_scenarios`).

Until it's agreed, offer an analysis → shared **export adapter** that documents every lossy mapping.

---

## 6. Prioritized recommendations

| Priority | Recommendation | Why | Effort (ESTIMATE) |
|---|---|---|---|
| **P1 ✅** | **Fix weighted variance:** certainty strata fixed, singleton strata collapsed by a pre-declared rule, analytic stratified variance with FPC for accuracy, Rao–Wu paired bootstrap for F1 | F1 | 0.5–1 day |
| **P1 ✅** | **Add the weighted paired comparison** (Δ, design-based SE, t-test, Holm) next to McNemar in `compare` | F2 | 0.5 day |
| **P1 ✅** | **Write a methodology freeze record** before `build-gold`: primary contrasts, hybrid threshold and sensitivity arm, prompt variants, model snapshot, effort, strata-collapsing rule | Prevents post-hoc selection | 1–2 h |
| **P1 ✅** | **Report n_eff and per-API results** next to every weighted estimate | F3 | 1–2 h |
| **P2** | Impact-explanation rubric v1: templates, blinded shuffling, an agreement script (weighted κ, α, AC1), adjudication | F4 | 1 day + rating time |
| **P2** | Schema proposal and export adapter for downstream modules; confirm Sriya's scope | F7 | 0.5–1 day |
| **P2** | Optional dev labels (20 records, never gold) for threshold and prompt inspection | F5 | 1–2 h of labeling |
| **P3** | Prompt variants (few-shot, reasoning-first, checklist), self-consistency wrapper, effort-sweep configs; dev-only Stage 1 | F6 | 1–2 days, plus API cost |
| **P3** | Update the `README.md` status table | F8 | 15 min |

None of these require live LLM calls except the prompt-variant Stage 1 and the LLM-dependent hybrid diagnostics.
