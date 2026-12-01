#!/usr/bin/env bash
# Workstream 2 experiment: how do context and prompting affect LLM-generated regression tests?
# Same model (gpt-4.1-2025-04-14, temperature 0), same prompt template (test_generation/v1), same benchmark
# (benchmark/v0.1); only the context strategy changes. PAID: about 23-46 requests per condition, plus 23 for the
# impact assessments. Requires OPENAI_API_KEY in .env.
#
#   bash scripts/experiments/run_test_generation.sh            # all conditions
#   CONDITIONS="minimal spec" bash scripts/experiments/run_test_generation.sh
#
# Conditions
#   reference      hand-written tests (human baseline, free)
#   minimal        change record only (no spec, no impact, no example)
#   spec           change + resolved V1/V2 operation definitions                   (default config)
#   spec_fewshot   spec + one worked example (different API and change type than the benchmark)
#   spec_impact    spec + Workstream 1 impact assessment (its own analyze run: impact_reasoning/v3, gpt-4.1;
#                  21/23 changes have an accepted impact, the rest run without one)
#   spec_norepair  spec without the validation-feedback repair attempt
set -euo pipefail
cd "$(dirname "$0")/../.."
PY="${PYTHON:-.venv/bin/python}"
export PYTHONPATH=src
CFG=experiments/configs/test_generation/gpt41.yaml
# spec_impact uses Workstream 1's own analyze run on the benchmark (oasdiff 1.39.0 + impact_reasoning/v3, gpt-4.1),
# re-keyed to benchmark change ids. Requires feature/akanksha-change-analysis to be merged into this branch.
WS1_RUN=results/final_annotation_free/annotation-free-eval-20261128T2000Z/runs/synthetic-e2e-analyze-v3-20261128T195708Z
IMPACTS="${IMPACTS:-results/test_generation/impacts/ws1-analyze-impact_reasoning-v3.jsonl}"
CONDITIONS="${CONDITIONS:-reference minimal spec spec_fewshot spec_impact spec_norepair}"

run() {  # run <condition> [--set ...]
  local name=$1; shift
  "$PY" -m api_sentinel.test_generation run "$CFG" --set "experiment.name=testgen-gpt41-$name" "$@" \
    | tee /dev/stderr | grep '^Results:' | awk '{print $2}'
}

DIRS=()
"$PY" -m api_sentinel.test_generation check-benchmark
for c in $CONDITIONS; do
  case $c in
    reference)     DIRS+=("$("$PY" -m api_sentinel.test_generation run \
                     experiments/configs/test_generation/reference.yaml | grep '^Results:' | awk '{print $2}')") ;;
    minimal)       DIRS+=("$(run minimal --set generation.include_spec=false)") ;;
    spec)          DIRS+=("$(run spec)") ;;
    spec_fewshot)  DIRS+=("$(run spec_fewshot --set generation.few_shot=true)") ;;
    spec_impact)
      if [ ! -f "$IMPACTS" ]; then
        if [ ! -d "$WS1_RUN" ]; then
          echo "spec_impact needs Workstream 1's analyze run ($WS1_RUN): merge feature/akanksha-change-analysis first" >&2
          exit 2
        fi
        "$PY" -m api_sentinel.test_generation import-handoff "$WS1_RUN" --out "$IMPACTS"
      fi
      DIRS+=("$(run spec_impact --set generation.include_impact=true --set impact.source=file \
                --set "impact.path=$IMPACTS")") ;;
    spec_norepair) DIRS+=("$(run spec_norepair --set generation.max_attempts=1)") ;;
    *) echo "unknown condition $c" >&2; exit 2 ;;
  esac
done
echo
"$PY" -m api_sentinel.test_generation show "${DIRS[@]}"
