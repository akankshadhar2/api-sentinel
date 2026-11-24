# Methodology freeze: API change analysis evaluation

> **Frozen on:** 2026-11-24, before any human gold label exists and before any live LLM run. No held-out prediction or
> label has been seen.
> **Rule:** items marked **FROZEN** may not change after `build-gold` is first run. Items marked **PENDING** must be
> filled in and frozen *before* the first `stage: final_evaluation` run, using development evidence only. Any later change
> is recorded as a dated **amendment** (§12) and flagged in the write-up.
> **Machine-readable parts:** `experiments/primary_comparisons.yaml` (primary family),
> `experiments/configs/change_analysis_*_eval.yaml` (final configs) and `src/api_sentinel/experiments/survey.py` (estimators).

## 1. Research questions (FROZEN)

| RQ | Question |
|---|---|
| RQ1 | How well do automated approaches classify the client compatibility of real OpenAPI changes against human judgment? |
| RQ2 | Does an interpretable rule set beat the diff tool's own severity? |
| RQ3 | Do LLMs add value over rules, and does resolved specification evidence matter? |
| RQ4 | Can an LLM explain impact correctly, keeping direct evidence apart from inference? |
| RQ5 | Does routing confident cases to rules and the rest to an LLM help? |

## 2. Units, labels and dispositions (FROZEN)

- **Unit:** a contract-scope semantic change (`candidate_id`).
- **Labels:** `BREAKING`, `POTENTIALLY_BREAKING`, `NON_BREAKING` (`docs/ANNOTATION_GUIDELINES.md` §2–3, assumptions A1–A4).
- **Dispositions:** `labeled`, `not_a_change`, `insufficient_evidence`. Only `labeled` records enter label metrics.
  Excluded records are counted, and their weighted share is reported.
- **Positive class for binary metrics:** `BREAKING`.

## 3. Approaches

| Approach key | Definition | Status |
|---|---|---|
| `oasdiff_severity_semantic` | ERR→BREAKING, WARN→POTENTIALLY_BREAKING, INFO→NON_BREAKING; max level over the raw findings; abstains explicitly | **FROZEN** (`oasdiff-severity-semantic-1`) |
| `structured_rules` | 55 ordered rules | **FROZEN** (`rules-v1`, SHA-256 `86380e00…cd923f`) |
| `llm_compatibility` | Prompt `compatibility_classification/v1`, output `compatibility-output-1` | Prompt and schema **FROZEN**; provider, model and effort **PENDING** (§8) |
| `llm_impact` | Prompt `impact_reasoning/v1`, output `impact-output-1` | As above |
| `hybrid_rules_llm:high` | Rules when rule confidence ≥ `high`, otherwise `llm_compatibility`. The LLM does not see the rule output. | Threshold **FROZEN**: `high` (primary) |
| `hybrid_rules_llm:medium` | Same, with threshold `medium` | **Retained as a secondary sensitivity arm.** Reported whatever its outcome; never substituted for the primary arm. Its config is created at freeze time. |
| `llm_compatibility:no_evidence` | `llm_compatibility` with `evidence_mode: description_only`: every specification evidence item is withheld; same prompt version, model and effort | **FROZEN** design |

**Hybrid threshold rationale.** Rule confidence was assigned per rule when the rules were written, from the guideline
definitions: 28 high, 24 medium and 3 low. `high` routes only guideline-unambiguous cases to rules. On the 30 dev records it
covers 20. The threshold is not tuned; dev has no labels.

## 4. Comparisons (FROZEN)

**Primary family.** Endpoint: the **design-weighted accuracy difference** on the representative set. Holm–Bonferroni at a
family-wise α = 0.05.

| ID | RQ | A | B |
|---|---|---|---|
| P1 | RQ2 | `structured_rules` | `oasdiff_severity_semantic` |
| P2 | RQ3 | `llm_compatibility` | `structured_rules` |
| P3 | RQ3 | `llm_compatibility` | `llm_compatibility:no_evidence` |
| P4 | RQ5 | `hybrid_rules_llm:high` | `llm_compatibility` |

P4 compares against the LLM alone, chosen a priori. The audit's "best component" wording would have required a post-hoc choice.

**Secondary comparisons.** Reported with unadjusted p-values and CIs, labelled secondary:
- the same pairs on weighted macro-F1 and weighted BREAKING F1 (paired Rao–Wu intervals);
- the same pairs on the **API-balanced sample**, unweighted (McNemar plus accuracy difference);
- the same pairs on the **targeted set**, unweighted (McNemar), described as difficult purposive cases and **never** as population
  estimates;
