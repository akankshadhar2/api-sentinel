"""Import Workstream 1 hand-offs (`python -m api_sentinel.analysis analyze ...` output) for the benchmark.

A hand-off directory holds ``handoff.json`` (manifest), ``changes.jsonl`` (shared-schema ChangeRecords, one per
affected operation) and ``impacts.jsonl`` ({"change_id", "analysis_change_id", "impact", "status", "error"}).
Workstream 1's change ids are hash-based (``<pair>#c-<12 hex>``); the benchmark's are ``<case>#c1``. Each of
Workstream 1's records is matched to a benchmark change of the same case (pair_id) by **rule id + operation
(method, path)**, and its impact is re-keyed to the benchmark change id.

Reported, never silently dropped:
  matched_with_impact     benchmark changes that got an accepted impact
  missing_impact          matched, but Workstream 1 rejected or did not produce the impact (status / error kept)
  unmatched_benchmark     benchmark changes with no Workstream 1 finding (e.g. the custom description change)
  extra_findings          Workstream 1 findings that are not a labeled benchmark change (incidental oasdiff findings)
  ambiguous               a benchmark change matched by more than one Workstream 1 finding
  unknown_pairs           hand-offs whose pair_id is not a benchmark case
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .benchmark import BenchmarkCase


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.is_file() else []


def find_handoffs(root: Path) -> list[Path]:
    """Hand-off directories under ``root`` (``root`` itself, or its subdirectories)."""
    if (root / "handoff.json").is_file():
        return [root]
    return sorted(p.parent for p in root.glob("*/handoff.json"))


def _key(rec: dict) -> tuple[str, str, str]:
    op = rec.get("operation") or {}
    return rec["rule_id"], (op.get("method") or "").upper(), op.get("path") or ""


def import_handoffs(root: Path, cases: list[BenchmarkCase]) -> tuple[list[dict], dict[str, Any]]:
    """Return (impact rows keyed by benchmark change id, report)."""
    by_case = {c.case_id: c for c in cases}
    rows: list[dict] = []
    report: dict[str, Any] = {"source": str(root), "handoffs": 0, "matched_with_impact": [], "missing_impact": [],
                              "unmatched_benchmark": [], "extra_findings": [], "ambiguous": [], "unknown_pairs": [],
                              "impact_schemas": []}
    seen_cases = set()
    for hdir in find_handoffs(root):
        manifest = json.loads((hdir / "handoff.json").read_text())
        report["handoffs"] += 1
        if manifest.get("impact_schema") and manifest["impact_schema"] not in report["impact_schemas"]:
            report["impact_schemas"].append(manifest["impact_schema"])
        pair = manifest.get("pair_id") or hdir.name
        case = by_case.get(pair)
        if case is None:
            report["unknown_pairs"].append(pair)
            continue
        seen_cases.add(pair)
        theirs = _jsonl(hdir / manifest.get("changes", "changes.jsonl"))
        impacts = {}
        if manifest.get("impacts"):
            for row in _jsonl(hdir / manifest["impacts"]):
                impacts[row["change_id"]] = row
                impacts.setdefault(row.get("analysis_change_id") or row["change_id"], row)
        used: set[str] = set()
        for bc in case.changes:
            mine = bc.record.model_dump(mode="json")
            hits = [t for t in theirs if _key(t) == _key(mine)]
            if not hits:
                report["unmatched_benchmark"].append(bc.record.change_id)
                continue
            if len(hits) > 1:
                report["ambiguous"].append({"change_id": bc.record.change_id,
                                            "candidates": [h["change_id"] for h in hits]})
                continue
            t = hits[0]
            used.add(t["change_id"])
            imp = impacts.get(t["change_id"]) or impacts.get((t.get("attributes") or {}).get("analysis_change_id"))
            impact = (imp or {}).get("impact")
            rows.append({"change_id": bc.record.change_id, "impact": impact,
                         "source_change_id": t["change_id"], "source_pair": pair,
                         "status": (imp or {}).get("status"), "error": (imp or {}).get("error")})
            if impact is not None:
                report["matched_with_impact"].append(bc.record.change_id)
            else:
                report["missing_impact"].append({"change_id": bc.record.change_id, "status": (imp or {}).get("status"),
                                                 "error": (imp or {}).get("error")})
        for t in theirs:
            if t["change_id"] not in used:
                report["extra_findings"].append({"pair": pair, "change_id": t["change_id"], "rule_id": t["rule_id"]})
    report["cases_without_handoff"] = sorted(set(by_case) - seen_cases)
    report["counts"] = {k: len(v) for k, v in report.items() if isinstance(v, list) and k != "impact_schemas"}
    return rows, report


def write_import(rows: list[dict], report: dict, out: Path) -> Path:
    """Write impacts (runner impact.source: file format) and ``<out>.report.json`` next to it."""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    report_path = out.with_suffix(".report.json")
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    return report_path
