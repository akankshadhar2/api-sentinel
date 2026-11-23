"""error_analysis.csv: one row per misclassified (or abstained) example, tagged with an error type."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from .provenance import redact

COLUMNS = [
    "change_id", "gold_label", "predicted_label", "error_type",
    "change_type", "direction", "method", "path", "rule_id",
    "confidence", "rationale", "error",
]


def error_type(gold: str, pred: str | None, positive_label: str) -> str:
    if pred is None:
        return "abstained"
    if gold == positive_label:
        return f"missed_{positive_label.lower()}"          # false negative on the key class
    if pred == positive_label:
        return f"false_{positive_label.lower()}"           # false alarm on the key class
    return "severity_confusion"                            # wrong, but neither side is the positive label


def write_error_analysis(predictions: list[dict[str, Any]], positive_label: str, path: Path) -> int:
    """Write the CSV and return the number of rows. The whole file is redacted before it is written."""
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=COLUMNS)
    writer.writeheader()
    rows = 0
    for p in predictions:
        if p["correct"] or p.get("gold_label") is None:  # unlabeled runs: nothing to analyse
            continue
        op = p.get("operation") or {}
        writer.writerow({
            "change_id": p["change_id"],
            "gold_label": p["gold_label"],
            "predicted_label": p["predicted_label"] or "",
            "error_type": error_type(p["gold_label"], p["predicted_label"], positive_label),
            "change_type": p.get("change_type") or "",
            "direction": p.get("direction") or "",
            "method": op.get("method", ""),
            "path": op.get("path", ""),
            "rule_id": p.get("rule_id") or "",
            "confidence": "" if p.get("confidence") is None else p["confidence"],
            "rationale": p.get("rationale") or "",
            "error": p.get("error") or "",
        })
        rows += 1
    with open(path, "w", newline="") as fh:
        fh.write(redact(buf.getvalue()))
    return rows