- `llm_impact` vs `llm_compatibility`, and `llm_impact` vs `structured_rules`;
- `hybrid_rules_llm:medium` vs `hybrid_rules_llm:high`.

**Exploratory.** Everything else, including per-API, per-change-type and per-direction breakdowns.

## 5. Metrics, weighting and variance (FROZEN)

### Unweighted metrics

Unweighted metrics describe the evaluated records:
- accuracy;
- per-class and macro precision, recall and F1;
- binary metrics with BREAKING as positive;
- a confusion matrix with an abstain column;
- a seeded percentile bootstrap (1,000 replicates, seed 13, 95%).

Abstentions and invalid outputs count as incorrect and add no false positive.

### Design-weighted metrics (representative set only)

The weighted metrics are ratio estimators of the corresponding pool quantities, in the domain of human-labeled
records. Each record carries:
- the weight w_i = N_h/n_h of its sampling stratum, unchanged by collapsing or exclusions;
- a variance stratum with N_c and n_c.

Here n_c counts all *sampled* records, including excluded ones.

**Accuracy and accuracy differences.** Taylor linearization; stratified SRS without replacement, with FPC:

    R̂ = Σ_D w_i y_i / Σ_D w_i
    e_i = w_i (y_i − R̂) for domain records, e_i = 0 for sampled-but-excluded records
    V̂(R̂) = (1/N̂_D²) Σ_c (1 − n_c/N_c) · n_c/(n_c − 1) · Σ_{i∈c} (e_i − ē_c)²
    CI: R̂ ± t_{df, 0.975} · SE,   df = Σ_c n_c − C over the C non-certainty variance strata (= 98 for this design)

For a paired difference, y_i = c_Ai − c_Bi on the same records and weights. The test is a Wald t-test with the same df.

**Precision, recall, F1 and their paired differences.** Rao–Wu rescaling bootstrap:
- in each non-certainty variance stratum, draw m_c = n_c − 1 units with replacement from its n_c sampled units, including
  excluded placeholders;
- multiplier a_i = 1 − λ + λ·(n_c/m_c)·r_i, with λ = √(1 − n_c/N_c);
- certainty strata are fixed (a_i = 1);
- 1,000 replicates, seed 13, 95% percentile interval;
- the same replicate weights are used for both approaches in a paired comparison;
- the approximate p-value is 2·min(P*(Δ ≤ 0), P*(Δ ≥ 0)), secondary only.

**Certainty strata.** These contribute zero variance (n = N): the 9 strata of Netlify, Twilio and Xero (42 records).

**Singleton collapsing rule** (`survey.COLLAPSE_RULE`). A stratum with n = 1 < N is merged into the non-certainty stratum
of the **same pair** with n ≥ 2 and the largest N (ties: smallest name). If the pair has none, the same rule applies within the
same API; otherwise it is an error. It is computed from `sampling_frame.jsonl` (design only), and the resulting map is:

| Singleton stratum (N, n) | Merged into → variance stratum (N_c, n_c) |
|---|---|
| `digitalocean-api-v2--2026-08--2026-09\|ERR` (21, 1) | `…2026-08--2026-09\|INFO+collapsed` (244, 17) |
| `digitalocean-api-v2--2026-09--2026-10\|ERR` (10, 1) | `…2026-09--2026-10\|INFO+collapsed` (207, 14) |
| `digitalocean-api-v2--2026-09--2026-10\|WARN` (4, 1) | `…2026-09--2026-10\|INFO+collapsed` (207, 14) |
| `github-rest-2026-03-10--2026-08--2026-09\|WARN` (7, 1) | `…2026-08--2026-09\|INFO+collapsed` (84, 15) |
| `github-rest-2026-03-10--2026-09--2026-10\|ERR` (5, 1) | `…2026-09--2026-10\|INFO+collapsed` (80, 15) |
| `stripe-api--2026-08--2026-09\|WARN` (11, 1) | `…2026-08--2026-09\|ERR+collapsed` (696, 16) |

That leaves 19 variance strata: 9 certainty and 10 sampled. A test pins the map.

**Reporting requirement.** Every weighted metric is shown with:
- the CI;
- Kish n_eff (≈ 69 for the full representative design);
- the included and excluded sampled counts;
- per-API unweighted results;
- the statement that it estimates the sampling pool.

`metrics.json → weighted` and `compare` enforce this.

**Assumptions and approximations:**
1. Within-stratum fractional-interval systematic sampling is treated as SRS without replacement. This is usual and conservative when the implicit
   change-type ordering is informative.
2. **Collapsing** treats the merged group as one stratum with f_c = n_c/N_c and unequal original weights. Between-stratum differences are counted
   as variance, so the variance is typically **overstated**. The merged FPC is approximate.
