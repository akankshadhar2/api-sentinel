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
#   spec_impact    spec + Workstream 1 impact assessment (impact_reasoning/v2 on the same model)
#   spec_norepair  spec without the validation-feedback repair attempt
set -euo pipefail
cd "$(dirname "$0")/../.."
PY="${PYTHON:-.venv/bin/python}"
export PYTHONPATH=src
CFG=experiments/configs/test_generation/gpt41.yaml
IMPACTS=results/test_generation/impacts/gpt41-impact_reasoning-v2.jsonl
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
        "$PY" -m api_sentinel.test_generation impacts "$CFG" --out "$IMPACTS"
      fi
      DIRS+=("$(run spec_impact --set generation.include_impact=true --set impact.source=file \
                --set "impact.path=$IMPACTS")") ;;
    spec_norepair) DIRS+=("$(run spec_norepair --set generation.max_attempts=1)") ;;
    *) echo "unknown condition $c" >&2; exit 2 ;;
  esac
done
echo
"$PY" -m api_sentinel.test_generation show "${DIRS[@]}"
