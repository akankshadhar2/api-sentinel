"""Strict output schemas and validation for the two LLM components.

Grounding is enforced twice:
1. **At decoding time:** the JSON schema sent with each request restricts every `evidence_references` item to an
   `enum` of THIS record's evidence-item IDs, so a structured-output model cannot cite anything else.
2. **After decoding:** `validate_*` re-checks everything (the fake provider and any non-enforcing provider are held
   to the same contract): exact keys, types, enum values, non-empty strings, references ⊆ supplied IDs, at least one
   *specification* evidence item cited when any exists, and logical consistency rules.

Any violation makes the response INVALID (error_kind "invalid_response", which counts toward the runner's
max_consecutive_errors). Invalid outputs are recorded with their errors; they are never repaired or guessed.

The schemas avoid numeric/length constraints, which structured-output decoding does not support; those checks
happen in post-validation instead.
"""

from __future__ import annotations

import json
from typing import Any

LABELS = ["BREAKING", "POTENTIALLY_BREAKING", "NON_BREAKING"]
CONFIDENCE = ["low", "medium", "high"]
EVIDENCE_BASIS = ["direct_specification_evidence", "inferred_client_impact"]
LIKELIHOOD = ["affects_all_clients_using_it", "depends_on_client_behavior", "unlikely"]

CLASSIFIER_SCHEMA_VERSION = "compatibility-output-1"
IMPACT_SCHEMA_VERSION = "impact-output-1"


