"""Run, reproduce, and re-score experiments.

``run_experiment``  config -> results/<experiment_id>/ (the five artifacts)
``reproduce``       re-run a saved results dir's config.yaml after checking that the
                    dataset and prompt are byte-identical, then compare metrics
``rescore``         recompute metrics from a saved predictions.jsonl (no model calls) and
                    check that they match metrics.json exactly

Run status in metadata.json: ``running`` -> ``completed`` | ``failed`` (exception) |
``stopped`` (``experiment.max_consecutive_errors`` reached). Only ``completed`` runs get
metrics.json and error_analysis.csv, and only they are accepted by reproduce/rescore.
"""

from __future__ import annotations

import json
import math
import random
import re
import time
from pathlib import Path
from typing import Any, Callable

from .config import config_hash, dump_config, load_config
from .dataset import DatasetError, dataset_path, load_dataset
from .error_analysis import write_error_analysis
from .llm import LLMFatalError
from .metrics import WeightError, compute_metrics, headline, validate_weights
from .predictors import COUNTED_ERROR_KINDS, make_predictor
from .prompts import PromptError, load_prompt
from .provenance import (
    environment_info, git_info, iso, load_dotenv, project_root, redact, sha256_file, utc_now,
)

ARTIFACTS = ("config.yaml", "metadata.json", "predictions.jsonl", "metrics.json", "error_analysis.csv")
# Record fields copied into each prediction row for error analysis.
CONTEXT_FIELDS = ("pair_id", "change_type", "direction", "operation", "rule_id")
# Copied only when present (analysis records); not part of the shared change-record schema.
OPTIONAL_CONTEXT_FIELDS = ("api_identity",)

Log = Callable[[str], None]


class ExperimentError(RuntimeError):
    pass


class ExperimentStopped(ExperimentError):
    """The run hit ``experiment.max_consecutive_errors``. Partial predictions were kept; no metrics."""

    def __init__(self, message: str, out_dir: Path, termination: dict[str, Any]):
        super().__init__(message)
        self.out_dir = out_dir
        self.termination = termination


def _write_json(path: Path, obj: Any) -> None:
    path.write_text(redact(json.dumps(obj, indent=2, default=str)) + "\n")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48] or "experiment"


def _percentile(sorted_values: list[float], q: float) -> float:
    if not sorted_values:
        return 0.0
    k = max(0, min(len(sorted_values) - 1, math.ceil(q * len(sorted_values)) - 1))  # nearest-rank
    return sorted_values[k]


def summarize_usage(predictions: list[dict[str, Any]]) -> dict[str, Any]:
    latencies = sorted(p["latency_s"] for p in predictions)
    usages = [p["usage"] for p in predictions if p.get("usage")]

    def total(key: str) -> int | None:
        vals = [u.get(key) for u in usages if u.get(key) is not None]
        return sum(vals) if vals else None

    return {
        "n_examples": len(predictions),
        "n_model_calls": len(usages),
        "n_errors": sum(1 for p in predictions if p.get("error")),
        "n_fallbacks": sum(1 for u in usages if u.get("fallback_used")),
        "response_models": sorted({u["model"] for u in usages if u.get("model")}),
        "tokens": {
            "input": total("input_tokens"),
            "output": total("output_tokens"),
            "cache_read_input": total("cache_read_input_tokens"),
            "cache_creation_input": total("cache_creation_input_tokens"),
        },
        "latency_s": {
            "total": sum(latencies),
            "mean": sum(latencies) / len(latencies) if latencies else 0.0,
            "p50": _percentile(latencies, 0.50),
            "p95": _percentile(latencies, 0.95),
            "max": latencies[-1] if latencies else 0.0,
            "note": "per-example wall-clock time of predict(), including SDK retries",
        },
    }


