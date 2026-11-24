#!/usr/bin/env bash
# FINAL held-out evaluation. Run ONLY after: annotation + adjudication complete, `build-gold` reports "complete",
# rules/prompts/model/effort frozen, and everything committed (stage=final_evaluation refuses a dirty tree).
#
#   bash scripts/experiments/run_final_eval.sh            # offline approaches (severity, rules)
#   bash scripts/experiments/run_final_eval.sh --llm      # also the paid LLM approaches (needs .env)
#
# Each approach runs on the representative set (unweighted + design-weighted metrics) and, separately, on the
# targeted set (unweighted only). Results: results/change_analysis_final/. Comparisons: results/change_analysis_final/
set -euo pipefail
cd "$(dirname "$0")/../.."
PY="${PYTHON:-.venv/bin/python}"
export PYTHONPATH=src
GOLD=data/analysis/pilot_v0.1/gold
[ -f "$GOLD/eval_representative.jsonl" ] || { echo "No gold splits: run python -m api_sentinel.analysis build-gold" >&2; exit 1; }
APPROACHES=(severity rules)
[ "${1:-}" = "--llm" ] && APPROACHES+=(llm_compat llm_impact hybrid ablation)
REP=(); TGT=()
for a in "${APPROACHES[@]}"; do
  cfg="experiments/configs/change_analysis_${a}_eval.yaml"
  REP+=("$("$PY" -m api_sentinel.experiments run "$cfg" | grep '^Done:' | awk '{print $2}')")
  TGT+=("$("$PY" -m api_sentinel.experiments run "$cfg" \
      --set dataset.split=eval_targeted --set dataset.path=$GOLD/eval_targeted.jsonl \
      --set evaluation.weights=null --set experiment.name=change-analysis-${a}-eval-targeted \
      | grep '^Done:' | awk '{print $2}')")
done
"$PY" -m api_sentinel.experiments compare "${REP[@]}" --out results/change_analysis_final/comparison_representative.md
"$PY" -m api_sentinel.experiments compare "${TGT[@]}" --out results/change_analysis_final/comparison_targeted.md
