#!/usr/bin/env bash
# Workstream 3 experiments: does retrieval memory and execution feedback improve LLM-based API analysis and
# regression-test generation? Same model (gpt-4.1-2025-04-14, temperature 0) and prompts as Workstreams 1 and 2.
# PAID (OpenAI, roughly $5-10 in total). Requires OPENAI_API_KEY in .env. Every request is recorded to a cassette
# under results/agent/cassettes/, so each run can be replayed offline for free afterwards (see docs/AGENT_MEMORY.md).
#
#   bash scripts/experiments/run_agent.sh                 # everything
#   STEPS="retrieval benchmark" bash scripts/experiments/run_agent.sh
#
# Steps
#   retrieval    retrieval quality, k = 1/3/5, pair and path exclusion (free)
#   benchmark    memory x feedback, 4 conditions, controlled benchmark (main experiment)
#   end_to_end   Workstream 1 hand-off -> Workstream 2 generation (+impact) -> execution; baseline vs memory+feedback
#   impact       Workstream 1 impact classification with vs without retrieved precedents
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -x .venv/bin/python ]; then PY="${PYTHON:-.venv/bin/python}"; else PY="${PYTHON:-.venv/Scripts/python}"; fi
export PYTHONPATH=src PYTHONUTF8=1
STEPS="${STEPS:-retrieval benchmark end_to_end impact}"
M="$PY -m api_sentinel.agent"

for step in $STEPS; do
  case "$step" in
    retrieval)
      for ex in pair path; do for k in 1 3 5; do
        $M retrieval-eval --k "$k" --exclusion "$ex" --out "results/agent/retrieval/retrieval_${ex}_k${k}.json"
      done; done ;;
    benchmark)  $M run experiments/configs/agent/gpt41_benchmark.yaml ;;
    end_to_end) $M run experiments/configs/agent/gpt41_end_to_end.yaml ;;
    impact)     $M impact-memory experiments/configs/agent/gpt41_impact_memory.yaml ;;
    *) echo "unknown step: $step" >&2; exit 2 ;;
  esac
done
echo "Done. Compare with: $M show results/agent/<run>"
