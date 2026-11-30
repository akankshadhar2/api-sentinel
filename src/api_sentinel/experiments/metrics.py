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
    out = {
        **classification_metrics(gold, pred, labels, positive),
        "bootstrap": bootstrap_ci(
            gold, pred, labels, positive, ev["bootstrap_samples"], ev["confidence"], cfg["experiment"]["seed"]
        ),
        "breakdown": {
            "by_change_type": error_breakdown(predictions, "change_type"),
            "by_direction": error_breakdown(predictions, "direction"),
        },
    }
    if ev.get("weights"):
        out["scope"] = ("Top-level metrics are UNWEIGHTED and describe the evaluated records (an API-balanced "
                        "sample). `weighted` holds design-weighted estimates for the sampling pool; "
                        "`per_api_unweighted` shows each API identity separately.")
        out["weighted"] = weighted_report(predictions, cfg)
        out["per_api_unweighted"] = per_api_unweighted(predictions, labels, positive)
    return out


def headline(metrics: dict[str, Any]) -> dict[str, float]:
    """The handful of numbers compared across runs and printed in summaries."""
    if metrics.get("evaluated") is False:
        return {"n": metrics["n"], "n_abstained": metrics["n_abstained"]}
    if "weighted" in metrics:
        w = metrics["weighted"]
        e = w["estimates"]
        return {**_unweighted_headline(metrics), "weighted_accuracy": w["accuracy"]["estimate"],
                "weighted_accuracy_se": w["accuracy"]["se"], "weighted_macro_f1": e["macro_f1"]["estimate"],
                "weighted_binary_precision": e["binary_precision"]["estimate"],
                "weighted_binary_recall": e["binary_recall"]["estimate"],
                "weighted_binary_f1": e["binary_f1"]["estimate"], "kish_n_eff": w["design"]["kish_n_eff"]}
    return _unweighted_headline(metrics)


def _unweighted_headline(metrics: dict[str, Any]) -> dict[str, float]:
    return {
        "accuracy": metrics["accuracy"],
        "macro_f1": metrics["macro"]["f1"],
        "binary_precision": metrics["binary"]["precision"],
        "binary_recall": metrics["binary"]["recall"],
        "binary_f1": metrics["binary"]["f1"],
        "n_abstained": metrics["n_abstained"],
    }


# =========================================================================== design-weighted evaluation (opt-in)
#
# Enabled by `evaluation.weights: {field, stratum_field, population_field, sample_field}`. Used for the API-balanced
# representative annotation sample (docs/SAMPLING_METHODOLOGY.md): each record carries its design weight
# w_i = N_h / n_h (= 1 / inclusion probability). Weighted metrics are ratio estimators of the corresponding
# quantities over the contract-scope candidate pool (domain: records whose human disposition is `labeled`). The
# ordinary unweighted metrics are kept unchanged and describe the evaluated sample itself.

class WeightError(ValueError):
    """Missing or invalid design weights / design sizes, or targeted records in a weighted evaluation."""


DESIGN_FIELDS = ("field", "stratum_field", "population_field", "sample_field")


def validate_weights(rows: list[dict[str, Any]], wcfg: dict[str, str]) -> None:
    """Validate design weights and variance-stratum sizes on dataset records BEFORE any prediction is made."""
    import math
    from .survey import Design, DesignError
    problems = []
    for r in rows:
        cid = r.get("change_id")
        w = r.get(wcfg["field"])
        if w is None:
            problems.append(f"{cid}: missing {wcfg['field']}")
        elif isinstance(w, bool) or not isinstance(w, (int, float)) or not math.isfinite(w) or w <= 0:
            problems.append(f"{cid}: invalid {wcfg['field']}={w!r} (must be a finite number > 0)")
        if not r.get(wcfg["stratum_field"]):
            problems.append(f"{cid}: missing {wcfg['stratum_field']}")
        for f in (wcfg["population_field"], wcfg["sample_field"]):
            v = r.get(f)
            if isinstance(v, bool) or not isinstance(v, int) or v < 1:
                problems.append(f"{cid}: invalid {f}={v!r} (positive integer required)")
        if r.get("sample_set") == "targeted":
            problems.append(f"{cid}: targeted-review records are purposive and must not be weighted")
    if problems:
        raise WeightError(f"{len(problems)} weight problem(s): " + "; ".join(problems[:5]))
    try:
        Design.from_rows([{"change_id": r["change_id"], "weight": r[wcfg["field"]], "stratum": r[wcfg["stratum_field"]],
                           "N": r[wcfg["population_field"]], "n": r[wcfg["sample_field"]]} for r in rows])
    except DesignError as exc:
        raise WeightError(str(exc)) from None