3. First-order linearization for ratios. It can be unstable for small domains, for example a class with few records.
4. Rao–Wu percentile intervals for non-smooth metrics (F1) with small class counts are approximate. An empty denominator yields 0.
5. Only sampling variance is represented. Annotation noise is not: 150 records are single-annotated, so report κ.
6. Weighted estimates refer to this pilot's pool (6 APIs, 15 pairs), not to APIs in general.

## 6. Multiple-comparison correction (FROZEN)

Holm–Bonferroni over P1–P4 (`compare --primary experiments/primary_comparisons.yaml`), using the weighted t-test p-values.

For the **targeted set** (unweighted runs), `compare` applies Holm to the McNemar p-values of the same four pairs, labelled
secondary/descriptive. For the **API-balanced sample**, the unweighted McNemar p-values are reported **unadjusted** and
labelled secondary. No other family is corrected; all non-primary results are reported as secondary or exploratory.

## 7. Prompts and prompting experiments

| Item | Status |
|---|---|
| `compatibility_classification/v1`, `impact_reasoning/v1` (SHA-256 recorded per run) | **FROZEN** as the baseline prompts. Never edited. |
| Planned dev-only Stage 1 variants: few-shot (examples from dev records only), reasoning-first output, checklist; × effort {low, medium} | **PENDING / not implemented.** Selection criteria are fixed now: validity ≥ 95% on dev, then cost. Held-out performance is never used. |
| Variants carried to held-out evaluation | **PENDING**: at most two, frozen before the final stage; secondary comparisons vs v1. |

## 8. Provider, model and settings (PENDING)

No provider or model is selected:
- no API key is configured;
- the Anthropic configs are templates;
- an OpenAI provider is under consideration and not implemented.

Before the final stage, record each of the following in an amendment, after the dev validation run:

| Item | To record |
|---|---|
| Provider | Which provider |
| Model | The **exact model snapshot ID** |
| Effort | The effort / reasoning setting |
| `max_tokens` | The value used |
| Fallbacks | The fallback policy |
| Dev validation | The run IDs |

## 9. Evidence ablation (FROZEN)

`evidence_mode: description_only` keeps change type, direction, tool description, affected operations and the `missing` list
(with `specification_evidence_withheld_for_ablation`). It drops the base/revision element, difference, parent and
operation items.

Prompt version, output schema, model and effort are identical to `llm_compatibility`. Default rendering is byte-identical
to the full mode (tested).

## 10. Annotation and adjudication (FROZEN; `docs/ANNOTATION_GUIDELINES.md`)

**Workflow:**
1. Calibration on 10 rows outside the sample.
2. Two annotators label 105 rows each; 30 of these are shared and unmarked.
3. Disposition is decided before the label.

**Final decisions:**
- single rows: final when they have an annotator and a date;
- shared rows: agreement is final; disagreements need an adjudication with the adjudicator and a date;
- `build-gold` writes nothing while any record is pending.

**Agreement:** disposition agreement, plus label κ where both annotators labeled. Report it overall, for the representative
part and for the targeted part.

**Impact-explanation rubric (RQ4):** proposed in `docs/RESEARCH_QUALITY_AUDIT.md` §1. **PENDING**: to be frozen as
`impact-rubric-v1` after calibration on dev explanations.

## 11. Held-out leakage prevention (FROZEN)

- LLM inputs come from an allowlist. They contain no gold labels, dispositions, severity, rule IDs or sampling metadata (tested).
- Rules never read severity.
- `experiment.stage`:
  - `development` refuses held-out records;
  - `final_evaluation` requires labeled data, only held-out records, and a clean committed git tree.
- Dev and held-out records are disjoint.
- Configurations are selected on dev evidence only. Held-out results never feed back into rules, prompts, thresholds or the
  collapsing rule.

## 12. Amendments

| Date | Change | Reason | Before/after gold? |
|---|---|---|---|
| — | none yet | — | — |

## 13. Checklist before the first final-evaluation run

| Item | Status |
|---|---|
| Rules `rules-v1`, baseline mapping, ablation design, hybrid threshold, primary family, estimators, collapsing rule | FROZEN (this document) |
| Provider, model snapshot, effort, `max_tokens`, fallbacks | PENDING (§8) |
| Prompt variants beyond v1 (if any) | PENDING (§7) |
| Config for `hybrid_rules_llm:medium` (secondary arm) | PENDING: create at freeze |
| Impact rubric v1 | PENDING (§10) |
| All of the above committed; `build-gold` reports `complete` | PENDING |
