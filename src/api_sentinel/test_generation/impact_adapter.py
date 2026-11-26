"""Run Workstream 1's LLM impact reasoner on benchmark changes, so test generation can use real impact assessments.

Workstream 1's reasoner (analysis/predictors.py: LLMImpactReasoner, prompt impact_reasoning/v2) consumes an
*analysis record* whose evidence comes from the real-API pipeline. For the controlled benchmark we build the same
record shape from a ChangeRecord plus the two spec files, reusing Workstream 1's own ``evidence_items`` and
``missing_info`` so the format cannot drift. The LLM view stays allowlisted (llm_view): no gold label, rule id or
tool severity reaches the model.

Output: JSONL rows {"change_id", "impact": <structured impact_reasoning output>, "predicted_label", "error", "usage"},
the format runner.load_impacts reads (impact.source: file).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Optional

from api_sentinel.analysis.records import RECORD_VERSION, evidence_items, missing_info
from api_sentinel.schemas import ChangeRecord

from .benchmark import BenchmarkCase
from .spec_context import Spec, resolve


def _esc(segment: str) -> str:
    return segment.replace("~", "~0").replace("/", "~1")


def _walk_schema(schema: Any, json_pointer: Optional[str]) -> Any:
    """Follow a schema-level pointer such as /properties/email (or /items/properties/x) in a resolved schema."""
    node = schema
    for raw in (json_pointer or "").strip("/").split("/") if json_pointer and json_pointer.strip("/") else []:
        key = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and key in node:
            node = node[key]
        elif isinstance(node, dict) and "items" in node and key in (node["items"] or {}):
            node = node["items"][key]
        else:
            return None
    return node


def _locate(spec: Spec, change: ChangeRecord) -> dict[str, Any]:
    """Evidence for one side: the changed element in this spec version (status present / not_found)."""
    op_rec = change.operation
    if op_rec is None:
        return {"status": "not_located"}
    method, path = op_rec.method.lower(), op_rec.path
    op_ptr = f"#/paths/{_esc(path)}/{method}"
    raw_op = (spec.doc.get("paths") or {}).get(path, {}).get(method)
    operation_info = {"pointer": op_ptr, "operationId": (raw_op or {}).get("operationId"),
                      "summary": (raw_op or {}).get("summary")}
    if raw_op is None:
        return {"status": "not_found", "pointer": op_ptr}
    view = spec.operation(op_rec.method, path)
    loc = change.location
    pointer, value = op_ptr, None
    if loc.parameter_in and loc.parameter_name:
        p = view.parameters.get((loc.parameter_in, loc.parameter_name))
        pointer = f"{op_ptr}/parameters[{loc.parameter_in}:{loc.parameter_name}]"
        value = p
    elif loc.section == "requestBody":
        _, schema = view.json_body_schema()
        pointer = f"{op_ptr}/requestBody/content/{_esc(loc.media_type or 'application/json')}/schema" \
                  f"{loc.json_pointer or ''}"
        value = _walk_schema(schema, loc.json_pointer)
    elif loc.section == "response" and loc.status:
        resp = view.responses.get(loc.status)
        if loc.json_pointer:
            pointer = f"{op_ptr}/responses/{loc.status}/content/{_esc(loc.media_type or 'application/json')}" \
                      f"/schema{loc.json_pointer}"
            value = _walk_schema(view.response_schema(loc.status), loc.json_pointer)
        else:
            pointer, value = f"{op_ptr}/responses/{loc.status}", resp
    elif loc.section == "security":
        pointer, value = f"{op_ptr}/security", view.security
    else:
        value = {k: v for k, v in resolve(spec.doc, raw_op).items() if k in ("summary", "description", "operationId",
                                                                             "parameters", "requestBody", "security")}
    side: dict[str, Any] = {"status": "present" if value is not None else "not_found", "pointer": pointer,
                            "operation": operation_info}
    if value is not None:
        side["value"] = value
    return side


def build_analysis_record(change: ChangeRecord, v1: Spec, v2: Spec, api_identity: str) -> dict[str, Any]:
    """A Workstream 1 analysis record for a benchmark change (same fields the impact reasoner reads)."""
    ctype = getattr(change.change_type, "value", change.change_type)
    direction = getattr(change.direction, "value", change.direction)
    direction = direction if direction in ("request", "response") else None
    ops = [{"method": change.operation.method, "path": change.operation.path,
            "operation_id": change.operation.operation_id}] if change.operation else []
    c = {"messages": [change.message] if change.message else [], "affected_operations": ops,
         "change_type": None if ctype == "other" else ctype}
    base, revision = _locate(v1, change), _locate(v2, change)
    resolved = {
        "base": base, "revision": revision,
        "difference": {"differences": [{"before": change.before, "after": change.after}]}
        if change.before is not None or change.after is not None else None,
        "change_visible_at_location": base.get("value") != revision.get("value"),
        "manual_spec_lookup_required": False, "manual_lookup_reasons": [],
    }
    return {
        "record_version": RECORD_VERSION,
        "change_id": change.change_id,
        "pair_id": change.pair_id,
        "api_identity": api_identity,
        "change_type": c["change_type"],
        "direction": direction,
        "rule_id": change.rule_id,                  # never sent to the LLM (llm_view allowlist)
        "change_description": c["messages"],
        "affected_operations": ops,
        "n_affected_operations": len(ops),
        "evidence": resolved,
        "evidence_items": evidence_items(c, resolved),
        "missing": missing_info(c, resolved, direction),
        "operation": {"method": ops[0]["method"], "path": ops[0]["path"]} if ops else None,
    }


def impact_config(model_cfg: dict, prompt_version: str = "v2") -> dict:
    from api_sentinel.experiments.config import DEFAULT_LABELS

    return {"method": {"type": "llm_impact", "labels": DEFAULT_LABELS, "evidence_mode": "full"},
            "prompt": {"template": "impact_reasoning", "version": prompt_version},
            "model": model_cfg}


def generate_impacts(cases: list[BenchmarkCase], model_cfg: dict, out_path: Path, seed: int = 0,
                     prompt_version: str = "v2", reasoner: Any = None,
                     log: Callable[[str], None] = print) -> list[dict]:
    """Run the impact reasoner on every benchmark change and write JSONL for impact.source: file."""
    if reasoner is None:
        from api_sentinel.analysis.predictors import LLMImpactReasoner

        reasoner = LLMImpactReasoner(impact_config(model_cfg, prompt_version), seed)
    rows = []
    for case in cases:
        v1, v2 = case.load_spec("v1"), case.load_spec("v2")
        for bc in case.changes:
            record = build_analysis_record(bc.record, v1, v2, api_identity=case.case_id)
            pred = reasoner.predict(record)
            impact = (pred.get("details") or {}).get("structured_output")
            rows.append({"change_id": bc.record.change_id, "impact": impact,
                         "predicted_label": pred.get("predicted_label"), "error": pred.get("error"),
                         "usage": pred.get("usage")})
            log(f"{bc.record.change_id}: {pred.get('predicted_label') or pred.get('error')}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    return rows