def run_experiment(
    cfg: dict,
    root: Path | None = None,
    *,
    reproduced_from: str | None = None,
    require_clean: bool = False,
    log: Log = print,
) -> Path:
    root = Path(root) if root else project_root()
    load_dotenv(root)
    seed = cfg["experiment"]["seed"]
    random.seed(seed)

    results_dir_name = cfg["output"]["results_dir"]
    git = git_info(root, results_dir_name)
    if git["available"] and git["dirty"]:
        msg = f"Working tree has uncommitted changes: {git['dirty_files'][:5]}"
        if require_clean:
            raise ExperimentError(msg + " (--require-clean is set)")
        log(f"WARNING: {msg}. The recorded commit will not exactly match the code that ran.")
    elif not git["available"]:
        log("WARNING: not a git repository; no commit hash will be recorded.")

    labels = cfg["method"]["labels"]
    try:
        dataset = load_dataset(cfg["dataset"], root, labels, seed)
    except DatasetError as exc:
        raise ExperimentError(str(exc)) from None
    check_stage(cfg, dataset.records, git)
    wcfg = cfg["evaluation"].get("weights")
    if wcfg:
        try:
            validate_weights(dataset.records, wcfg)
        except WeightError as exc:
            raise ExperimentError(str(exc)) from None
    try:
        predictor = make_predictor(cfg, seed)
    except (DatasetError, PromptError, LLMFatalError, ValueError) as exc:
        raise ExperimentError(str(exc)) from None

    started = utc_now()
    chash = config_hash(cfg)
    exp_id = f"{_slug(cfg['experiment']['name'])}-{started:%Y%m%dT%H%M%SZ}-{chash[:8]}"
    out_dir = root / results_dir_name / exp_id
    suffix = 1
    while out_dir.exists():
        suffix += 1
        out_dir = root / results_dir_name / f"{exp_id}-{suffix}"
    exp_id = out_dir.name
    out_dir.mkdir(parents=True)

    dump_config(cfg, out_dir / "config.yaml")
    model_cfg = cfg.get("model")
    metadata: dict[str, Any] = {
        "experiment_id": exp_id,
        "name": cfg["experiment"]["name"],
        "description": cfg["experiment"]["description"],
        "status": "running",
        "reproduced_from": reproduced_from,
        "config_sha256": chash,
        "seed": seed,
        "dataset": dataset.describe(root),
        "method": predictor.describe(),
        "model": None if model_cfg is None else {
            "provider": model_cfg["provider"],
            "requested_model": model_cfg["name"],
            "response_models": None,  # filled in at the end, from what the API actually reported
            "settings": {k: v for k, v in model_cfg.items() if k not in ("provider", "name")},
        },
        "prompt": predictor.prompt.describe() if hasattr(predictor, "prompt") else None,
        "git": git,
        "environment": environment_info(),
        "timing": {"started_at": iso(started), "completed_at": None, "duration_s": None},
        "usage": None,
        "metrics": None,
        "error": None,
        "termination": None,  # set only when the run stops early (status "stopped")
    }
    _write_json(out_dir / "metadata.json", metadata)
    log(f"Experiment {exp_id}: {len(dataset.records)} examples -> {out_dir}")

    predictions: list[dict[str, Any]] = []
    max_errors = cfg["experiment"]["max_consecutive_errors"]
    consecutive: list[dict[str, Any]] = []  # the current run of counted errors
    termination: dict[str, Any] | None = None
    try:
        with open(out_dir / "predictions.jsonl", "w") as fh:
            for i, record in enumerate(dataset.records, 1):
                t0 = time.perf_counter()
                result = predictor.predict(record)
                latency = time.perf_counter() - t0
                labeled = cfg["dataset"]["labeled"]
                row = {
                    "change_id": record["change_id"],
                    "gold_label": record["gold_label"] if labeled else None,
                    "predicted_label": result.get("predicted_label"),
                    # None on unlabeled (inference-only) runs: nothing to compare against
                    "correct": (result.get("predicted_label") == record["gold_label"]) if labeled else None,
                    "confidence": result.get("confidence"),
                    "rationale": result.get("rationale"),
                    "error": result.get("error"),
                    "error_kind": result.get("error_kind"),
                    **{k: record.get(k) for k in CONTEXT_FIELDS},
                    **{k: record[k] for k in OPTIONAL_CONTEXT_FIELDS if k in record},
                    "latency_s": latency,
                    "usage": result.get("usage"),
                    "raw_output": result.get("raw_output"),
                    # Method-specific structured output (rule fired, evidence references, validation errors,
                    # prompt fingerprints). None for the original baselines.
                    "details": result.get("details"),
                }
                if wcfg:  # kept in predictions.jsonl so `rescore` can recompute the weighted metrics
                    row["sampling"] = {"weight": record.get(wcfg["field"]), "stratum": record.get(wcfg["stratum_field"]),
                                       "N": record.get(wcfg["population_field"]), "n": record.get(wcfg["sample_field"]),
                                       "sampling_stratum": record.get("stratum"),
                                       "sample_set": record.get("sample_set")}
                fh.write(redact(json.dumps(row, default=str)) + "\n")
                fh.flush()
                predictions.append(row)
                if i % 25 == 0 or i == len(dataset.records):
                    log(f"  {i}/{len(dataset.records)} done")

                if row["predicted_label"] is not None:
                    consecutive = []  # a valid response resets the streak
                elif row["error_kind"] in COUNTED_ERROR_KINDS:
                    consecutive.append(
                        {"change_id": row["change_id"], "error_kind": row["error_kind"], "error": row["error"]}
                    )
                if max_errors is not None and len(consecutive) >= max_errors:
                    termination = {
                        "reason": "max_consecutive_errors",
                        "max_consecutive_errors": max_errors,
                        "consecutive_errors": consecutive,
                        "examples_processed": len(predictions),
                        "examples_total": len(dataset.records),
                        "stopped_after_change_id": row["change_id"],
                    }
                    log(f"STOPPING: {max_errors} consecutive errors (last: {row['error_kind']}: {row['error']})")
                    break
    except (LLMFatalError, KeyboardInterrupt, Exception) as exc:  # noqa: BLE001 - record any failure, then re-raise
        failed = utc_now()
        metadata.update(
            status="failed",
            error=f"{exc.__class__.__name__}: {exc}",
            usage=summarize_usage(predictions),
            timing={**metadata["timing"], "completed_at": iso(failed),
                    "duration_s": (failed - started).total_seconds()},
        )
        _write_json(out_dir / "metadata.json", metadata)
        if isinstance(exc, KeyboardInterrupt):
            raise
        raise ExperimentError(f"Experiment failed after {len(predictions)} examples: {exc}") from exc

    if termination is not None:
        # Partial run: keep predictions.jsonl, but write no metrics.json / error_analysis.csv so that
        # partial numbers cannot be reported as results. reproduce/rescore reject this status.
        stopped = utc_now()
        usage = summarize_usage(predictions)
        if metadata["model"] is not None:
            metadata["model"]["response_models"] = usage["response_models"]
        metadata.update(
            status="stopped",
            termination=termination,
            usage=usage,
            timing={**metadata["timing"], "completed_at": iso(stopped),
                    "duration_s": (stopped - started).total_seconds()},
        )
        _write_json(out_dir / "metadata.json", metadata)
        raise ExperimentStopped(
            f"Experiment stopped after {termination['examples_processed']}/{termination['examples_total']} "
            f"examples: {termination['max_consecutive_errors']} consecutive errors "
            f"(last: {consecutive[-1]['error']}). Partial predictions kept in {out_dir}; "
            "the run is marked 'stopped' and has no metrics.",
            out_dir,
            termination,
        )

    metrics = compute_metrics(predictions, cfg)
    _write_json(out_dir / "metrics.json", metrics)
    write_error_analysis(predictions, cfg["method"]["positive_label"], out_dir / "error_analysis.csv")

    completed = utc_now()
    usage = summarize_usage(predictions)
    if metadata["model"] is not None:
        metadata["model"]["response_models"] = usage["response_models"]
    metadata.update(
        status="completed",
        usage=usage,
        metrics=headline(metrics),
        timing={**metadata["timing"], "completed_at": iso(completed),
                "duration_s": (completed - started).total_seconds()},
    )
    _write_json(out_dir / "metadata.json", metadata)
    if usage["n_fallbacks"]:
        log(f"NOTE: {usage['n_fallbacks']} request(s) were answered by a fallback model; see metadata.usage.")
    return out_dir


