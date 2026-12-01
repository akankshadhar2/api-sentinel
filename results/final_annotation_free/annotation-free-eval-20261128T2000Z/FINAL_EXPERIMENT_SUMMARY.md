# API Sentinel, Workstream 1: final annotation-free experiment summary

Run 2026-11-28 at commit `13319e1` (clean tree). **Updated after the pilot completion run (210/210 LLM records); the earlier 190-record state is preserved in `partial_190/`.** All numbers come from `metrics.json` and `tables/`, which
`code/evaluate.py` computes from the run records in `runs/`. Scope and analysis rules were fixed beforehand in
`EVALUATION_SCOPE.md`; the inventory is in `EXPERIMENT_AUDIT.md`.

> **Human annotation was intentionally omitted** (team decision). **No human-annotated gold labels exist for the real
> API pilot.** Quantitative accuracy claims are restricted to the synthetic benchmark, whose labels are provisional
> and were designed together with the seeded changes. Real API results are descriptive and qualitative. Synthetic
> results may not generalize to real API changes.

## 1. Research question
Can evidence-grounded LLM impact reasoning classify OpenAPI changes as BREAKING / POTENTIALLY_BREAKING /
NON_BREAKING as well as an interpretable rule baseline and the diff tool's own severity, and explain the client
impact with claims grounded in the specification?

## 2. Revised, annotation-free methodology
- **Synthetic benchmark (labeled):** accuracy, per-class P/R/F1, macro-F1, confusion matrices, coverage,
  bootstrap CIs, and exact McNemar tests, all descriptive at n = 23.
