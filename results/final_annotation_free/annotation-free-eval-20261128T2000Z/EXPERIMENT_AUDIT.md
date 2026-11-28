# Experiment audit (before the annotation-free evaluation)

Audited 2026-11-28 at commit `13319e1` (`feature/akanksha-change-analysis`, clean tree) and Sriya's
`feature/sriya-test-generation` at `ad731f7` (read only). Statuses: Complete / Partially complete / Not run /
Not applicable / Blocked. "Ann.-free?" says whether the item can be completed without human annotation.

## 1. Experiment configs (`experiments/configs/`, 21 files)

| Config group | Status | Ann.-free? | Note |
|---|---|---|---|
| `change_analysis_{rules,severity}_dev`, `*_offline` (fake provider) | Complete | yes | Pipeline checks; offline LLM runs use the fake provider and are **not results** |
| `change_analysis_llm_{impact,compat,ablation,hybrid}_dev_openai` | Impact: Complete (A1, A2). Compat: Partially complete (1 run, 4 records). Ablation / hybrid: Not run | yes | Development configs |
| `change_analysis_*_eval` (rules, severity, llm_compat, llm_impact, hybrid, ablation) | **Blocked** | **no** | Require human gold (`build-gold`); the runner refuses `final_evaluation` with `labeled: false`. Will not be run (annotation skipped). |
| `llm_only_classifier*`, `oasdiff_severity_baseline` (sample data) | Complete (smoke) | n/a | Synthetic smoke data |

## 2. Datasets and manifests

| Dataset | Status | Labels | Role here |
|---|---|---|---|
| `data/real/pilot/v0.1` (6 APIs, 15 pairs, 2,318 contract changes; spec cache present locally, 136 MB, git-ignored) | Complete | none | Source D (descriptive only) |
| `data/analysis/pilot_v0.1/{dev (30), eval_unlabeled (180)}` + manifest | Complete | none | Source D sample; 150 representative records carry design weights summing to 2,318 |
| `data/sample/v0.1` (synthetic smoke) | Complete | hand-written smoke labels | Not applicable ("not research results", data/README.md) |
| Sriya's `data/synthetic/v0.1` (23 analysis records) + `benchmark/v0.1` (23 FastAPI V1/V2 cases) | Complete | `gold_label` in `case.yaml` = `provisional_label` in `labels_provisional.jsonl` (identical for all 23); marked `provisional_author_proposed`; 4 labels revised after the Workstream 1 review | **Source A** (the only labeled set) |

## 3. Synthetic benchmark
23 cases, one seeded change each, labels B 12 / PB 6 / NB 5. Before this audit: no Workstream 1 classification run
on it (only 5 pairs were probed with v3 during A2, descriptively). **Not run → can be run.**

## 4. Labeled fixtures / regression cases
`tests/fixtures/specs/` (5 pairs): pinned oasdiff findings only, **no compatibility labels** → **Not applicable**.
`tests/fixtures/llm/a2/` (4 recorded LLM outputs): validator regression data, not labels → Not applicable.
The labels in `tests/test_live_impact.py` were written by the developer while writing the test → not independent → not used.

## 5. Annotation files (status only)
`annotations/pilot_v0.1/`: sample (150 + 30), assignments for 2 annotators, calibration, adjudication template.
**Every annotation field is empty.** Human annotation: **Not applicable (skipped by team decision).** Everything that
depends on it (gold splits, final accuracy on real changes, design-weighted accuracy, P1–P4 primary comparisons) is
**Blocked** permanently under this decision.

## 6. Prompt runs (v1, v2, v3)

| Run | Status |
|---|---|
| A1: v1 vs v2 on 4 dev records | Complete (2/4 → 4/4 valid) |
| A2: v2 vs v3 on 30 dev records + 2 fixtures (C1) + descriptive fixture/benchmark checks | Complete (v2 27/30, v3 29/30; C1 2/2) |
| Compatibility classifier (v1) live | Partially complete (4 dev records) |

## 7. Offline experiment runs
`results/_scratch/` (git-ignored): offline (fake-provider) runs of all six approaches and `comparisons/offline_dev.*`.
**Complete as pipeline checks; not research results.**

## 8. Real API pilot runs
Collection, normalization, evidence, sampling: Complete. Classification of the pilot: rules and severity only on the
30 dev records (development runs). **LLM v3 on the 180 sampled records: Not run → can be run (descriptively).**
Rules/severity on all 2,318: Not run → can be run.

## 9. Evaluation scripts and metrics
`experiments/metrics.py` (classification metrics, bootstrap, design-weighted estimates), `compare.py` (exact
McNemar, weighted paired tests), `analysis/evaluation.py` (gold pipeline, needs human labels → Blocked),
`scripts/experiments/run_final_eval.sh` (Blocked). Reusable for the synthetic benchmark: Complete.

## 10. Plots, tables, reports
No plots existed. Reports: `docs/PILOT_REPORT.md`, `EVIDENCE_REVIEW.md`, `SEMANTIC_CHANGE_AUDIT.md`,
`RESEARCH_QUALITY_AUDIT.md`, the freeze document. No final results report existed.

## Executable without human annotation (all run in this package)

1. Synthetic benchmark, end-to-end (oasdiff → rules / severity / LLM v3), 23 cases: accuracy, P/R/F1, confusion, coverage, McNemar.
2. Synthetic benchmark, per-record pipeline (Sriya's records): rules, LLM v3, documented oasdiff level.
3. Prompt development validation tables (existing A1/A2 runs; no reruns).
4. Pilot: rules + severity on all 2,318 contract changes.
5. Pilot: LLM v3 on the 210 sampled records (30 reused from A2 + 180 new), descriptive and agreement analysis.
6. Error analysis (synthetic) and disagreement analysis (pilot, not errors).

## Not run (with reason)
- Final gold-label evaluation, P1–P4 primary comparisons, hybrid and no-evidence ablation **against gold**: blocked by
  the absence of human labels.
- LLM compatibility classifier, hybrid and ablation **on the synthetic benchmark**: executable but outside the
  requested scope (rules, severity, LLM impact v3). Command for later:
  `python code/run_predictor.py` does not support them; use the experiment runner with a labeled synthetic split.
- LLM v3 on all 2,318 pilot changes (≈ 2,300 calls, ≈ $25): not needed for descriptive estimates (the weighted
  sample covers the population).

## Update after the evaluation (2026-11-28)
All six "executable without human annotation" items are **Complete**. The pilot LLM sample was completed in two
sessions: 190 outputs first (30 reused dev + 160 new), then the 20 records that hit HTTP 429 "no credits remaining"
(16 Xero, 4 Twilio). One immediate retry run also hit 429 and is kept as
`runs/pilot-eval_unlabeled-llm_impact_v3-ratelimit-retry-20261128T200446Z`. The 20 were completed after credit was
added (`runs/pilot-eval_unlabeled-llm_impact_v3-completion-20261128T203152Z`). Final: **210/210** records with an LLM
call: 203 accepted, 7 rejected, 0 refused, 0 errors. Items depending on human gold remain **Blocked**.
