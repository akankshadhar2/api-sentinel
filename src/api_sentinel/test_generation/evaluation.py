"""Test-quality metrics for a benchmark run (docs/TEST_GENERATION.md, "Evaluation").

Ground truth per change comes from the benchmark: `seeded_regression` (does V2 observably break a V1-conforming
client?) and the gold compatibility label. Nothing here asks an LLM to judge anything.

Change-level regression detection: a change counts as *detected* when at least one of its tests is a
CONFIRMED_REGRESSION. TP/FP/FN/TN are taken against `seeded_regression`.
"""

from __future__ import annotations

import csv
import statistics
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from .models import TestOutcome

CONCLUSIVE = {TestOutcome.COMPATIBLE.value, TestOutcome.BEHAVIOR_CHANGED.value,
              TestOutcome.CONFIRMED_REGRESSION.value}


def _rate(num: int, den: int) -> Optional[float]:
    return round(num / den, 4) if den else None


def _pct(values: list[float], q: float) -> Optional[float]:
    if not values:
        return None
    s = sorted(values)
    return round(s[min(len(s) - 1, int(round(q * (len(s) - 1))))], 1)


def compute_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """``rows``: one dict per change, as written to results/<run>/changes.jsonl."""
    outcomes: Counter = Counter()
    categories: Counter = Counter()
    n_generated = n_first = n_first_valid = 0
    pred_total = pred_correct = 0
    tp = fp = fn = tn = 0
    fp_tests = 0
    missed, false_alarms = [], []
    covered = covered_compat = 0
    cats_per_change = []
    gen_latency, exec_ms, attempts, tokens_in, tokens_out = [], [], 0, 0, 0
    gen_errors = 0

    for row in rows:
        verdicts = row["verdicts"]
        gen = row.get("generation")
        if gen is not None:
            attempts += gen["provenance"]["attempts"]
            tokens_in += gen["provenance"].get("input_tokens") or 0
            tokens_out += gen["provenance"].get("output_tokens") or 0
            gen_latency.append(gen["provenance"]["latency_ms"])
            gen_errors += gen.get("error") is not None
            first = [c for c in gen["candidates"] if c["attempt"] == 1 and c["index"] >= 0]
            n_first += len(first)
            n_first_valid += sum(c["valid"] for c in first)
        n_generated += len(verdicts)

        change_cats = set()
        conclusive_here = False
        compat_conclusive = False
        detected = False
        for v in verdicts:
            outcomes[v["outcome"]] += 1
            test = v.get("test")
            if test:
                categories[test["category"]] += 1
            for r in (v.get("v1"), v.get("v2")):
                if r:
                    exec_ms.append(r["duration_ms"])
            if v["outcome"] in CONCLUSIVE:
                conclusive_here = True
                if test:
                    change_cats.add(test["category"])
                if test and test["category"] == "compatibility":
                    compat_conclusive = True
                if test:
                    actual = "pass" if v["outcome"] == TestOutcome.COMPATIBLE.value else "fail"
                    pred_total += 1
                    pred_correct += test["predicted_v2"]["outcome"] == actual
            if v["outcome"] == TestOutcome.CONFIRMED_REGRESSION.value:
                detected = True
                if not row["seeded_regression"]:
                    fp_tests += 1
        cats_per_change.append(len(change_cats))
        covered += conclusive_here
        covered_compat += compat_conclusive

        if row["seeded_regression"]:
            tp += detected
            fn += not detected
            if not detected:
                missed.append(row["change_id"])
        else:
            fp += detected
            tn += not detected
            if detected:
                false_alarms.append(row["change_id"])

    n_changes = len(rows)
    executed = n_generated - outcomes[TestOutcome.INVALID_TEST.value]
    conclusive = sum(outcomes[o] for o in CONCLUSIVE)
    precision = _rate(tp, tp + fp)
    recall = _rate(tp, tp + fn)
    f1 = (round(2 * precision * recall / (precision + recall), 4)
          if precision is not None and recall is not None and precision + recall else None)
    return {
        "n_changes": n_changes,
        "n_seeded_regressions": tp + fn,
        "validity": {
            "tests_generated": n_generated,
            "first_attempt_valid_rate": _rate(n_first_valid, n_first),
            "valid_rate": _rate(executed, n_generated),
            "execution_error_rate": _rate(outcomes[TestOutcome.EXECUTION_ERROR.value], executed),
            "inconclusive_rate": _rate(outcomes[TestOutcome.INCONCLUSIVE.value], executed),
            "conclusive_rate": _rate(conclusive, n_generated),
        },
        "outcomes": {o.value: outcomes[o.value] for o in TestOutcome},
        "coverage": {
            "change_coverage": _rate(covered, n_changes),
            "compatibility_test_coverage": _rate(covered_compat, n_changes),
            # distinct categories among each change's CONCLUSIVE tests (behavioral coverage)
            "mean_categories_per_change": round(statistics.mean(cats_per_change), 3) if cats_per_change else None,
            "category_counts": dict(sorted(categories.items())),
        },
        "regression_detection": {
            "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "recall": recall, "precision": precision, "f1": f1,
            "false_positive_rate": _rate(fp, fp + tn),
            "false_positive_tests": fp_tests,
            "missed_regressions": missed,
            "false_alarms": false_alarms,
        },
        "prediction": {"v2_outcome_accuracy": _rate(pred_correct, pred_total), "n": pred_total},
        "cost": {
            "llm_calls": attempts,
            "generation_errors": gen_errors,
            "input_tokens": tokens_in,
            "output_tokens": tokens_out,
            "generation_latency_ms_p50": _pct(gen_latency, 0.5),
            "generation_latency_ms_p95": _pct(gen_latency, 0.95),
            "execution_ms_total": round(sum(exec_ms), 1),
        },
    }


ERROR_FIELDS = ["case_id", "change_id", "change_type", "gold_label", "seeded_regression", "detected",
                "n_tests", "outcomes", "categories", "first_errors"]


def write_error_analysis(rows: list[dict[str, Any]], path: Path) -> None:
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=ERROR_FIELDS)
        w.writeheader()
        for row in rows:
            vs = row["verdicts"]
            errs = [e for v in vs for e in v.get("validation_errors", [])][:3]
            w.writerow({
                "case_id": row["case_id"], "change_id": row["change_id"], "change_type": row["change_type"],
                "gold_label": row["gold_label"], "seeded_regression": row["seeded_regression"],
                "detected": any(v["outcome"] == TestOutcome.CONFIRMED_REGRESSION.value for v in vs),
                "n_tests": len(vs),
                "outcomes": ";".join(f"{k}={n}" for k, n in sorted(Counter(v["outcome"] for v in vs).items())),
                "categories": ";".join(sorted({v["test"]["category"] for v in vs if v.get("test")})),
                "first_errors": " | ".join(errs),
            })
