#!/usr/bin/env bash
# Free Workstream 3 run on a local model (Ollama). Builds the 16k-context model once, then runs the experiment.
#   bash scripts/experiments/run_agent_ollama.sh                 # main memory x feedback experiment
#   CONFIG=experiments/configs/agent/offline.yaml bash scripts/experiments/run_agent_ollama.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -x .venv/bin/python ]; then PY="${PYTHON:-.venv/bin/python}"; else PY="${PYTHON:-.venv/Scripts/python}"; fi
OLLAMA="${OLLAMA:-ollama}"
CONFIG="${CONFIG:-experiments/configs/agent/ollama_benchmark.yaml}"
"$OLLAMA" list | grep -q '^qwen2.5-14b-16k' || "$OLLAMA" create qwen2.5-14b-16k -f experiments/configs/agent/ollama/Modelfile
export PYTHONPATH=src PYTHONUTF8=1 PYTHONUNBUFFERED=1   # live progress in logs
export OPENAI_BASE_URL=http://127.0.0.1:11434/v1 OPENAI_API_KEY=ollama   # local server; no real key exists
"$PY" -m api_sentinel.agent run "$CONFIG" "$@"
