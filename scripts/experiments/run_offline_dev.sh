#!/usr/bin/env bash
# Offline DEVELOPMENT suite: every approach on the 30-record dev subset, no API key, no cost, then a comparison.
# Dev records are never evaluation data; runs are unlabeled, so NO accuracy/precision/recall/F1 is computed.
# The LLM-based runs use the deterministic fake provider: they check the pipeline only and are NOT results.
#
#   bash scripts/experiments/run_offline_dev.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
PY="${PYTHON:-.venv/bin/python}"
export PYTHONPATH=src
DIRS=()
for cfg in change_analysis_severity_dev change_analysis_rules_dev change_analysis_llm_compat_offline \
           change_analysis_llm_impact_offline change_analysis_hybrid_offline change_analysis_ablation_offline; do
  out=$("$PY" -m api_sentinel.experiments run "experiments/configs/$cfg.yaml" 2>/dev/null | grep '^Done:' | awk '{print $2}')
  echo "$cfg -> $out"
  DIRS+=("$out")
done
"$PY" -m api_sentinel.experiments compare "${DIRS[@]}" --out results/_scratch/comparisons/offline_dev.md
