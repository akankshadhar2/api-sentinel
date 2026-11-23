"""Evaluation metrics: per-class and macro precision/recall/F1, a binary view for the
positive label, a confusion matrix, seeded bootstrap confidence intervals, and error
breakdowns.

Abstentions (``predicted_label is None``: API error, refusal, unparseable output) count
as wrong. They lower the gold class's recall but add no false positive to any class.
"""

from __future__ import annotations

import random
from collections import defaultdict
from typing import Any, Sequence

ABSTAIN = "__ABSTAIN__"


def _safe_div(a: float, b: float) -> float:
    return a / b if b else 0.0


def _prf(tp: int, fp: int, fn: int) -> dict[str, float]:
    p, r = _safe_div(tp, tp + fp), _safe_div(tp, tp + fn)
    return {"precision": p, "recall": r, "f1": _safe_div(2 * p * r, p + r)}


def classification_metrics(
    gold: Sequence[str], pred: Sequence[str | None], labels: list[str], positive_label: str
) -> dict[str, Any]:
    n = len(gold)
    pred = [p if p is not None else ABSTAIN for p in pred]
    per_class = {}
    for label in labels:
        tp = sum(1 for g, p in zip(gold, pred) if g == label and p == label)
        fp = sum(1 for g, p in zip(gold, pred) if g != label and p == label)
        fn = sum(1 for g, p in zip(gold, pred) if g == label and p != label)
        per_class[label] = {**_prf(tp, fp, fn), "support": sum(1 for g in gold if g == label)}

    macro = {k: _safe_div(sum(c[k] for c in per_class.values()), len(labels)) for k in ("precision", "recall", "f1")}
    gold_bin = [g == positive_label for g in gold]
    pred_bin = [p == positive_label for p in pred]
    tp = sum(1 for g, p in zip(gold_bin, pred_bin) if g and p)
    fp = sum(1 for g, p in zip(gold_bin, pred_bin) if not g and p)
    fn = sum(1 for g, p in zip(gold_bin, pred_bin) if g and not p)

    cm_cols = labels + [ABSTAIN]
    matrix = [[sum(1 for g, p in zip(gold, pred) if g == gl and p == pl) for pl in cm_cols] for gl in labels]

    return {
        "n": n,
        "n_abstained": sum(1 for p in pred if p == ABSTAIN),
        "accuracy": _safe_div(sum(1 for g, p in zip(gold, pred) if g == p), n),
        "macro": macro,
        "per_class": per_class,
        "binary": {"positive_label": positive_label, **_prf(tp, fp, fn), "tp": tp, "fp": fp, "fn": fn},
        "confusion_matrix": {"rows_gold": labels, "cols_predicted": cm_cols, "matrix": matrix},
    }


def bootstrap_ci(
    gold: Sequence[str],
    pred: Sequence[str | None],
    labels: list[str],
    positive_label: str,
    n_samples: int,
    confidence: float,
    seed: int,
) -> dict[str, Any]:
    """Percentile bootstrap over examples. Deterministic for a given seed."""
    if n_samples == 0 or not gold:
        return {"n_samples": n_samples, "confidence": confidence, "seed": seed, "intervals": {}}
    rng = random.Random(seed)
    n = len(gold)
    stats: dict[str, list[float]] = defaultdict(list)
    for _ in range(n_samples):
        idx = [rng.randrange(n) for _ in range(n)]
        m = classification_metrics([gold[i] for i in idx], [pred[i] for i in idx], labels, positive_label)
        stats["accuracy"].append(m["accuracy"])
        stats["macro_f1"].append(m["macro"]["f1"])
        stats["binary_f1"].append(m["binary"]["f1"])
        stats["binary_precision"].append(m["binary"]["precision"])
        stats["binary_recall"].append(m["binary"]["recall"])
    alpha = (1 - confidence) / 2
    intervals = {}
    for key, values in stats.items():
        values.sort()
        lo = values[int(alpha * (n_samples - 1))]
        hi = values[int((1 - alpha) * (n_samples - 1))]
        intervals[key] = [lo, hi]
    return {"n_samples": n_samples, "confidence": confidence, "seed": seed, "intervals": intervals}


def error_breakdown(predictions: list[dict[str, Any]], field: str) -> dict[str, dict[str, Any]]:
    groups: dict[str, list[bool]] = defaultdict(list)
    for p in predictions:
        groups[str(p.get(field))].append(bool(p["correct"]))
    return {
        key: {"n": len(v), "n_errors": v.count(False), "error_rate": _safe_div(v.count(False), len(v))}
        for key, v in sorted(groups.items())
    }


def describe_unlabeled(predictions: list[dict[str, Any]]) -> dict[str, Any]:
    """Inference-only run: descriptive counts only. Deliberately no accuracy/precision/recall/F1."""
    dist: dict[str, int] = defaultdict(int)
    errors: dict[str, int] = defaultdict(int)
    for p in predictions:
        dist[p["predicted_label"] or ABSTAIN] += 1
        if p.get("error_kind"):
            errors[p["error_kind"]] += 1
    return {
        "evaluated": False,
        "reason": "dataset.labeled is false: no gold labels, so no accuracy, precision, recall or F1",
        "n": len(predictions),
        "n_abstained": sum(1 for p in predictions if p["predicted_label"] is None),
        "prediction_distribution": dict(sorted(dist.items())),
        "errors_by_kind": dict(sorted(errors.items())),
    }


def compute_metrics(predictions: list[dict[str, Any]], cfg: dict) -> dict[str, Any]:
    if not cfg["dataset"].get("labeled", True):
        return describe_unlabeled(predictions)
    labels, positive = cfg["method"]["labels"], cfg["method"]["positive_label"]
    gold = [p["gold_label"] for p in predictions]
    pred = [p["predicted_label"] for p in predictions]
    ev = cfg["evaluation"]
    return {
        **classification_metrics(gold, pred, labels, positive),
        "bootstrap": bootstrap_ci(
            gold, pred, labels, positive, ev["bootstrap_samples"], ev["confidence"], cfg["experiment"]["seed"]
        ),
        "breakdown": {
            "by_change_type": error_breakdown(predictions, "change_type"),
            "by_direction": error_breakdown(predictions, "direction"),
        },
    }


def headline(metrics: dict[str, Any]) -> dict[str, float]:
    """The handful of numbers compared across runs and printed in summaries."""
    if metrics.get("evaluated") is False:
        return {"n": metrics["n"], "n_abstained": metrics["n_abstained"]}
    return {
        "accuracy": metrics["accuracy"],
        "macro_f1": metrics["macro"]["f1"],
        "binary_precision": metrics["binary"]["precision"],
        "binary_recall": metrics["binary"]["recall"],
        "binary_f1": metrics["binary"]["f1"],
        "n_abstained": metrics["n_abstained"],
    }