def check_stage(cfg: dict, records: list[dict[str, Any]], git: dict[str, Any]) -> None:
    """Keep exploratory development runs away from held-out evaluation records, and make final runs provenance-clean."""
    stage = cfg["experiment"]["stage"]
    heldout = sum(1 for r in records if r.get("split_role") == "eval_heldout")
    if heldout and stage != "final_evaluation":
        raise ExperimentError(
            f"{heldout} record(s) are held-out evaluation records (split_role=eval_heldout). They can only be run "
            "with experiment.stage=final_evaluation, after the methodology is frozen (docs/EXPERIMENT_METHODOLOGY.md)."
        )
    if stage == "final_evaluation":
        if not git["available"] or git["dirty"]:
            raise ExperimentError(
                "experiment.stage=final_evaluation requires a git repository with no uncommitted changes, so the "
                "recorded commit identifies the exact code, rules and prompts that ran. Commit first."
            )
        if heldout != len(records):
            raise ExperimentError("final_evaluation runs must use only held-out evaluation records")


def _read_results(results_dir: Path) -> tuple[dict, dict]:
    meta_path = results_dir / "metadata.json"
    if not meta_path.is_file():
        raise ExperimentError(f"{results_dir} has no metadata.json; is it an experiment results directory?")
    meta = json.loads(meta_path.read_text())
    status = meta.get("status")
    if status != "completed":
        detail = ""
        if status == "stopped" and meta.get("termination"):
            t = meta["termination"]
            detail = (f" (stopped after {t['examples_processed']}/{t['examples_total']} examples: "
                      f"{t['reason']})")
        elif status == "failed" and meta.get("error"):
            detail = f" ({meta['error']})"
        raise ExperimentError(
            f"{results_dir} has status {status!r}, not 'completed'{detail}. Incomplete runs have no "
            "metrics and cannot be reproduced or re-scored; re-run the config instead."
        )
    missing = [a for a in ARTIFACTS if not (results_dir / a).is_file()]
    if missing:
        raise ExperimentError(f"{results_dir} is missing {missing}")
    return load_config(results_dir / "config.yaml"), meta


