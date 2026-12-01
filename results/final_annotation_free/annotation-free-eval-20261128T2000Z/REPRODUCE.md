# Reproduce the annotation-free evaluation

From the repository root, at commit `13319e1` or later with unchanged frozen components. Requires the git-ignored
pilot spec cache (`data/real/pilot/v0.1/specs/`), oasdiff 1.39.0, and `OPENAI_API_KEY` in `.env` with credit for live
steps. Use `.venv/bin/python` (the venv's activate script points at an old path). Every command writes a NEW
timestamped run directory; nothing is overwritten. Set `E=results/final_annotation_free/annotation-free-eval-20261128T2000Z`.

```bash
export PYTHONPATH=src E=results/final_annotation_free/annotation-free-eval-20261128T2000Z
# 0. inputs: Sriya's benchmark snapshot (already in $E/inputs)
git archive ad731f7 benchmark/v0.1 data/synthetic/v0.1 | tar -x -C $E/inputs

# 1. offline (free): rules + severity on the pilot sample, rules on synthetic records, rules + severity on all 2,318
for s in dev eval_unlabeled; do for m in rules_v1 severity_semantic; do
  .venv/bin/python $E/code/run_predictor.py --config $E/configs/$m.yaml --records data/analysis/pilot_v0.1/$s.jsonl --name pilot-$s-$m; done; done
.venv/bin/python $E/code/run_predictor.py --config $E/configs/rules_v1.yaml --records $E/inputs/data/synthetic/v0.1/records.jsonl --name synthetic-records-rules_v1
.venv/bin/python $E/code/pilot_population.py

# 2. live (PAID, gpt-4.1-2025-04-14, prompt v3): ~23 + ~27 + 180 calls
.venv/bin/python $E/code/run_predictor.py --config $E/configs/llm_impact_v3_gpt41.yaml --records $E/inputs/data/synthetic/v0.1/records.jsonl --name synthetic-records-llm_impact_v3
R=$E/runs/synthetic-e2e-analyze-v3-$(date -u +%Y%m%dT%H%M%SZ); mkdir $R
for d in $E/inputs/benchmark/v0.1/cases/*/; do c=$(basename $d)
  .venv/bin/python -m api_sentinel.analysis analyze $d/v1.json $d/v2.json --pair-id $c --llm impact --provider openai \
    --model gpt-4.1-2025-04-14 --prompt-version v3 --out $R/$c; done
.venv/bin/python $E/code/run_predictor.py --config $E/configs/llm_impact_v3_gpt41.yaml --records data/analysis/pilot_v0.1/eval_unlabeled.jsonl --name pilot-eval_unlabeled-llm_impact_v3

# 2b. Completion of the 20 records that got HTTP 429 "no credits remaining" in the main run (DONE 2026-11-28,
#     run pilot-eval_unlabeled-llm_impact_v3-completion-20261128T203152Z: 20 calls, 19 accepted, 1 rejected,
#     57,451 input / 11,805 output tokens). evaluate.py merges it automatically, replacing exactly the 20 rate_limit rows
#     (it aborts on duplicates or any mismatch).
.venv/bin/python $E/code/run_predictor.py --config $E/configs/llm_impact_v3_gpt41.yaml --records $E/records/rate_limit_retry_input.jsonl --name pilot-eval_unlabeled-llm_impact_v3-completion

# 3. tables, metrics, records (deterministic) and figures (needs matplotlib, e.g. a separate venv)
.venv/bin/python $E/code/evaluate.py
.venv/bin/python $E/code/case_studies.py
<python-with-matplotlib> $E/code/plots.py
```

Note: `evaluate.py` expects exactly one run per pattern; if you re-run step 1/2, point it at the new runs (or use a new
experiment directory). The 30 dev LLM outputs are reused from
`results/change_analysis_dev_openai/change-analysis-llm-impact-dev-openai-v3-20261128T011529Z-046d2c0e` (A2, same
prompt, model and settings).

The pre-completion (190/210) evaluation state is preserved, unmodified, in `partial_190/` (with the evaluate.py it was produced by).

## Secondary synthetic evaluation: dataset-correction rerun (Sriya `02b4beb`)

Same frozen rules-v1, prompt v3 and model; only the input records changed (4 of 23; labels and specs unchanged).
The original secondary runs and tables are kept unchanged.

```bash
git archive 02b4beb data/synthetic/v0.1 | tar -x -C $E/inputs_02b4beb            # snapshot (already present)
R=$E/inputs_02b4beb/data/synthetic/v0.1/records.jsonl
.venv/bin/python $E/code/run_predictor.py --config $E/configs/rules_v1.yaml --records $R --name synthetic-records-02b4beb-rules_v1
.venv/bin/python $E/code/run_predictor.py --config $E/configs/llm_impact_v3_gpt41.yaml --records $R --name synthetic-records-02b4beb-llm_impact_v3   # PAID, 23 calls
.venv/bin/python $E/code/secondary_rerun.py     # tables/synthetic_secondary_02b4beb_*.csv, secondary_rerun_02b4beb_metrics.json
```
