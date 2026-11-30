"""Workstream 1 interoperability: benchmark changes -> Workstream 1 analysis records (and impact assessments).

Records are built by Workstream 1's OWN code, not re-implemented here:
  * each ChangeRecord becomes a normalized candidate plus one raw finding in oasdiff 1.39.0's format
    (rule id, message text, operation, path); benchmark messages use oasdiff's exact wording
  * dataset.evidence.resolve_record locates the element in both spec versions (evidence, parent, difference)
  * analysis.records.build_record assembles the record (evidence_items, missing, ...)
So the exported records have exactly the shape of data/analysis/pilot_v0.1/*.jsonl and run through the rule
classifier, LLM classifier and impact reasoner without case-specific workarounds.

Direction mapping (shared ChangeRecord -> analysis record; analysis records only use request/response, like
oasdiff's checks catalog):  request -> request, parameter -> request, response -> response,
security / global -> null.

Synthetic records are marked ``split_role: synthetic`` and ``provenance: synthetic`` and carry NO gold label;
the provisional labels are exported to a separate file. They must never be mixed into the real-API splits.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional

from api_sentinel.analysis.records import build_record
from api_sentinel.dataset.evidence import resolve_record
from api_sentinel.schemas import ChangeRecord

from .benchmark import BenchmarkCase
from .spec_context import Spec

ANALYSIS_DIRECTION = {"request": "request", "parameter": "request", "response": "response"}
SYNTHETIC_SPLIT = "synthetic"


def _value(x: Any) -> Any:
    return getattr(x, "value", x)


def analysis_direction(change: ChangeRecord) -> Optional[str]:
    """Shared-schema direction -> analysis-record direction (request/response, else null)."""
    return ANALYSIS_DIRECTION.get(_value(change.direction))


def candidate_and_finding(change: ChangeRecord, api_identity: str) -> tuple[dict, dict]:
    """A Workstream 1 normalized candidate and its single raw finding, from a benchmark ChangeRecord."""
    raw_id = f"{change.change_id}#r0"
    ctype = _value(change.change_type)
    ops = ([{"method": change.operation.method, "path": change.operation.path,
             "operation_id": change.operation.operation_id}] if change.operation else [])
    candidate = {
        "candidate_id": change.change_id,
        "pair_id": change.pair_id,
        "api_identity": api_identity,
        "vendor": "synthetic",
        "change_type": None if ctype == "other" else ctype,   # Workstream 1 uses null for "not in taxonomy"
        "change_type_source": "manual",
        "direction": analysis_direction(change) or "other",   # build_record maps anything else to null
        "rule_id": change.rule_id,
        "oasdiff_severity": _value(change.tool_severity),
        "messages": [change.message] if change.message else [],
        "affected_operations": ops,
        "raw_finding_ids": [raw_id],
        "evidence": {"representative_raw_finding_id": raw_id, "shared_declaration": None},
    }
    finding = {"id": change.rule_id, "text": change.message or "",
               "operation": change.operation.method if change.operation else None,
               "path": change.operation.path if change.operation else None}
    return candidate, finding


def build_analysis_record(change: ChangeRecord, v1: Spec, v2: Spec, api_identity: str,
                          v1_file: str = "", v2_file: str = "") -> dict[str, Any]:
    """A Workstream 1 analysis record for one benchmark change (built by Workstream 1's resolver and builder)."""
    candidate, finding = candidate_and_finding(change, api_identity)
    resolved = resolve_record(candidate, [finding], v1.doc, v2.doc)
    prov = {
        "oasdiff": {"raw_output_file": None},
        "base": {"ref": "v1", "commit_sha": None, "source_url": None, "analyzed_file": v1_file},
        "revision": {"ref": "v2", "commit_sha": None, "source_url": None, "analyzed_file": v2_file},
    }
    extra = {"split_role": SYNTHETIC_SPLIT, "provenance": "synthetic", "benchmark_case": api_identity}
    return build_record(candidate, prov, resolved, extra)


def case_records(case: BenchmarkCase, root: Optional[Path] = None) -> list[dict[str, Any]]:
    v1, v2 = case.load_spec("v1"), case.load_spec("v2")
    rel = lambda p: p.resolve().relative_to(root.resolve()).as_posix() if root else p.as_posix()  # noqa: E731
    return [build_analysis_record(bc.record, v1, v2, case.case_id, rel(case.spec_path("v1")),
                                  rel(case.spec_path("v2"))) for bc in case.changes]


# =========================================================================== export for Workstream 1

def export_records(cases: list[BenchmarkCase], out_dir: Path, root: Optional[Path] = None,
                   benchmark_sha256: Optional[str] = None) -> dict[str, Any]:
    """Write records.jsonl (unlabeled), labels_provisional.jsonl and manifest.json."""
    out_dir.mkdir(parents=True, exist_ok=True)
    records, labels = [], []
    for case in cases:
        records.extend(case_records(case, root))
        for bc in case.changes:
            labels.append({"change_id": bc.record.change_id, "provisional_label": _value(bc.record.gold_label),
                           "label_status": "provisional_author_proposed", "seeded_regression": bc.seeded_regression})
    dump = lambda rows: "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows)  # noqa: E731
    (out_dir / "records.jsonl").write_text(dump(records))
    (out_dir / "labels_provisional.jsonl").write_text(dump(labels))
    manifest = {
        "dataset": "synthetic-benchmark",
        "version": out_dir.name,
        "provenance": "synthetic: hand-designed V1/V2 FastAPI services (benchmark/), specs exported from the apps",
        "n_records": len(records),
        "split_role": SYNTHETIC_SPLIT,
        "benchmark_sha256": benchmark_sha256,
        "labels": "labels_provisional.jsonl holds AUTHOR-PROPOSED labels pending Workstream 1 review. They are not "
                  "gold labels. seeded_regression is the observed V2 behavior (verified by the reference tests).",
        "oasdiff": "change records and messages follow oasdiff 1.39.0 rule ids and message formats; oasdiff itself "
                   "was not run on these specs",
        "never_mix_with": ["data/analysis/pilot_v0.1/*", "annotations/pilot_v0.1/*"],
        "manual_spec_lookup_required": [r["change_id"] for r in records
                                        if (r.get("evidence") or {}).get("manual_spec_lookup_required")],
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


# =========================================================================== impact assessments

def impact_config(model_cfg: dict, prompt_version: str = "v2") -> dict:
    from api_sentinel.experiments.config import DEFAULT_LABELS

    return {"method": {"type": "llm_impact", "labels": DEFAULT_LABELS, "evidence_mode": "full"},
            "prompt": {"template": "impact_reasoning", "version": prompt_version},
            "model": model_cfg}


def generate_impacts(cases: list[BenchmarkCase], model_cfg: dict, out_path: Path, seed: int = 0,
                     prompt_version: str = "v2", reasoner: Any = None,
                     log: Callable[[str], None] = print) -> list[dict]:
    """Run Workstream 1's impact reasoner on every benchmark change and write JSONL for impact.source: file."""
    if reasoner is None:
        from api_sentinel.analysis.predictors import LLMImpactReasoner

        reasoner = LLMImpactReasoner(impact_config(model_cfg, prompt_version), seed)
    rows = []
    for case in cases:
        for record in case_records(case):
            pred = reasoner.predict(record)
            impact = (pred.get("details") or {}).get("structured_output")
            rows.append({"change_id": record["change_id"], "impact": impact,
                         "predicted_label": pred.get("predicted_label"), "error": pred.get("error"),
                         "usage": pred.get("usage")})
            log(f"{record['change_id']}: {pred.get('predicted_label') or pred.get('error')}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    return rows
