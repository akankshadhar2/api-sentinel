"""Reproducible experiment runner.

Every run writes ``results/<experiment_id>/`` containing:

- ``config.yaml``        the fully resolved config (defaults filled in); re-runnable as-is
- ``metadata.json``      provenance: dataset hash, seed, model, prompt, git commit, timing, usage
- ``predictions.jsonl``  one line per evaluated example
- ``metrics.json``       precision / recall / F1, confusion matrix, bootstrap CIs
- ``error_analysis.csv`` one row per misclassified example

See docs/reproducibility.md.
"""

from .config import ConfigError, load_config
from .runner import ExperimentError, run_experiment

__all__ = ["ConfigError", "ExperimentError", "load_config", "run_experiment"]