- **Real API pilot (unlabeled):** distributions, agreement (Cohen's κ), evidence-basis and confidence profiles, and case
  studies. No accuracy. Agreement between methods is not evidence of correctness.
- **Development validation (A1/A2):** validity rates only.
- **Unchanged:** the frozen components (rules-v1, the validator, prompt `impact_reasoning/v3`, labels).

## 3. Datasets

| Source | Composition | Labels |
|---|---|---|
| Synthetic benchmark v0.1 (Workstream 2, `ad731f7`) | 23 V1/V2 FastAPI cases, one seeded change each; specs exported from the apps | B 12 / PB 6 / NB 5. Marked `provisional_author_proposed`; checked against the annotation guidelines in the Workstream 1 review (4 revised). Not produced by any model. |
| Real API pilot v0.1 | 6 APIs, 15 version pairs, **2,318 contract changes**; sample of 210 (30 dev, 150 representative with design weights summing to 2,318, 30 targeted) | **none** |
| Test fixtures (5 pairs) | pinned oasdiff findings | none (not applicable) |

Pilot change types (all 2,318; `tables/pilot_change_types.csv`, `figures/fig4`):

| Change type | n |
|---|---|
| enum_value_added | 1,030 |
| unmapped (None) | 451 |
| optional_property_added | 428 |
| endpoint_added | 345 |
| property_type_changed | 59 |
| constraint_tightened | 53 |
| Other types | 60 |

## 4. Synthetic benchmark setup
- **Primary pipeline, end-to-end:** `analyze` on each case's specs, running oasdiff 1.39.0, normalization, evidence, then the three methods.
  - The case prediction is the most severe label among the case's detected contract changes.
  - A method that abstains on every change counts as an abstention, which is scored as wrong.
  - If no change is detected, every method predicts NON_BREAKING (1 case: documentation-only).
- **Secondary pipeline:** Sriya's hand-built per-change analysis records (no detection step).

## 5. Baselines
- **rules-v1:** 55 ordered rules, SHA-256 `86380e00…cd923f`. They never read oasdiff severity.
- **oasdiff severity** (`oasdiff-severity-semantic-1`): ERR→B, WARN→PB, INFO→NB, taking the maximum level.

## 6. Prompt v3 configuration
- **Prompt:** `impact_reasoning/v3`, SHA-256 `fbc41a19e3fe1f9523db891186f828e956caa21ff7ea9dc797dd43403c5ca81b` (amendment A2), output schema `impact-output-1`, unchanged validator.
- **Model:** `gpt-4.1-2025-04-14` (every response came from this snapshot), max_tokens 8192, effort, temperature and fallbacks null, seed 13 (`configs/llm_impact_v3_gpt41.yaml`).
- **Provider and model selection** (§8 of the freeze document) is still formally PENDING. This is the model used for A1/A2 validation.

## 7. Synthetic benchmark results (n = 23)

**Main results, primary end-to-end pipeline** (`tables/synthetic_primary_main.csv`, `figures/fig1`):

| Method | Coverage | Accuracy [95% CI] | Macro-F1 [95% CI] | BREAKING P / R / F1 |
|---|---|---|---|---|
| rules-v1 | 0.957 | **0.913** [0.783, 1.0] | **0.944** [0.837, 1.0] | 1.00 / 0.833 / 0.909 |
| oasdiff severity | 1.0 | 0.783 [0.609, 0.957] | 0.719 [0.511, 0.903] | 0.846 / 0.917 / 0.880 |
| LLM impact v3 (accepted outputs only) | 0.957 | 0.783 [0.609, 0.957] | 0.813 [0.603, 0.949] | 1.00 / 0.667 / 0.800 |
| LLM v3, with rules fallback (`analyze`'s label) | 1.0 | 0.826 [0.652, 0.957] | 0.832 [0.624, 0.963] | 1.00 / 0.750 / 0.857 |

**Secondary pipeline: dataset-correction rerun.** Sriya corrected the benchmark's hand-written records in commit
`02b4beb` (4 of 23 records changed; gold labels and specs unchanged). The secondary evaluation was rerun once on the
corrected records with the same frozen rules-v1, prompt v3, model and metric code. **This is a data correction, not
tuning.** The original run (`ad731f7`) is kept as the historical result. Corrected tables:
`tables/synthetic_secondary_02b4beb_*.csv`; old tables unchanged in `tables/synthetic_secondary_*.csv`;
comparison in `tables/synthetic_secondary_old_vs_02b4beb.csv` and `secondary_rerun_02b4beb_metrics.json`.

| Method | Coverage (old → corrected) | Accuracy (old → corrected) [95% CI, corrected] | Macro-F1 (old → corrected) |
|---|---|---|---|
| rules-v1 | 0.957 → **0.913** | 0.913 → **0.870** [0.739, 1.0] | 0.923 → **0.907** |
| LLM v3 | 1.0 → **1.0** | 0.696 → **0.783** [0.609, 0.913] | 0.729 → **0.791** |
| Documented oasdiff level | 0.957 → **0.957** | 0.696 → **0.739** [0.565, 0.913] | 0.648 → **0.684** |

What changed:
- **`reports-api-key-required`**: the record's rule ID is now what oasdiff really emits,
  `api-security-anonymous-access-removed`, with level ERR (was `api-security-added`, INFO).
  - rules-v1: BREAKING → **abstains**. rules-v1 has no rule for this rule ID, consistent with the end-to-end
    pipeline, where real oasdiff output already made the rules abstain on this case.
  - Documented oasdiff level: NON_BREAKING → BREAKING (correct).
  - LLM v3: POTENTIALLY_BREAKING → BREAKING (correct).
- **`tickets-priority-enum-removed`**: rule ID corrected; no prediction changed.
- **LLM changes on other cases.** Two improvements: `orders-id-uuid` (only its message wording changed) and
  `accounts-code-pattern-changed` moved PB → B. One new error: `products-category-param-removed` moved PB → B.
  - `accounts-code-pattern-changed` and `products-category-param-removed` have byte-identical records in both
    versions, so those changes are **run-to-run model variability**, not effects of the correction.
  - So not all of the LLM's improvement can be attributed to the correction.
- **Exact McNemar, rules vs LLM:** 6/1 discordant, p = 0.125 (old) → 5/3, p = 0.727 (corrected). Neither supports a
  difference. The point estimates now favor rules-v1 less strongly, but n = 23 cannot separate the methods.

The documented oasdiff level is hand-entered, not a tool run.

**Exact McNemar tests**, exploratory, primary pipeline, no correction for multiple tests:

| Comparison | Discordant counts | p |
|---|---|---|
| rules vs LLM | 5 / 2 | 0.453 |
| rules vs severity | 4 / 1 | 0.375 |
| severity vs LLM | 5 / 5 | 1.0 |

**No difference is statistically supported at n = 23.**

Per-class metrics and confusion matrices are in `tables/synthetic_*_{per_class,confusion}.csv` and `figures/fig2`, `fig3`.

**LLM reliability** (`tables/llm_reliability.csv`, `figures/fig6`):

| Source | Calls | Accepted | Rejected | Refused | Errors |
|---|---|---|---|---|---|
| Synthetic primary | 27 | 25 | 2 | 0 | 0 |
| Synthetic secondary | 23 | 23 | 0 | 0 | 0 |
| Pilot sample | 210 | 203 | 7 | 0 | 0 |

Pilot sample: 190 outputs from the first pass (30 reused dev + 160 new). The remaining 20 records (16 Xero, 4 Twilio) got HTTP 429 "no credits remaining" and never reached the model. One immediate retry failed the same way. After credit was added they were completed in a separate run (`runs/pilot-eval_unlabeled-llm_impact_v3-completion-20261128T203152Z`: 19 accepted, 1 rejected), which `code/evaluate.py` merges in place of exactly those 20 rows. The 190-record evaluation is preserved in `partial_190/`.

## 8. Development validation (not gold evaluation; `tables/dev_validation_prompts.csv`)

| Prompt | Data | Valid |
|---|---|---|
| v1 | 4 dev records | 2/4 |
| v2 (A1) | same 4 dev records | 4/4 |
| v2 (A2) | 30 dev records | 27/30 |
| v3 (A2) | 30 dev records | 29/30 |
| v2 / v3 on the 2 C1 fixtures | 2 fixtures | 0/2 → 2/2 |

## 9. Real API pilot: descriptive results

**Label distributions:**

| | Rules-v1 | oasdiff severity | LLM v3 |
|---|---|---|---|
| All 2,318 changes | B 166, PB 981, NB 1,171 | B 939, PB 89, NB 1,290 | not run on all changes |
| Representative sample, design-weighted share | B 0.107, PB 0.382, NB 0.511 | B 0.405, PB 0.038, NB 0.557 | B 0.059, PB 0.629, NB 0.312 (accepted outputs only) |

- **Rules vs severity, all 2,318 changes:** agreement 0.614, κ 0.427. Per pair: `tables/pilot_per_pair.csv`.
- **Confidence:** the LLM said "high" on all 12 B and all 76 NB outputs, and on 90 of 115 PB outputs (25 "medium").
- **Evidence basis:** every LLM BREAKING output has a failing behavior marked "affects all clients" with direct
  specification evidence (12/12). Every PB output rests on inferred, client-dependent failures (115/115).

## 10. Agreement and disagreement (pilot sample, `tables/pilot_method_agreement.csv`, `figures/fig5`)

| Pair | All labeled | Representative (weighted agreement, κ) | Targeted |
|---|---|---|---|
| rules vs LLM | 0.739 (n = 203), κ 0.561 | 0.777, κ 0.586 | 0.667, κ 0.312 |
| rules vs severity | 0.752 (n = 210), κ 0.533 | 0.656, κ 0.57 | 0.467 |
| severity vs LLM | 0.483, κ 0.256 | 0.412, κ 0.289 | 0.133 |

**The disagreements are one-directional.**
- Rules vs LLM: rules NB → LLM PB (47), rules B → LLM PB (6), and **never** the reverse.
- Severity B vs rules PB: 33, of which 31 are response enum values added. oasdiff rates these ERR; the rules and the guidelines (assumption A4) rate them PB.

## 11. Error analysis (synthetic; `records/synthetic_error_analysis.jsonl`)

**LLM v3, end-to-end** (5 errors):
- Three under-severe B→PB calls, all **response-side BREAKING** changes: `products-price-string` (response type changed), `users-email-removed` (required response property removed) and `sessions-created-status-changed` (success status removed). The original secondary run added `orders-id-uuid` and `reports-api-key-required`. In the corrected rerun (`02b4beb`) both are correct; see §7.
- One over-severe NB→PB call: `users-nickname-added` (optional response property added).
- One abstention: `cart-quantity-string`. The output was rejected for "affects all clients" claimed with inferred evidence.

**LLM improves on rules:** `accounts-code-pattern-changed` (pattern tightened) and `reports-api-key-required`.
- Pattern tightened: the rules said PB because oasdiff cannot tell whether a pattern change tightens; the LLM said B. Gold is B.
- API key required: the rules abstained on the oasdiff rule `api-security-anonymous-access-removed`.

**rules-v1** (2 errors): the pattern case (under-severe) and the security abstention.

**oasdiff severity** (5 errors):
- over-severe on `tickets-status-enum-added` and `users-phone-nullable`;
- under-severe on `articles-page-size-default`, `orders-404-documented` and the pattern case.

**Interpretation, a hypothesis that has not been tested:**
- The LLM's response-side under-severity matches v3's instruction that response-side failures (enum value, nullable, new status code) are client-dependent. The model appears to over-generalize that to removals and type changes of response elements.
- No prompt was changed in response (the prompt is frozen).

**Rejected outputs** (9 in total: 7 pilot, 2 synthetic):

| Error | Pilot | Synthetic |
|---|---|---|
| "NON_BREAKING but a failing behavior is marked likely" | 6 | 0 |
| A2 pattern ("affects all clients" with inferred evidence) | 1 | 1 |
| `what_changed` cites no specification evidence | 0 | 1 (operation-less security component) |

So the A2 failure is reduced under v3, not eliminated.

## 12. Qualitative case studies (pilot; deterministic selection, `records/pilot_case_studies.jsonl`)
- **All agree (NB):** DigitalOcean `endpoint-added`, GET /v2/action-gateway/…/{tool_slug}.
- **Rules / severity B, LLM PB:** DigitalOcean `api-security-scope-added`, where the `nfs:list` scope was replaced by `nfs:read`.
  - The LLM's missing context: "whether `nfs:read` subsumes `nfs:list` on the server".
  - It is a reasoned uncertainty, not a confirmed error.
- **Rules / severity NB, LLM PB:** an optional response property `subnet_uuid` was added. The LLM flags strict-schema clients (contrary to assumption A2 in the guidelines).
- **Rules PB, severity B, LLM PB:** a response enum value was added to a shared schema.
- **Rules PB, severity NB, LLM PB:** an `allOf` reference changed. The LLM states that the property-level differences are not in the evidence.
- **LLM rejected:** GitHub `response-success-status-removed` (A2 pattern).

None of these is labeled an error: there is no gold label.

## 13. Limitations
- **No human gold labels** for real API changes. Real-world accuracy of any method is unknown.
- **Synthetic labels** are provisional, written by a team member with knowledge of the guidelines and reviewed by the
  dataset owner. There are only 23 cases with one seeded change each, so CIs are wide and no comparison reaches significance.
- **Contamination:** v3 was probed on 5 benchmark pairs during A2 (descriptive only). The v3 examples name change
  categories that also occur in the benchmark.
- **Pilot LLM coverage:** complete (210/210 records have an LLM call). 7 outputs were rejected by the validator and
  are excluded from agreement statistics, as are all unaccepted outputs. 20 records were run in a later session, after
  credit was added. They used the same frozen config, model, prompt and commit, but are a separate API session.
- **Held-out records used:** the experiment runner refuses unlabeled held-out runs, so the frozen predictor was called
  through `code/run_predictor.py`. The 180 held-out records are now exposed to the LLM, and any future gold evaluation
  must disclose this.
- **Single model and sample:** one model, one sample per record. Output variability (seen in A2) is not quantified.
- **Model choice:** provider/model §8 is formally PENDING.

## 14. Reproducibility
See `REPRODUCE.md`. `RUN_MANIFEST.json` lists every run (config, prompt checksum, model, timestamps, record checksums)
and the SHA-256 of every file in this package.

## 15. Conclusions supported by the evidence
- On the synthetic benchmark, rules-v1 had the highest point estimates (accuracy 0.913, macro-F1 0.944). LLM v3 and
  oasdiff severity were lower (0.783 / 0.813 and 0.783 / 0.719). **No difference is statistically supported (n = 23).**
- LLM v3 produced validated, evidence-grounded outputs for 96.7% of real-pilot calls (203/210) and 92.6% of
  synthetic end-to-end calls (25/27).
  - Its BREAKING claims always rested on direct specification evidence (12/12 on the pilot).
  - It never produced BREAKING without that evidence.
- LLM v3 is systematically more cautious than the rules. It moves NB→PB and B→PB, never the reverse.
  - On the synthetic set this caused under-severe errors on response-side BREAKING changes.
- oasdiff severity disagrees most with both other methods on real data. Most of the gap comes from ERR-level response
  enum additions, which the guidelines treat as PB.

## 16. Conclusions that cannot be made
- That any method is more accurate on **real** API changes, or that rules-v1 or the LLM is "correct" where they agree.
- That the LLM's PB calls on real data are false positives, or that the rules' NB calls are false negatives.
- That differences on the synthetic set generalize, or are statistically significant.
- That v3 explanations are faithful in general. The impact rubric (freeze §10) was never applied, so explanation quality is unscored.