class OutputInvalid(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def _str() -> dict:
    return {"type": "string"}


def _refs(ids: list[str]) -> dict:
    return {"type": "array", "items": {"type": "string", "enum": list(ids)}}


def _obj(props: dict[str, Any]) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


# =========================================================================== schemas (per record: the enum of IDs)

def classifier_schema(ids: list[str]) -> dict:
    return _obj({
        "prediction": {"type": "string", "enum": LABELS},
        "rationale": _str(),
        "evidence_references": _refs(ids),
        "affected_client_behavior": _str(),
        "potential_failure_mode": _str(),
        "assumptions": {"type": "array", "items": _str()},
        "uncertainty": _str(),
        "confidence": {"type": "string", "enum": CONFIDENCE},
    })


def impact_schema(ids: list[str]) -> dict:
    claim = _obj({"statement": _str(), "evidence_references": _refs(ids)})
    behavior = _obj({
        "previously_valid_behavior": _str(),
        "failure_mode": _str(),
        "why": _str(),
        "evidence_basis": {"type": "string", "enum": EVIDENCE_BASIS},
        "likelihood": {"type": "string", "enum": LIKELIHOOD},
        "evidence_references": _refs(ids),
    })
    return _obj({
        "what_changed": claim,
        "affected_clients": {"type": "array", "items": _obj({
            "client_profile": _str(), "evidence_basis": {"type": "string", "enum": EVIDENCE_BASIS}})},
        "failing_behaviors": {"type": "array", "items": behavior},
        "direct_evidence": {"type": "array", "items": claim},
        "inferred_impact": {"type": "array", "items": _obj({
            "statement": _str(), "assumptions": {"type": "array", "items": _str()},
            "evidence_references": _refs(ids)})},
        "assumptions": {"type": "array", "items": _str()},
        "missing_context": {"type": "array", "items": _str()},
        "compatibility_assessment": {"type": "string", "enum": LABELS},
        "confidence": {"type": "string", "enum": CONFIDENCE},
    })


# =========================================================================== generic structural validation

def check_schema(value: Any, schema: dict, path: str, errors: list[str]) -> None:
    t = schema.get("type")
    if t == "object":
        if not isinstance(value, dict):
            errors.append(f"{path}: expected object")
            return
        props = schema["properties"]
        for k in schema.get("required", []):
            if k not in value:
                errors.append(f"{path}.{k}: missing")
        for k in value:
            if k not in props:
                errors.append(f"{path}.{k}: unexpected key")
        for k, sub in props.items():
            if k in value:
                check_schema(value[k], sub, f"{path}.{k}", errors)
    elif t == "array":
        if not isinstance(value, list):
            errors.append(f"{path}: expected array")
            return
        for i, v in enumerate(value):
            check_schema(v, schema["items"], f"{path}[{i}]", errors)
    elif t == "string":
        if not isinstance(value, str):
            errors.append(f"{path}: expected string")
        elif "enum" in schema and value not in schema["enum"]:
            errors.append(f"{path}: {value!r} not allowed (allowed: {schema['enum']})")
        elif not value.strip():
            errors.append(f"{path}: empty string")


def parse_json(text: str) -> Any:
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise OutputInvalid([f"not valid JSON: {exc}"]) from None


# =========================================================================== grounding & consistency

def _all_refs(obj: Any) -> list[str]:
    if isinstance(obj, dict):
        out = list(obj.get("evidence_references") or []) if isinstance(obj.get("evidence_references"), list) else []
        for k, v in obj.items():
            if k != "evidence_references":
                out += _all_refs(v)
        return out
    if isinstance(obj, list):
        return [r for v in obj for r in _all_refs(v)]
    return []


def _grounding(refs: list[str], ids: list[str], spec_ids: list[str], where: str, errors: list[str]) -> None:
    unknown = sorted({r for r in refs if r not in ids})
    if unknown:
        errors.append(f"{where}: cites evidence IDs that were not supplied: {unknown}")
    if not refs:
        errors.append(f"{where}: cites no evidence")
    elif spec_ids and not set(refs) & set(spec_ids):
        errors.append(f"{where}: cites no specification evidence (supplied: {spec_ids})")


def validate_classifier(text: str, ids: list[str], spec_ids: list[str]) -> dict:
    out = parse_json(text)
    errors: list[str] = []
    check_schema(out, classifier_schema(ids), "$", errors)
    if not errors:
        _grounding(out["evidence_references"], ids, spec_ids, "$.evidence_references", errors)
        if len(set(out["evidence_references"])) != len(out["evidence_references"]):
            errors.append("$.evidence_references: duplicate IDs")
    if errors:
        raise OutputInvalid(errors)
    return out


def validate_impact(text: str, ids: list[str], spec_ids: list[str]) -> dict:
    out = parse_json(text)
    errors: list[str] = []
    check_schema(out, impact_schema(ids), "$", errors)
    if errors:
        raise OutputInvalid(errors)
    _grounding(out["what_changed"]["evidence_references"], ids, spec_ids, "$.what_changed", errors)
    if not out["direct_evidence"]:
        errors.append("$.direct_evidence: at least one directly evidenced statement is required")
    for i, d in enumerate(out["direct_evidence"]):
        _grounding(d["evidence_references"], ids, spec_ids, f"$.direct_evidence[{i}]", errors)
    for i, b in enumerate(out["failing_behaviors"]):
        if not b["evidence_references"]:
            errors.append(f"$.failing_behaviors[{i}]: cites no evidence")
        unknown = sorted(set(b["evidence_references"]) - set(ids))
        if unknown:
            errors.append(f"$.failing_behaviors[{i}]: cites unsupplied evidence IDs {unknown}")
    for i, inf in enumerate(out["inferred_impact"]):
        unknown = sorted(set(inf["evidence_references"]) - set(ids))
        if unknown:
            errors.append(f"$.inferred_impact[{i}]: cites unsupplied evidence IDs {unknown}")
        if not inf["assumptions"]:
            errors.append(f"$.inferred_impact[{i}]: an inferred impact must state its assumptions")
    assessment = out["compatibility_assessment"]
    certain = [i for i, b in enumerate(out["failing_behaviors"]) if b["likelihood"] == "affects_all_clients_using_it"]
    if assessment == "POTENTIALLY_BREAKING" and certain:
        errors.append(f"inconsistent: POTENTIALLY_BREAKING but failing_behaviors{certain} claim to affect all "
                      "clients using the element (that would be BREAKING)")
    if assessment == "BREAKING" and not certain:
        errors.append("inconsistent: BREAKING requires at least one failing behavior that affects all clients "
                      "using the element")
    if assessment == "NON_BREAKING" and any(b["likelihood"] != "unlikely" for b in out["failing_behaviors"]):
        errors.append("inconsistent: NON_BREAKING but a failing behavior is marked likely")
    for i, b in enumerate(out["failing_behaviors"]):
        if b["likelihood"] == "affects_all_clients_using_it" and b["evidence_basis"] != "direct_specification_evidence":
            errors.append(f"$.failing_behaviors[{i}]: a failure claimed for all clients must rest on direct "
                          "specification evidence, not inference")
    if errors:
        raise OutputInvalid(errors)
    return out


def all_references(out: dict) -> list[str]:
    return sorted(set(_all_refs(out)))