def check_inputs(cfg: dict, meta: dict, root: Path) -> tuple[list[str], list[str]]:
    """Compare the inputs available now against the ones the original run recorded.

    Returns (mismatches, warnings). Mismatches change the input data or prompt; warnings
    don't by themselves invalidate a reproduction.
    """
    mismatches, warnings = [], []

    path = dataset_path(cfg["dataset"], root)
    if not path.is_file():
        mismatches.append(f"dataset file missing: {path}")
    elif sha256_file(path) != meta["dataset"]["sha256"]:
        mismatches.append(f"dataset changed: sha256 of {path} differs from the original run")

    if meta.get("prompt"):
        try:
            prompt = load_prompt(meta["prompt"]["template"], meta["prompt"]["version"])
            if prompt.sha256 != meta["prompt"]["sha256"]:
                mismatches.append(
                    f"prompt {prompt.name}/{prompt.version} was edited after the original run "
                    "(sha256 differs); restore it or create a new version"
                )
        except PromptError as exc:
            mismatches.append(str(exc))

    current = git_info(root, cfg["output"]["results_dir"])
    orig_commit = (meta.get("git") or {}).get("commit")
    if orig_commit and current["commit"] != orig_commit:
        warnings.append(
            f"code is at commit {str(current['commit'])[:12]}, original ran at {orig_commit[:12]}. "
            f"For an exact code match: git checkout {orig_commit[:12]}"
        )
    if (meta.get("git") or {}).get("dirty"):
        warnings.append("the original run had uncommitted changes, so its code cannot be recovered exactly")
    if meta.get("model") and meta["model"]["provider"] in ("anthropic", "openai"):
        warnings.append(
            "LLM outputs are not deterministic (the API offers no seed and current models accept "
            "no temperature), so expect small differences in predictions and metrics"
        )
    return mismatches, warnings


def compare_runs(orig_dir: Path, new_dir: Path) -> dict[str, Any]:
    def preds(d: Path) -> dict[str, Any]:
        with open(d / "predictions.jsonl") as fh:
            return {r["change_id"]: r["predicted_label"] for r in map(json.loads, fh)}

    o_metrics = headline(json.loads((orig_dir / "metrics.json").read_text()))
    n_metrics = headline(json.loads((new_dir / "metrics.json").read_text()))
    o_preds, n_preds = preds(orig_dir), preds(new_dir)
    shared = o_preds.keys() & n_preds.keys()
    agree = sum(1 for k in shared if o_preds[k] == n_preds[k])
    return {
        "original_experiment": orig_dir.name,
        "metric_deltas": {k: n_metrics[k] - o_metrics[k] for k in o_metrics},
        "original_metrics": o_metrics,
        "reproduced_metrics": n_metrics,
        "prediction_agreement": agree / len(shared) if shared else None,
        "n_compared": len(shared),
        "identical": o_metrics == n_metrics and agree == len(shared) == len(o_preds),
    }


def reproduce(
    results_dir: str | Path,
    root: Path | None = None,
    *,
    allow_mismatch: bool = False,
    log: Log = print,
) -> tuple[Path, dict[str, Any]]:
    root = Path(root) if root else project_root()
    orig_dir = Path(results_dir)
    cfg, meta = _read_results(orig_dir)

    mismatches, warnings = check_inputs(cfg, meta, root)
    for w in warnings:
        log(f"WARNING: {w}")
    if mismatches:
        text = "; ".join(mismatches)
        if not allow_mismatch:
            raise ExperimentError(f"Inputs differ from the original run: {text}. Use --allow-mismatch to run anyway.")
        log(f"WARNING (--allow-mismatch): {text}")

    new_dir = run_experiment(cfg, root, reproduced_from=meta["experiment_id"], log=log)
    comparison = {**compare_runs(orig_dir, new_dir), "input_mismatches": mismatches, "warnings": warnings}

    new_meta = json.loads((new_dir / "metadata.json").read_text())
    new_meta["reproduction"] = comparison
    _write_json(new_dir / "metadata.json", new_meta)
    return new_dir, comparison


def rescore(results_dir: str | Path) -> dict[str, Any]:
    """Recompute metrics from saved predictions and compare them to metrics.json. No model calls."""
    results_dir = Path(results_dir)
    cfg, _ = _read_results(results_dir)
    with open(results_dir / "predictions.jsonl") as fh:
        predictions = [json.loads(line) for line in fh if line.strip()]
    recomputed = json.loads(json.dumps(compute_metrics(predictions, cfg), default=str))
    saved = json.loads((results_dir / "metrics.json").read_text())
    return {"match": recomputed == saved, "recomputed": headline(recomputed), "saved": headline(saved)}
