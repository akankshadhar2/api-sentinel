"""Analysis records: one normalized semantic change plus its resolved evidence, ready for the classifiers.

An analysis record is built from (never modifies):
- data/real/pilot/v0.1/candidate_changes/*.jsonl.gz      normalized semantic changes (2,318 contract scope)
- annotations/pilot_v0.1/resolved_evidence.jsonl          evidence resolved against both specs
- data/real/pilot/v0.1/provenance/*.json                  base/revision commits and URLs

Missing or uncertain information is explicit: `direction` is null when the change has no request/response side,
`change_type` is null when the taxonomy has no mapping, `evidence` is null when it could not be resolved, and every
gap is listed in `missing`. Nothing is inferred to fill a gap.

`evidence_items` is the closed set of citable evidence. Each item has a stable ID; LLM outputs may cite ONLY these
IDs (enforced by the output schema and by post-validation, see llm_outputs.py).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

RECORD_VERSION = "analysis-record-0.1"

# Fields an LLM may see. Everything else (gold labels, annotation dispositions, annotator fields, oasdiff
# severity/level, oasdiff rule IDs, normalization confidence and review flags, sampling metadata) is withheld.
LLM_INPUT_FIELDS = ("api_identity", "change_type", "direction", "change_description", "affected_operations",
                    "n_affected_operations", "evidence_items", "missing")

# Fields that must never reach an LLM prompt, even by accident (checked in tests and at render time).
FORBIDDEN_LLM_FIELDS = frozenset({
    "gold_label", "disposition", "annotator", "rationale_human", "adjudicated_label", "adjudicated_disposition",
    "tool_severity", "oasdiff_severity", "oasdiff_level", "rule_id", "needs_manual_review", "review_reasons",
    "grouping_confidence", "sample_set", "design_weight", "inclusion_probability", "stratum",
})

# Evidence item IDs (only those present for a record are offered).
SPEC_ITEM_IDS = ("base.element", "revision.element", "difference", "base.parent", "revision.parent",
                 "base.operation", "revision.operation")
CONTEXT_ITEM_IDS = ("change.description", "operations.affected")

MAX_OPS = 20


def _side_item(side: str, s: Optional[dict]) -> Optional[dict]:
    if not s:
        return None
    item: dict[str, Any] = {"id": f"{side}.element", "kind": "spec_element", "spec": side, "status": s["status"]}
    for k in ("pointer", "expected_pointer", "declared_in_component", "candidate_pointers"):
        if s.get(k):
            item[k] = s[k]
    if s["status"] == "present" and "value" in s:
        item["value"] = s["value"]
    return item


def evidence_items(c: dict, resolved: Optional[dict]) -> list[dict]:
    """The citable evidence for one change, from the resolved evidence (spec items) and the change (context)."""
    items: list[dict] = [{
        "id": "change.description", "kind": "tool_description",
        "note": "Change description produced by the diff tool (context, not specification text).",
        "messages": c["messages"][:3], "n_distinct_messages": len(c["messages"]),
    }]
    ops = [f"{o['method']} {o['path']}" for o in c["affected_operations"] if o.get("method") and o.get("path")]
    if ops:
        items.append({"id": "operations.affected", "kind": "affected_operations",
                      "note": "Operations reaching the changed declaration (from normalization grouping).",
                      "operations": ops[:MAX_OPS], "n_operations": len(ops)})
    if resolved is None:
        return items
    for side in ("base", "revision"):
        it = _side_item(side, resolved.get(side))
        if it:
            items.append(it)
    if resolved.get("difference") is not None:
        items.append({"id": "difference", "kind": "structural_difference", "spec": "both",
                      "content": resolved["difference"]})
    for side in ("base", "revision"):
        s = resolved.get(side) or {}
        if s.get("parent"):
            items.append({"id": f"{side}.parent", "kind": "parent_schema", "spec": side, **s["parent"]})
        if s.get("operation"):
            items.append({"id": f"{side}.operation", "kind": "operation", "spec": side, **s["operation"]})
    return items


def missing_info(c: dict, resolved: Optional[dict], direction: Optional[str]) -> list[str]:
    missing = []
    if c["change_type"] is None:
        missing.append("change_type_not_in_taxonomy")
    if direction is None:
        missing.append("direction_not_applicable_or_unknown")
    if resolved is None:
        missing.append("resolved_evidence_unavailable")
        return missing
    for side in ("base", "revision"):
        st = (resolved.get(side) or {}).get("status")
        if st in ("not_located", "ambiguous"):
            missing.append(f"{side}_element_{st}")
    if resolved.get("manual_spec_lookup_required"):
        missing.append("manual_spec_lookup_required")
    if resolved.get("change_visible_at_location") is False:
        missing.append("reported_change_not_visible_at_location")
    return missing


def build_record(c: dict, prov: dict, resolved: Optional[dict], extra: Optional[dict] = None) -> dict:
    """One analysis record. `extra` carries hidden split metadata (sample_set, design_weight), never shown to LLMs."""
    direction = c["direction"] if c["direction"] in ("request", "response") else None
    rec = {
        "record_version": RECORD_VERSION,
        "change_id": c["candidate_id"],          # runner key
        "candidate_id": c["candidate_id"],
        "pair_id": c["pair_id"],
        "api_identity": c["api_identity"],
        "vendor": c["vendor"],
        "change_type": c["change_type"],
        "change_type_source": c["change_type_source"],
        "direction": direction,
        "direction_source": "oasdiff_checks_catalog" if direction else None,
        "rule_id": c["rule_id"],                  # kept for traceability and the rule baseline; never sent to LLMs
        "tool_severity": c["oasdiff_severity"],   # FEATURE ONLY (reference baseline); never sent to LLMs, never gold
        "change_description": c["messages"][:3],
        "affected_operations": [{"method": o["method"], "path": o["path"], "operation_id": o.get("operation_id")}
                                for o in c["affected_operations"][:MAX_OPS]],
        "n_affected_operations": len(c["affected_operations"]),
        "raw_finding_ids": c["raw_finding_ids"],
        "representative_raw_finding_id": (resolved or {}).get("representative_raw_finding_id")
                                         or c["evidence"].get("representative_raw_finding_id") or c["raw_finding_ids"][0],
        "raw_findings_file": prov["oasdiff"]["raw_output_file"],
        "shared_declaration": c["evidence"].get("shared_declaration"),
        "base_spec": {k: prov["base"].get(k) for k in ("ref", "commit_sha", "source_url", "analyzed_file")},
        "revision_spec": {k: prov["revision"].get(k) for k in ("ref", "commit_sha", "source_url", "analyzed_file")},
        "evidence": None if resolved is None else {k: resolved[k] for k in (
            "base", "revision", "difference", "change_visible_at_location", "manual_spec_lookup_required",
            "manual_lookup_reasons")},
        "evidence_items": evidence_items(c, resolved),
        "missing": missing_info(c, resolved, direction),
        "operation": ({"method": c["affected_operations"][0]["method"], "path": c["affected_operations"][0]["path"]}
                      if c["affected_operations"] else None),   # runner error-analysis context
    }
    if extra:
        rec.update(extra)
    return rec


def llm_view(record: dict) -> dict:
    """The only part of a record an LLM receives (allowlist)."""
    view = {k: record.get(k) for k in LLM_INPUT_FIELDS}
    view["affected_operations"] = [f"{o['method']} {o['path']}" for o in record["affected_operations"]
                                   if o.get("method") and o.get("path")]
    leaked = FORBIDDEN_LLM_FIELDS & _all_keys(view)
    if leaked:
        raise ValueError(f"forbidden fields in LLM input: {sorted(leaked)}")
    return view


def citable_ids(record: dict) -> list[str]:
    return [it["id"] for it in record["evidence_items"]]


def spec_ids(record: dict) -> list[str]:
    return [it["id"] for it in record["evidence_items"] if it["id"] in SPEC_ITEM_IDS]


def _all_keys(obj: Any) -> set[str]:
    """Structural keys, skipping quoted spec content (vendor schemas may legitimately name a property `severity`)."""
    if isinstance(obj, dict):
        return set(obj) | {k for key, v in obj.items() if key not in ("value", "content", "messages")
                           for k in _all_keys(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in _all_keys(v)}
    return set()


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
