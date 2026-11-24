"""oasdiff severity baseline at the SEMANTIC-CHANGE level (method.type = oasdiff_severity_semantic).

A reference point ("what does the diff tool already say?"). It is a heuristic MAPPING of the tool's own levels, never
ground truth, and it is evaluated against human gold labels exactly like the other approaches.

Mapping (fixed, documented in docs/EXPERIMENT_METHODOLOGY.md):
    ERR  (level 3) -> BREAKING
    WARN (level 2) -> POTENTIALLY_BREAKING
    INFO (level 1) -> NON_BREAKING

Aggregation over the raw findings of one semantic change: the MAXIMUM level (worst case). A grouped change is one
declaration reached through several operations; if any member finding was rated more severe, the change is
treated as that severe. The full level distribution is kept in `details` (original severities are preserved).

Abstentions (prediction None, error_kind not counted toward the runner's consecutive-error stop):
    raw_findings_missing      a member raw_finding_id is not in the pilot's raw-finding index
    level_unknown             a member finding has no level 1/2/3
    severity_mismatch         the aggregate disagrees with the severity stored on the semantic change
                              (a data-integrity problem; reported, never resolved silently)

Levels come from data/real/pilot/v0.1/raw_findings/<pair>.index.jsonl.gz (read-only); the SHA-256 of every index
file read is recorded in metadata via describe().
"""

from __future__ import annotations

import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from ..experiments.provenance import project_root

LEVEL_NAMES = {1: "INFO", 2: "WARN", 3: "ERR"}
MAPPING = {"ERR": "BREAKING", "WARN": "POTENTIALLY_BREAKING", "INFO": "NON_BREAKING"}
AGGREGATION = "max_level"
BASELINE_VERSION = "oasdiff-severity-semantic-1"


class SemanticSeverityBaseline:
    uses_llm = False

    def __init__(self, cfg: dict, seed: int):
        self.labels = cfg["method"]["labels"]
        root = Path(cfg["method"].get("raw_findings_root") or "data/real/pilot/v0.1")
        self.root = root if root.is_absolute() else project_root() / root
        self._levels: dict[str, dict[str, int]] = {}
        self._index_sha: dict[str, str] = {}
        # Load every index up front so describe() (written before any prediction) records all checksums.
        for path in sorted((self.root / "raw_findings").glob("*.index.jsonl.gz")):
            data = path.read_bytes()
            self._index_sha[path.name] = hashlib.sha256(data).hexdigest()
            rows = [json.loads(x) for x in gzip.decompress(data).decode().splitlines() if x.strip()]
            self._levels[path.name[: -len(".index.jsonl.gz")]] = {r["raw_finding_id"]: r.get("level") for r in rows}
        if not self._levels:
            raise ValueError(f"no raw-finding index files under {self.root / 'raw_findings'}")

    def _pair_levels(self, pair_id: str) -> dict[str, int]:
        return self._levels.get(pair_id, {})

    def describe(self) -> dict[str, Any]:
        return {"type": "oasdiff_severity_semantic", "version": BASELINE_VERSION, "mapping": MAPPING,
                "aggregation": AGGREGATION, "raw_findings_root": str(self.root),
                "raw_index_sha256": dict(sorted(self._index_sha.items())),
                "note": "heuristic mapping of the diff tool's severity; never ground truth"}

    def predict(self, record: dict[str, Any]) -> dict[str, Any]:
        rids = record.get("raw_finding_ids") or []
        levels = self._pair_levels(record.get("pair_id", ""))
        found = {rid: levels.get(rid) for rid in rids}
        details: dict[str, Any] = {
            "baseline_version": BASELINE_VERSION, "aggregation": AGGREGATION, "n_raw_findings": len(rids),
            "level_counts": dict(Counter(LEVEL_NAMES.get(v, "UNKNOWN") for v in found.values() if v is not None)),
            "stored_semantic_severity": record.get("tool_severity"),
        }

        def abstain(kind: str, msg: str) -> dict[str, Any]:
            return {"predicted_label": None, "error": msg, "error_kind": kind, "details": details}

        if not rids:
            return abstain("raw_findings_missing", "record has no raw_finding_ids")
        missing = [rid for rid, v in found.items() if v is None and rid not in levels]
        if missing:
            details["missing_raw_finding_ids"] = missing[:10]
            return abstain("raw_findings_missing", f"{len(missing)} raw finding(s) not in the raw index")
        if any(v not in LEVEL_NAMES for v in found.values()):
            return abstain("level_unknown", "a raw finding has no INFO/WARN/ERR level")
        aggregate = LEVEL_NAMES[max(found.values())]
        details["aggregate_severity"] = aggregate
        details["mixed_levels"] = len(set(found.values())) > 1
        stored = record.get("tool_severity")
        if stored is not None and stored != aggregate:
            return abstain("severity_mismatch", f"aggregate {aggregate} != stored semantic severity {stored}")
        label = MAPPING[aggregate]
        if label not in self.labels:
            return abstain("unmapped_input", f"mapped label {label!r} not in method.labels")
        details["evidence_references"] = []  # the tool verdict cites no specification evidence
        return {"predicted_label": label, "confidence": None,
                "rationale": f"oasdiff max level {aggregate} over {len(rids)} raw finding(s) -> {label}",
                "details": details}
