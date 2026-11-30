# Sampling methodology: pilot v0.1 annotation sample

> **Date:** 2026-11-21. Code: `src/api_sentinel/dataset/sampling.py`. Config and seed (20261120): `annotations/pilot_v0.1/sampling_config.yaml`.
> Self-check: `python -m api_sentinel.dataset check-sample` (also run by the tests). Counts: `docs/PILOT_REPORT.md` §12.

## Sets

| Set | n | Design | Used for |
|---|---|---|---|
| **API-balanced stratified sample** (file `representative.jsonl`) | 150 | Probability sample with known inclusion probabilities | Evaluation. Use **design weights** for pool-level estimates. |
| **Targeted sample** (`targeted_review.jsonl`) | 30 | Purposive (difficult or uncertain normalization) | Stress-test reporting only. **Excluded from population estimates.** |
| **Calibration** (`calibration.jsonl`) | 10 | Purposive, outside the 180 | Annotator practice only. **Never gold, never evaluated, never in κ.** |
| **Double annotation** | 30 of the 180 | 24 from the API-balanced sample (4 per API) + 6 targeted | Agreement (κ) and adjudication |

**Naming.** `representative.jsonl` keeps its file name for compatibility, but the design is **API-balanced**, not
self-weighting. Each API identity gets an equal share, capped at its size. Twilio, Netlify and Xero are taken in full, and
Stripe, DigitalOcean and GitHub get 36 each. Stripe holds 67% of the pool but 24% of the sample. **Unweighted** statistics over the 150
therefore describe an API-balanced sample, **not** the pool. Only **design-weighted** estimates refer to the 2,318-record pool. The pool
itself reflects our choice of 6 identities and 15 pairs, so no estimate generalizes to "APIs in general".

## Design of the API-balanced sample

1. **Identities:** an equal share each, capped at the identity's size, with the excess redistributed equally.
2. **Pairs within an identity:** in proportion to size, with at least 1 per pair (every pair is sampled).
3. **Strata within a pair:** hidden oasdiff severity, allocated in proportion with at least 1 per non-empty stratum where room allows.
   This gives 25 strata (pair × severity).
4. **Within a stratum:** a fractional-interval systematic sample with a seeded random start, over records sorted by
   (change type, direction, rule, seeded hash). Change type is therefore an **implicit** stratum, giving proportional spread with no
   per-type quota.
5. **Inclusion probability** π_i = n_h / N_h and **design weight** w_i = N_h / n_h for every record in stratum h. The 42
   records of the three small identities have π = 1.

## Verification (measured 2026-11-21)

| Check | Result |
|---|---|
| API-balanced 150 and targeted 30 are disjoint, no duplicate IDs | ✅ (0 overlap) |
| π_i = n_h / N_h for every record in all 25 strata | ✅ |
| Weights sum to N_h in every stratum, and to **2,318** overall | ✅ (2318.0) |
| **Empirical check:** the design re-run with 400 different seeds | ✅ Mean z = 0.00, and 0.35% of records have \|z\| > 3 (≈0.27% expected under normality). All 42 certainty records were selected every time. |
| Targeted records have no design weight | ✅ (30/30 `design_weight = null`) |
| Calibration disjoint from the 180, and absent from assignments and the combined sheet | ✅ |
| The 30 shared records appear in **both** assignments; the A ∩ B overlap is exactly those 30; no duplicates within an assignment | ✅ (105 + 105, union 180) |
| Selection unchanged by the evidence review | ✅ (frozen ID-order hashes in `tests/test_dataset_sampling.py`) |

## Estimation rules

- **Pool-level rates** (for example the share of BREAKING, or model accuracy over the pool): use the weighted estimator Σ w_i·y_i / Σ w_i
  over the API-balanced sample.
- **Variance:** treat each stratum as SRS without replacement (stratified variance with the finite-population correction). Systematic
  sampling has no unbiased variance estimator, and this is the standard approximation. Report bootstrap or analytic CIs **with n**.
- **Per-API results:** unweighted within an identity, with probabilities equal within a stratum. Reweight by severity stratum if
  severity composition matters.
- **Targeted:** report separately as "difficult cases (purposive, n = 30)". Never pool it with the API-balanced results or weight it.
- **Calibration:** never reported as results.
- **Excluded dispositions** (`not_a_change`, `insufficient_evidence`): see `docs/ANNOTATION_GUIDELINES.md` §7. They are removed from
  label metrics, their weighted share is reported, and the weights stay as they are (domain estimation).

## Weighted evaluation (implemented 2026-11-24)

- **Gold construction.** `python -m api_sentinel.analysis build-gold` copies each representative record's `design_weight`,
  `stratum`, `stratum_N`/`stratum_n` and pre-declared **variance stratum** (`variance_stratum`, `_N`, `_n`; singleton strata
  collapsed, see `docs/METHODOLOGY_FREEZE.md` §5) into `gold/eval_representative.jsonl`. It first verifies them against `sampling_frame.jsonl`: the weight must
  equal the frame's weight and satisfy w·π = 1. Targeted records must carry no weight. Any mismatch is an error.
- **Runner.** With `evaluation.weights: {field: design_weight, stratum_field: variance_stratum, population_field: variance_stratum_N, sample_field: variance_stratum_n}`, the runner validates every weight and design size before predicting. Weights must be finite and > 0,
  sizes must be positive integers with n ≤ N, and uncollapsed singleton strata are rejected. A targeted record makes the run fail.
- **Metrics.** `metrics.json` keeps the unweighted metrics, which describe the API-balanced sample, and adds `weighted`:
  - ratio estimators for the contract-scope pool, in the domain of human-labeled records;
  - a design-based linearized variance with FPC for accuracy, and Rao–Wu bootstrap intervals for the other metrics;
  - Kish n_eff, included and excluded counts, and per-API unweighted results.
- **Excluded dispositions.** These are dropped from both. Weights are not rescaled (domain estimation), and
  `gold_report.json` gives the excluded records' weighted share.
- **Targeted set.** Always run with `evaluation.weights: null`, and reported separately (`scripts/experiments/run_final_eval.sh`).

## Known limitations

- 36 rows per large identity means rare change types appear only by chance. 30 overlap rows give a wide CI for κ.
- Joint inclusion probabilities of systematic samples are not all positive, so variance estimates are approximations.
- Allocation minima (at least 1 per pair and per severity stratum) oversample small strata. The weights correct point estimates
  but raise variance.
