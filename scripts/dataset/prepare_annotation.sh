#!/usr/bin/env bash
# Annotation preparation for the real-world pilot. Offline, and READ-ONLY on data/real/pilot/v0.1 (except audit/).
#
#   bash scripts/dataset/prepare_annotation.sh           # verify checksums, then the audit selection and the sample
#   bash scripts/dataset/prepare_annotation.sh --force   # replace outputs after a deliberate config/code change
#
# Same pilot data + annotations/pilot_v0.1/sampling_config.yaml + seed => byte-identical outputs.
set -euo pipefail
cd "$(dirname "$0")/../.."
PY="${PYTHON:-.venv/bin/python}"
ROOT=data/real/pilot/v0.1
case "$PWD" in
  "$HOME/Documents/"*|"$HOME/Desktop/"*|*"Mobile Documents"*)
    echo "WARNING: this repo is under an iCloud-synced folder ($PWD)." >&2
    echo "         iCloud can hide .pth files and create '… 2.json' conflict copies. Move the repo outside iCloud." >&2;;
esac
PYTHONPATH=src "$PY" -m api_sentinel.dataset verify --root "$ROOT"
PYTHONPATH=src "$PY" -m api_sentinel.dataset audit  --root "$ROOT" "$@"
PYTHONPATH=src "$PY" -m api_sentinel.dataset sample --root "$ROOT" "$@"
if [ -d "$ROOT/specs" ]; then
  # Resolved evidence needs the git-ignored spec cache (checksum-verified). Selection never depends on it.
  PYTHONPATH=src "$PY" -m api_sentinel.dataset evidence --root "$ROOT" "$@"
  PYTHONPATH=src "$PY" -m api_sentinel.dataset sample --root "$ROOT" "$@"   # merge resolved evidence
else
  echo "NOTE: spec cache absent; keeping the committed resolved_evidence.jsonl" >&2
fi
PYTHONPATH=src "$PY" -m api_sentinel.dataset check-sample
