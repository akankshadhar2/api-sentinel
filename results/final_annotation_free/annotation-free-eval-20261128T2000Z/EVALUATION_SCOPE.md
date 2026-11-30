# Annotation-free evaluation scope (fixed before any new prediction run)

Written 2026-11-28, before the runs in `runs/` were made. Repository commit `13319e1` (clean tree).
The team decided to skip human annotation of the 180-record pilot sample. This document fixes what is evaluated,
how, and with which claims allowed. It does **not** change the frozen methodology (`docs/METHODOLOGY_FREEZE.md`):
rules-v1, validator, prompt `impact_reasoning/v3` (A2), labels and estimators are used unchanged.

## Sources and what they may support

| Source | Ground truth | Allowed claims |
|---|---|---|
| A. Synthetic benchmark v0.1 (Workstream 2, Sriya's branch at `ad731f7`; 23 cases, one seeded change each) | `gold_label` per case, designed with the seeded change and checked against `docs/ANNOTATION_GUIDELINES.md` in the Workstream 1 alignment review (4 labels revised). **The data files still mark them `provisional_author_proposed`.** Independent of every model prediction. | Accuracy, per-class P/R/F1, macro-F1, confusion matrices, coverage, exact McNemar (descriptive, n=23) |
| B. Test fixtures `tests/fixtures/specs/` (5 pairs) | **None.** They pin oasdiff findings (rule id, level, operation), not compatibility labels. The labels in `tests/test_live_impact.py` were written by the developer while writing the test, not independently. | Not evaluated (not applicable) |
| C. Prompt development validation (A1, A2 runs) | None (dev records unlabeled) | Validity / acceptance rates only, labelled development validation |
| D. Real API pilot v0.1 (6 APIs, 15 pairs) | **None** (annotation skipped) | Descriptive distributions, method agreement, qualitative cases. **No accuracy/P/R/F1.** No method is "correct" because another agrees with it. |
| `data/sample/v0.1` (synthetic smoke data) | Hand-written smoke labels; README: "not research results" | Not applicable |

## A. Synthetic benchmark: protocol

**Unit:** the seeded change of each case (n = 23). Both versions of a case differ only in that change (by construction:
`make_app("v1")` vs `make_app("v2")`), so every contract change detected in a case belongs to it.

**Primary pipeline (end-to-end, the real system):** `analyze` on the case's `v1.json` / `v2.json` (oasdiff 1.39.0,
normalization, evidence, rules-v1, oasdiff severity, LLM impact v3). Per method, the case prediction is the **most
severe** label among the case's detected contract changes (BREAKING > POTENTIALLY_BREAKING > NON_BREAKING), the same
max aggregation the severity baseline uses (`max_level`). Fixed rules:
- Changes where the method abstains (rules: no rule matched; LLM: rejected/refused/error) are ignored in the max.
  If the method abstains on **all** detected changes of a case, the case counts as an abstention (wrong, and reported
  in coverage).
- If oasdiff detects **no** contract change in a case, every method predicts NON_BREAKING ("no contract change
  detected"), identically for all methods.
- The LLM label is used only when its output was accepted by the unchanged validator. A separate row reports
  "LLM with rules fallback" (the label `analyze` shows), clearly marked as a combination.

**Secondary pipeline (clean per-change records):** `data/synthetic/v0.1/records.jsonl` (Sriya's analysis records built
from the hand-written change records, oasdiff not run). One record per case, no detection noise. Methods: rules-v1 and
LLM impact v3. The oasdiff level there is hand-entered (`tool_severity`), so the severity baseline on this pipeline is
reported as "documented oasdiff level", not as a tool run.

**Model:** `gpt-4.1-2025-04-14`, prompt `impact_reasoning/v3`, settings of
`experiments/configs/change_analysis_llm_impact_dev_openai.yaml` (max_tokens 8192, effort null, temperature null,
fallbacks null). §8 of the freeze document (provider/model) is still PENDING; this is the model used for A1/A2 dev
validation, and that is stated as a limitation.

**Statistics:** n = 23 is small. Exact McNemar tests for rules vs LLM and severity vs LLM (correct/incorrect,
abstention = incorrect), two-sided, reported **descriptively** with no claim of significance beyond the stated p-values
and no multiplicity correction (exploratory). Percentile bootstrap CIs (1,000 resamples, seed 13) for accuracy and
macro-F1.

**Known contamination (disclosed):** during amendment A2, v3 was run on 5 benchmark pairs (descriptive check, outputs
seen, not used for adoption). rules-v1 was frozen (2026-11-24) before the benchmark existed (2026-11-26).

## D. Real API pilot: protocol

- **Rules and oasdiff severity on all contract changes** of the 15 pairs (free, deterministic), from the committed
  candidate changes plus evidence resolved from the local spec cache.
- **LLM impact v3 on the 210 sampled records** (30 dev + 180 sample: 150 representative + 30 targeted). The 30 dev
  records reuse the A2 v3 run (`change-analysis-llm-impact-dev-openai-v3-20261128T011529Z-046d2c0e`, same prompt,
  model and settings). The 180 are run once through the experiment runner at `experiment.stage: final_evaluation`
  (clean committed tree), with `dataset.labeled: false`, so no metrics are computed.
- Descriptive weighted estimates for the representative set use the existing design weights; the targeted set is
  reported unweighted and separately.
- Agreement: pairwise agreement rates and Cohen's kappa between methods, described as agreement, never accuracy.

## Cost of live calls (documented before running)

About 23 (secondary) + ~35 (primary, one per detected change) + 180 (pilot) ≈ 240 calls to `gpt-4.1-2025-04-14`,
roughly 2.8k input / 0.6k output tokens each: about $2.5–3.5 at list price.
