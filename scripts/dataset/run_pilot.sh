#!/usr/bin/env bash
# Reproduce the real-world pilot dataset from its frozen selection (data/real/pilot/v0.1/selection.json).
#
#   bash scripts/dataset/run_pilot.sh            # collect + report (idempotent; refuses to overwrite changes)
#   bash scripts/dataset/run_pilot.sh --force    # replace outputs that differ (after a pipeline change)
#
# Requires: gh (authenticated), oasdiff 1.39.0, Node.js/npx, Python deps from requirements.txt.
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT=data/real/pilot/v0.1
PY="${PYTHON:-.venv/bin/python}"
case "$PWD" in
  "$HOME/Documents/"*|"$HOME/Desktop/"*|*"Mobile Documents"*)
    echo "WARNING: this repo is under an iCloud-synced folder ($PWD)." >&2
    echo "         iCloud can hide .pth files and create '… 2.json' conflict copies. Move the repo outside iCloud first." >&2;;
esac
# PYTHONPATH=src: works even when the venv's editable-install .pth is hidden (iCloud; see docs/reproducibility.md)
PYTHONPATH=src "$PY" -m api_sentinel.dataset collect --root "$ROOT" "$@"
PYTHONPATH=src "$PY" -m api_sentinel.dataset report --root "$ROOT" "$@"