def design_rows(predictions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for p in predictions:
        s = p.get("sampling") or {}
        out.append({"change_id": p["change_id"], "weight": s.get("weight"), "stratum": s.get("stratum"),
                    "N": s.get("N"), "n": s.get("n"), "sample_set": s.get("sample_set")})
    return out


def weighted_classification_metrics(
    gold: Sequence[str], pred: Sequence[str | None], weights: Sequence[float], labels: list[str], positive_label: str
) -> dict[str, Any]:
    """Point estimates (ratio estimators). Abstentions count as wrong and add no false positive."""
    pred = [p if p is not None else ABSTAIN for p in pred]

    def W(cond) -> float:
        return sum(w for g, p, w in zip(gold, pred, weights) if cond(g, p))

    per_class = {}
    for label in labels:
        tp = W(lambda g, p: g == label and p == label)
        fp = W(lambda g, p: g != label and p == label)
        fn = W(lambda g, p: g == label and p != label)
        per_class[label] = {**_prf(tp, fp, fn), "estimated_support": W(lambda g, p: g == label)}
    total = sum(weights)
    macro = {k: _safe_div(sum(c[k] for c in per_class.values()), len(labels)) for k in ("precision", "recall", "f1")}
    tp = W(lambda g, p: g == positive_label and p == positive_label)
    fp = W(lambda g, p: g != positive_label and p == positive_label)
    fn = W(lambda g, p: g == positive_label and p != positive_label)
    cm_cols = labels + [ABSTAIN]
    matrix = [[W(lambda g, p, gl=gl, pl=pl: g == gl and p == pl) for pl in cm_cols] for gl in labels]
    return {
        "n": len(gold),
        "sum_weights": total,
        "accuracy": _safe_div(W(lambda g, p: g == p), total),
        "abstention_rate": _safe_div(W(lambda g, p: p == ABSTAIN), total),
        "macro": macro,
        "per_class": per_class,
        "binary": {"positive_label": positive_label, **_prf(tp, fp, fn)},
        "confusion_matrix": {"rows_gold": labels, "cols_predicted": cm_cols, "matrix": matrix,
                             "unit": "estimated number of pool records"},
    }


def _flat(m: dict[str, Any], labels: list[str]) -> dict[str, float]:
    out = {"accuracy": m["accuracy"], "macro_precision": m["macro"]["precision"], "macro_recall": m["macro"]["recall"],
           "macro_f1": m["macro"]["f1"], "binary_precision": m["binary"]["precision"],
           "binary_recall": m["binary"]["recall"], "binary_f1": m["binary"]["f1"]}
    for label in labels:
        for k in ("precision", "recall", "f1"):
            out[f"{label}_{k}"] = m["per_class"][label][k]
    return out


WEIGHTED_LIMITATIONS = [
    "Weighted metrics estimate the contract-scope candidate POOL of this pilot (6 APIs, 15 version pairs), restricted "
    "to records whose human disposition is `labeled` (domain estimation; excluded sampled records enter the "
    "variance as zeros). They do not generalize to APIs outside the pool.",
    "Precision is limited: see kish_n_eff (effective number of equally weighted records). Stripe carries most of the "
    "weight; read per_api_unweighted alongside.",
    "Within-stratum systematic sampling is treated as SRS without replacement; singleton strata are collapsed "
    "(usually conservative); the FPC of collapsed groups is approximate.",
    "Only sampling variance is represented, not annotation (label) noise.",
    "Non-linear metrics (precision/recall/F1) use Rao-Wu percentile intervals; with few records of a class they are "
    "unstable, and an empty denominator is reported as 0.",
]


def weighted_report(predictions: list[dict[str, Any]], cfg: dict) -> dict[str, Any]:
    from .survey import COLLAPSE_RULE, Design, ratio_estimate, rao_wu_multipliers, percentile_ci
    labels, positive = cfg["method"]["labels"], cfg["method"]["positive_label"]
    ev = cfg["evaluation"]
    rows = design_rows(predictions)
    for r in rows:
        if r["sample_set"] == "targeted":
            raise WeightError(f"{r['change_id']}: targeted-review records must not be weighted")
    design = Design.from_rows(rows)
    by_id = {p["change_id"]: p for p in predictions}
    gold = [by_id[i]["gold_label"] for i in design.ids]
    pred = [by_id[i]["predicted_label"] for i in design.ids]
    point = weighted_classification_metrics(gold, pred, design.weights, labels, positive)
    acc = ratio_estimate(design, [1.0 if g == p else 0.0 for g, p in zip(gold, pred)], ev["confidence"])
    reps = rao_wu_multipliers(design, ev["bootstrap_samples"], cfg["experiment"]["seed"])
    rep_vals: dict[str, list[float]] = defaultdict(list)
    for mult in reps:
        m = weighted_classification_metrics(gold, pred, [w * a for w, a in zip(design.weights, mult)], labels, positive)
        for k, v in _flat(m, labels).items():
            rep_vals[k].append(v)
    flat = _flat(point, labels)
    intervals = {k: {"estimate": flat[k], "ci": percentile_ci(rep_vals[k], ev["confidence"])} for k in flat}
    return {
        "scope": "Design-weighted estimates for the sampling pool (domain: human-labeled records). "
                 "NOT a description of the evaluated sample; see the unweighted top-level metrics for that.",
        "design": {**design.summary(), "collapse_rule": COLLAPSE_RULE},
        "accuracy": acc,
        "estimates": intervals,
        "bootstrap": {"method": "Rao-Wu rescaling (m_h = n_h - 1), certainty strata fixed, percentile intervals",
                      "replicates": ev["bootstrap_samples"], "seed": cfg["experiment"]["seed"],
                      "confidence": ev["confidence"]},
        "point_estimates": point,
        "limitations": WEIGHTED_LIMITATIONS,
    }


def per_api_unweighted(predictions: list[dict[str, Any]], labels: list[str], positive: str) -> dict[str, Any]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for p in predictions:
        groups[str(p.get("api_identity") or "unknown")].append(p)
    out = {}
    for api, ps in sorted(groups.items()):
        m = classification_metrics([p["gold_label"] for p in ps], [p["predicted_label"] for p in ps], labels, positive)
        out[api] = {"n": m["n"], "n_abstained": m["n_abstained"], "accuracy": m["accuracy"],
                    "macro_f1": m["macro"]["f1"], "binary_f1": m["binary"]["f1"],
                    "note": "unweighted, records of this API identity in the evaluated set"}
    return out
