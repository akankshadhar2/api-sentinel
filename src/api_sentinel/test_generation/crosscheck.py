"""Cross-check hand-written benchmark change records against the specs exported from the implementations.

For every change, the element the record points at (parameter, body/response property, response status,
security requirement, operation) is looked up in the V1 and V2 specs, and each key of ``before`` / ``after`` is
compared with the actual spec value:

    before is null  ->  the element must be absent in V1        after is null  ->  absent in V2
    type            ->  JSON type(s); a nullable property (3.1 anyOf [T, null]) has types {T, null}
    nullable        ->  "null" is among the types
    required        ->  parameter.required, or the property is listed in the parent's `required`
    enum / default / pattern / format / maxLength / maximum / summary / description  ->  equal
    name / in       ->  equal
    exists / status ->  presence only

A non-empty result means the record does not describe what the specs actually contain.
"""

from __future__ import annotations

from typing import Any, Optional

from api_sentinel.schemas import ChangeRecord

from .benchmark import BenchmarkCase
from .spec_context import Spec

_EQUAL_KEYS = ("enum", "default", "pattern", "format", "maxLength", "maximum", "minimum", "minLength",
               "summary", "description", "name", "in")
_PRESENCE_KEYS = ("exists", "status")


def _types(schema: dict) -> set[str]:
    variants = schema.get("anyOf") or schema.get("oneOf")
    if variants:
        return set().union(*(_types(v) for v in variants))
    t = schema.get("type")
    if isinstance(t, list):
        return set(t)
    out = {t} if t else set()
    if schema.get("nullable"):
        out.add("null")
    return out


def _schema_facts(schema: dict) -> dict[str, Any]:
    facts: dict[str, Any] = {"types": _types(schema)}
    for v in [schema, *(schema.get("anyOf") or [])]:
        for k in _EQUAL_KEYS:
            if k in v and k not in facts:
                facts[k] = v[k]
    return facts


def element_facts(spec: Spec, change: ChangeRecord) -> Optional[dict[str, Any]]:
    """Facts about the changed element in one spec version; None when the element is absent."""
    if change.operation is None:
        return None
    op = spec.operation(change.operation.method, change.operation.path)
    if op is None:
        return None
    loc = change.location
    if loc.parameter_in and loc.parameter_name:
        p = op.parameters.get((loc.parameter_in, loc.parameter_name))
        if p is None:
            return None
        return {**_schema_facts(p.get("schema") or {}), "name": p["name"], "in": p["in"],
                "required": bool(p.get("required"))}
    if loc.section in ("requestBody", "response") and loc.json_pointer:
        parent = op.json_body_schema()[1] if loc.section == "requestBody" else op.response_schema(loc.status)
        name = loc.json_pointer.rsplit("/", 1)[-1]
        props = (parent or {}).get("properties") or {}
        if name not in props:
            return None
        return {**_schema_facts(props[name]), "name": name, "required": name in (parent.get("required") or [])}
    if loc.section == "response" and loc.status:
        return {"status": loc.status} if loc.status in op.responses else None
    if loc.section == "security":
        if not op.security:
            return None
        return {"security": {k: v for req in op.security for k, v in req.items()}}
    return {"exists": True, "summary": op.raw.get("summary"), "description": op.raw.get("description")}


def _compare(side: str, expected: Optional[dict], actual: Optional[dict], location_kind: str) -> list[str]:
    if expected is None:
        return [] if actual is None else [f"{side}: record says absent, but the spec has it: {actual}"]
    if actual is None:
        return [f"{side}: record describes {expected}, but the element is absent in the spec"]
    problems = []
    for key, want in expected.items():
        if key == "type":
            got = actual["types"]
            ok = (set(want) == got) if isinstance(want, list) else (got - {"null"} == {want})
            if not ok:
                problems.append(f"{side}.type: record {want!r}, spec {sorted(got)}")
        elif key == "nullable":
            if ("null" in actual["types"]) != bool(want):
                problems.append(f"{side}.nullable: record {want!r}, spec types {sorted(actual['types'])}")
        elif key == "required":
            if actual.get("required") != want:
                problems.append(f"{side}.required: record {want!r}, spec {actual.get('required')!r}")
        elif key in _PRESENCE_KEYS:
            continue
        elif location_kind == "security":
            if actual["security"].get(key) != want:
                problems.append(f"{side}.security[{key}]: record {want!r}, spec {actual['security']}")
        elif key in _EQUAL_KEYS:
            if actual.get(key) != want:
                problems.append(f"{side}.{key}: record {want!r}, spec {actual.get(key)!r}")
        else:
            problems.append(f"{side}.{key}: no cross-check defined for this key")
    return problems


def cross_check(case: BenchmarkCase) -> list[str]:
    v1, v2 = case.load_spec("v1"), case.load_spec("v2")
    problems = []
    for bc in case.changes:
        r = bc.record
        kind = r.location.section or ""
        for side, spec, expected in (("before", v1, r.before), ("after", v2, r.after)):
            for p in _compare(side, expected, element_facts(spec, r), kind):
                problems.append(f"{r.change_id}: {p}")
    return problems
