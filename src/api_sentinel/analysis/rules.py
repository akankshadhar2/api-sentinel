"""Structured rule-based compatibility classifier (interpretable baseline).

Each rule states its conditions, prediction, rationale, the evidence it uses and its known limitations. Rules are
tried in order; the first match wins. No match means ABSTAIN (prediction None) with a reason, never a guess.

Inputs: the taxonomy `change_type`, the request/response `direction`, facets of the oasdiff *rule ID* (which only
describes WHAT changed, e.g. "success" vs "non-success" status), and the resolved spec evidence (parent `required`
lists, type sets). **oasdiff severity (INFO/WARN/ERR) is never read.**

The rule semantics follow docs/ANNOTATION_GUIDELINES.md (§2 criteria, §3 assumptions A1-A4). They were written
from those definitions, not fitted to any labels (no gold labels exist yet).

`python -m api_sentinel.analysis rules-doc` regenerates docs/CHANGE_ANALYSIS_RULES.md from this table.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

RULESET_VERSION = "rules-v1"

B, P, N = "BREAKING", "POTENTIALLY_BREAKING", "NON_BREAKING"


# =========================================================================== facts extracted from a record

def _types(value: Any) -> Optional[frozenset]:
    """JSON-schema type set of a summarized node (local $refs resolved by the evidence resolver). None = unknown."""
    if not isinstance(value, dict):
        return None
    if "resolved" in value and isinstance(value["resolved"], dict):
        return _types(value["resolved"])
    out: set[str] = set()
    t = value.get("type")
    if isinstance(t, str):
        out.add(t)
    elif isinstance(t, list):
        out |= {x for x in t if isinstance(x, str)}
    for comb in ("anyOf", "oneOf"):
        members = value.get(comb)
        if isinstance(members, list):
            for m in members:
                mt = _types(m)
                if mt is None:
                    return None
                out |= mt
    if value.get("nullable") is True:
        out.add("null")
    return frozenset(out) or None


def _format(value: Any) -> Optional[str]:
    if isinstance(value, dict):
        if isinstance(value.get("resolved"), dict):
            return _format(value["resolved"])
        f = value.get("format")
        return f if isinstance(f, str) else None
    return None


def _widened(f: "Facts") -> bool:
    """Every base value is still accepted: types ⊇ and no format restriction added or changed."""
    return (f.base_types is not None and f.revision_types is not None and f.base_types <= f.revision_types
            and (f.revision_format is None or f.revision_format == f.base_format))


def _narrowed(f: "Facts") -> bool:
    """Every revision value was already allowed: types ⊆ and the base had no different format restriction."""
    return (f.base_types is not None and f.revision_types is not None and f.revision_types <= f.base_types
            and (f.base_format is None or f.base_format == f.revision_format))


@dataclass(frozen=True)
class Facts:
    change_type: Optional[str]
    direction: Optional[str]
    rule_id: str
    evidence_available: bool
    base_status: Optional[str] = None
    revision_status: Optional[str] = None
    base_required: Optional[bool] = None       # property required in its parent schema (base)
    revision_required: Optional[bool] = None
    base_types: Optional[frozenset] = None
    revision_types: Optional[frozenset] = None
    base_format: Optional[str] = None
    revision_format: Optional[str] = None
    present_items: frozenset = frozenset()

    @property
    def request(self) -> bool:
        return self.direction == "request"

    @property
    def response(self) -> bool:
        return self.direction == "response"

    def rule_has(self, *parts: str) -> bool:
        return any(p in self.rule_id for p in parts)


def facts_of(record: dict) -> Facts:
    ev = record.get("evidence") or {}
    b, r = ev.get("base") or {}, ev.get("revision") or {}
    return Facts(
        change_type=record.get("change_type"),
        direction=record.get("direction"),
        rule_id=record.get("rule_id") or "",
        evidence_available=bool(ev),
        base_status=b.get("status"),
        revision_status=r.get("status"),
        base_required=(b.get("parent") or {}).get("property_required_in_parent"),
        revision_required=(r.get("parent") or {}).get("property_required_in_parent"),
        base_types=_types(b.get("value")) if b.get("status") == "present" else None,
        revision_types=_types(r.get("value")) if r.get("status") == "present" else None,
        base_format=_format(b.get("value")),
        revision_format=_format(r.get("value")),
        present_items=frozenset(it["id"] for it in record.get("evidence_items", [])),
    )


# =========================================================================== rule table

@dataclass(frozen=True)
class Rule:
    id: str
    conditions: str
    prediction: str
    rationale: str
    evidence_used: tuple[str, ...]
    limitations: str
    confidence: str
    when: Callable[[Facts], bool] = field(repr=False, compare=False)

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "conditions": self.conditions, "prediction": self.prediction,
                "rationale": self.rationale, "evidence_used": list(self.evidence_used),
                "limitations": self.limitations, "confidence": self.confidence}


def ct(*types: str) -> Callable[[Facts], bool]:
    return lambda f: f.change_type in types


EL = ("base.element", "revision.element", "difference")
PARENT = ("base.parent", "revision.parent")
OP = ("base.operation", "revision.operation", "operations.affected")

RULES: tuple[Rule, ...] = (
    # ---- endpoints
    Rule("endpoint.removed", "change_type = endpoint_removed", B,
         "A client calling the removed operation gets an error (typically 404/405).",
         ("base.operation", "base.element", "revision.element"),
         "Ignores deprecation periods and whether the path moved elsewhere.", "high",
         ct("endpoint_removed")),
    Rule("endpoint.added", "change_type = endpoint_added", N,
         "Existing clients never call an operation that did not exist (A1).",
         ("revision.operation", "revision.element"), "None known for HTTP contracts.", "high",
         ct("endpoint_added")),
    Rule("endpoint.deprecated", "change_type = endpoint_deprecated", N,
         "Deprecation alone does not change request/response behavior.", ("revision.operation",),
         "Removal may follow later.", "high", ct("endpoint_deprecated")),
    # ---- parameters
    Rule("parameter.required_added", "change_type = required_parameter_added", B,
         "Base-conforming requests omit the new required parameter and are rejected.",
         ("revision.element", "difference"), "Servers sometimes apply defaults despite `required: true`.", "high",
         ct("required_parameter_added")),
    Rule("parameter.optional_added", "change_type = optional_parameter_added", N,
         "Requests without the new optional parameter stay valid (A1).", ("revision.element",),
         "A changed server default when the parameter is absent is invisible here.", "high",
         ct("optional_parameter_added")),
    Rule("parameter.became_required", "change_type = parameter_became_required", B,
         "Requests that omitted the previously optional parameter are now invalid.",
         ("base.element", "revision.element", "difference"), "As parameter.required_added.", "high",
         ct("parameter_became_required")),
    Rule("parameter.became_optional", "change_type = parameter_became_optional", N,
         "Requests that send the parameter stay valid.", ("difference",), "None known.", "high",
         ct("parameter_became_optional")),
    Rule("parameter.removed", "change_type = parameter_removed", P,
         "Clients still sending the parameter may be rejected (strict servers) or silently ignored.",
         ("base.element", "revision.element"),
         "Depends on server strictness for unknown parameters; path parameters removed usually imply a new path.",
         "medium", ct("parameter_removed")),
    # ---- request body properties
    Rule("request.property.required_added", "change_type = required_property_added AND direction = request", B,
         "Base-conforming request bodies lack the new required property and fail validation.",
         EL + PARENT, "A new required property inside a new optional object only matters when that object is sent.",
         "high", lambda f: f.change_type == "required_property_added" and f.request),
    Rule("request.property.optional_added", "change_type = optional_property_added AND direction = request", N,
         "Request bodies without the new optional property stay valid (A1).", EL,
         "A changed server default when the property is absent is invisible here.", "high",
         lambda f: f.change_type == "optional_property_added" and f.request),
    Rule("request.property.removed", "change_type = property_removed AND direction = request", P,
         "Clients still sending the property may be rejected by servers that disallow unknown properties, or the "
         "value may be silently ignored.", EL,
         "Depends on additionalProperties and server strictness, which the spec rarely states.", "medium",
         lambda f: f.change_type == "property_removed" and f.request),
    Rule("request.property.became_required", "change_type = property_became_required AND direction = request", B,
         "Requests that omitted the previously optional property are now invalid.", PARENT + ("difference",),
         "As request.property.required_added.", "high",
         lambda f: f.change_type == "property_became_required" and f.request),
    Rule("request.property.became_optional", "change_type = property_became_optional AND direction = request", N,
         "Requests that send the property stay valid.", PARENT + ("difference",), "None known.", "high",
         lambda f: f.change_type == "property_became_optional" and f.request),
    # ---- response body properties
    Rule("response.property.added", "change_type in {optional,required}_property_added AND direction = response", N,
         "Clients ignore unknown response properties (A2).", EL,
         "Breaks clients with strict deserialization (A2 violated).", "high",
         lambda f: f.change_type in ("optional_property_added", "required_property_added") and f.response),
    Rule("response.property.removed_required",
         "change_type = property_removed AND direction = response AND the base parent schema lists it as required "
         "(evidence) or the rule ID says 'required-property-removed'", B,
         "The base contract guaranteed the property; clients may rely on its presence.",
         ("base.element", "base.parent", "difference"), "Requiredness taken from the base parent schema.", "high",
         lambda f: f.change_type == "property_removed" and f.response and
         (f.base_required is True or f.rule_has("required-property-removed"))),
    Rule("response.property.removed_optional",
         "change_type = property_removed AND direction = response AND the property was optional in the base "
         "(evidence or rule ID 'optional-property-removed')", P,
         "Clients must not assume an optional property is present (A3), but many read it when sent.",
         ("base.element", "base.parent", "difference"), "Depends on whether clients use the value.", "medium",
         lambda f: f.change_type == "property_removed" and f.response and
         (f.base_required is False or f.rule_has("optional-property-removed"))),
    Rule("response.property.removed_unknown_requiredness",
         "change_type = property_removed AND direction = response AND requiredness unknown", P,
         "Removal of a response property can break readers; requiredness could not be established from evidence.",
         ("base.element", "difference"), "Requiredness unknown, so BREAKING cannot be ruled out.", "low",
         lambda f: f.change_type == "property_removed" and f.response),
    Rule("response.property.became_required", "change_type = property_became_required AND direction = response", N,
         "The server now guarantees the property; existing readers are unaffected.", PARENT + ("difference",),
         "None known.", "high", lambda f: f.change_type == "property_became_required" and f.response),
    Rule("response.property.became_optional", "change_type = property_became_optional AND direction = response", P,
         "Clients that assume the property is always present may fail when it is omitted (A3).",
         PARENT + ("difference",), "Correct clients (A3) are unaffected.", "high",
         lambda f: f.change_type == "property_became_optional" and f.response),
    # ---- enums
    Rule("request.enum.value_added", "change_type = enum_value_added AND direction = request", N,
         "Previously valid request values remain valid.", EL, "None known.", "high",
         lambda f: f.change_type == "enum_value_added" and f.request),
    Rule("response.enum.value_added", "change_type = enum_value_added AND direction = response", P,
         "Clients with closed enums or exhaustive switches may fail on the new value (A4).", EL,
         "Clients that tolerate unknown values are unaffected.", "high",
         lambda f: f.change_type == "enum_value_added" and f.response),
    Rule("request.enum.value_removed", "change_type = enum_value_removed AND direction = request", B,
         "Requests using the removed value are now invalid.", EL, "None known.", "high",
         lambda f: f.change_type == "enum_value_removed" and f.request),
    Rule("response.enum.value_removed", "change_type = enum_value_removed AND direction = response", N,
         "The server sends a subset of the previously documented values.", EL,
         "Clients whose logic depends on receiving that value lose a case, but none fails.", "high",
         lambda f: f.change_type == "enum_value_removed" and f.response),
    Rule("request.became_enum", "rule ID contains 'became-enum' AND direction = request", B,
         "Values outside the new enum, previously valid, are now rejected.", EL, "Unless the enum covers all "
         "values clients sent.", "medium", lambda f: f.rule_has("became-enum") and f.request),
    Rule("request.became_not_enum", "rule ID contains 'became-not-enum' AND direction = request", N,
         "All previously valid values remain valid.", EL, "None known.", "high",
         lambda f: f.rule_has("became-not-enum") and f.request),
    # ---- types
    Rule("request.type.widened",
         "change_type in {property,parameter}_type_changed AND direction = request AND revision types ⊇ base types "
         "AND no format added or changed (evidence)", N, "Every previously valid value still has an accepted type.",
         EL, "Type and format come from summarized evidence; nested schema changes are not compared.", "medium",
         lambda f: f.change_type in ("property_type_changed", "parameter_type_changed") and f.request
         and _widened(f)),
    Rule("response.type.narrowed",
         "change_type in {property,parameter}_type_changed AND direction = response AND revision types ⊆ base types "
         "AND the base had no different format (evidence; adding a format narrows)", N,
         "The server now sends a subset of the previously possible values.", EL,
         "As request.type.widened.", "medium",
         lambda f: f.change_type in ("property_type_changed", "parameter_type_changed") and f.response
         and _narrowed(f)),
    Rule("type.changed_incompatibly",
         "change_type in {property,parameter}_type_changed AND not proven widened (request) / narrowed (response)",
         B, "A previously valid value or response no longer matches the declared type.", EL,
         "When type sets could not be extracted this is the guideline default, not a proven incompatibility.",
         "medium", ct("property_type_changed", "parameter_type_changed")),
    # ---- constraints
    Rule("request.constraint.tightened",
         "change_type in {constraint_tightened, max_length_decreased, pattern_tightened} AND direction = request", B,
         "Some previously valid request values are now rejected.", EL,
         "Only breaks clients that actually send values in the removed range.", "high",
         lambda f: f.change_type in ("constraint_tightened", "max_length_decreased", "pattern_tightened")
         and f.request),
    Rule("response.constraint.tightened",
         "change_type in {constraint_tightened, max_length_decreased, pattern_tightened} AND direction = response",
         N, "Responses stay within the previously documented range.", EL, "None known.", "high",
         lambda f: f.change_type in ("constraint_tightened", "max_length_decreased", "pattern_tightened")
         and f.response),
    Rule("request.constraint.relaxed", "change_type = constraint_relaxed AND direction = request", N,
         "Previously valid request values remain valid.", EL, "None known.", "high",
         lambda f: f.change_type == "constraint_relaxed" and f.request),
    Rule("response.constraint.relaxed", "change_type = constraint_relaxed AND direction = response", P,
         "Clients that validate or size buffers by the old bounds may reject new responses.", EL,
         "Most clients do not validate responses.", "medium",
         lambda f: f.change_type == "constraint_relaxed" and f.response),
    Rule("pattern.changed", "change_type = pattern_changed", P,
         "Whether the new pattern accepts all old values cannot be decided syntactically.", EL,
         "Regex inclusion is not checked.", "low", ct("pattern_changed")),
    Rule("default.changed", "change_type = default_value_changed", P,
         "Clients relying on the old default get different behavior without failing validation.", EL,
         "Impact depends on use.", "medium", ct("default_value_changed")),
    # ---- nullability, readOnly / writeOnly
    Rule("response.became_nullable", "rule ID contains 'became-nullable' AND direction = response", P,
         "Clients assuming a non-null value may fail on null.", EL, "Tolerant clients unaffected.", "high",
         lambda f: f.rule_has("became-nullable") and f.response),
    Rule("request.became_nullable", "rule ID contains 'became-nullable' AND direction = request", N,
         "Previously valid (non-null) values stay valid.", EL, "None known.", "high",
         lambda f: f.rule_has("became-nullable") and f.request),
    Rule("request.became_not_nullable", "rule ID contains 'became-not-nullable' AND direction = request", B,
         "Requests sending null are now invalid.", EL, "Only if clients sent null.", "medium",
         lambda f: f.rule_has("became-not-nullable") and f.request),
    Rule("response.became_not_nullable", "rule ID contains 'became-not-nullable' AND direction = response", N,
         "The server sends a subset of previous values.", EL, "None known.", "high",
         lambda f: f.rule_has("became-not-nullable") and f.response),
    Rule("readonly.removed", "rule ID contains 'became-not-read-only'", N,
         "Requests may now also send the property; responses are unchanged in shape.", EL,
         "Clients that previously sent the property and relied on it being ignored could see new effects.",
         "medium", lambda f: f.rule_has("became-not-read-only")),
    Rule("request.became_read_only", "rule ID contains 'became-read-only' AND direction = request", P,
         "Clients sending the property may now have it ignored or rejected.", EL, "Server-dependent.", "medium",
         lambda f: f.rule_has("became-read-only") and f.request),
    Rule("response.became_write_only", "rule ID contains 'became-write-only' AND direction = response", P,
         "The property may no longer be returned; readers relying on it lose data.", EL, "Tolerant readers "
         "unaffected.", "medium", lambda f: f.rule_has("became-write-only") and f.response),
    Rule("writeonly.removed", "rule ID contains 'became-not-write-only'", N,
         "The property may now also appear in responses (ignored by A2 clients).", EL, "None known.", "medium",
         lambda f: f.rule_has("became-not-write-only")),
    # ---- composition (allOf / anyOf / oneOf)
    Rule("request.alternatives.removed", "rule ID contains 'any-of-removed' or 'one-of-removed' AND direction = "
         "request", B, "Requests matching a removed alternative are now invalid.", EL,
         "Unless the removed alternative was never used.", "medium",
         lambda f: f.rule_has("any-of-removed", "one-of-removed") and f.request),
    Rule("request.alternatives.added", "rule ID contains 'any-of-added' or 'one-of-added' AND direction = request",
         N, "Previously valid requests still match an alternative.", EL,
         "oneOf: a previously valid value matching two alternatives would become invalid (not checked).", "medium",
         lambda f: f.rule_has("any-of-added", "one-of-added") and f.request),
    Rule("response.alternatives.removed", "rule ID contains 'any-of-removed' or 'one-of-removed' AND direction = "
         "response", N, "The server sends a subset of previous shapes.", EL, "None known.", "medium",
         lambda f: f.rule_has("any-of-removed", "one-of-removed") and f.response),
    Rule("response.alternatives.added", "rule ID contains 'any-of-added' or 'one-of-added' AND direction = "
         "response", P, "Clients handling only the old shapes may fail on a new variant (A4-like).", EL,
         "Tolerant or discriminator-aware clients may be unaffected.", "high",
         lambda f: f.rule_has("any-of-added", "one-of-added") and f.response),
    Rule("allof.changed", "rule ID contains 'all-of-added' or 'all-of-removed'", P,
         "Restructuring allOf changes the effective schema; impact depends on the merged result and the "
         "deserializer.", EL + ("difference",),
         "The merged schema is not computed; a swap of structurally identical components is often harmless.",
         "low", lambda f: f.rule_has("all-of-added", "all-of-removed")),
    # ---- responses, media types, security, components
    Rule("response.status.added", "change_type = response_status_added", P,
         "Clients may not handle the new status code (A4).", ("revision.element",) + OP,
         "A new error status for a condition that previously produced another error is usually harmless.",
         "medium", ct("response_status_added")),
    Rule("response.status.success_removed",
         "change_type = response_status_removed AND rule ID names a success status", B,
         "Clients expecting the documented success response receive something else.", ("base.element",) + OP,
         "The operation may now return another success code with the same body.", "medium",
         lambda f: f.change_type == "response_status_removed" and f.rule_has("-success-")
         and not f.rule_has("non-success")),
    Rule("response.status.non_success_removed",
         "change_type = response_status_removed AND rule ID names a non-success status", N,
         "Fewer documented error codes; clients handling them are unaffected.", ("base.element",) + OP,
         "The error condition may now surface with another code.", "medium",
         lambda f: f.change_type == "response_status_removed"),
    Rule("media_type.added", "change_type = media_type_added", N,
         "Existing clients keep using the previously supported media types.", ("revision.element",) + OP,
         "Clients sending no Accept header could receive the new type.", "medium", ct("media_type_added")),
    Rule("media_type.removed", "change_type = media_type_removed", B,
         "Clients using the removed media type are no longer served.", ("base.element",) + OP, "None known.",
         "high", ct("media_type_removed")),
    Rule("security.added", "change_type in {security_scope_added, security_requirement_added}", B,
         "Existing credentials may lack the new scope or requirement and be rejected.",
         ("difference", "base.element", "revision.element"),
         "When a scope is renamed (added + removed together) tokens issued with the old scope may still work.",
         "medium", ct("security_scope_added", "security_requirement_added")),
    Rule("security.removed", "change_type in {security_scope_removed, security_requirement_removed}", N,
         "Existing credentials remain sufficient.", ("difference", "base.element", "revision.element"),
         "A removed scope that is replaced by another is covered by security.added.", "medium",
         ct("security_scope_removed", "security_requirement_removed")),
    Rule("component.schema_changed", "rule ID starts with 'api-schema-' (component-level change, no operation)", N,
         "A component not reachable from any operation does not change the wire contract.",
         ("base.element", "revision.element"),
         "Generated SDK types may change (compile-time effect on clients), which this rule does not count.",
         "medium", lambda f: f.rule_id.startswith("api-schema-")),
)

DIRECTIONAL_TYPES = frozenset({
    "required_property_added", "optional_property_added", "property_removed", "property_became_required",
    "property_became_optional", "enum_value_added", "enum_value_removed", "constraint_tightened",
    "constraint_relaxed", "max_length_decreased", "pattern_tightened",
})


def ruleset_fingerprint() -> str:
    canon = json.dumps({"version": RULESET_VERSION, "rules": [r.describe() for r in RULES]}, sort_keys=True)
    return hashlib.sha256(canon.encode()).hexdigest()


def classify(record: dict) -> dict[str, Any]:
    """Returns {prediction (None = abstain), rule, rationale, evidence_references, confidence, abstain_reason}."""
    f = facts_of(record)
    for rule in RULES:
        if rule.when(f):
            refs = list(dict.fromkeys(e for e in rule.evidence_used if e in f.present_items))
            return {"prediction": rule.prediction, "rule": rule.id, "rationale": rule.rationale,
                    "evidence_references": refs, "confidence": rule.confidence,
                    "limitations": rule.limitations, "abstain_reason": None,
                    "facts": {"change_type": f.change_type, "direction": f.direction,
                              "base_required": f.base_required, "revision_required": f.revision_required,
                              "base_types": sorted(f.base_types) if f.base_types else None,
                              "revision_types": sorted(f.revision_types) if f.revision_types else None,
                              "base_format": f.base_format, "revision_format": f.revision_format}}
    if f.direction is None and f.change_type in DIRECTIONAL_TYPES:
        reason = "direction_unknown"
    else:
        reason = "no_rule_matched"
    return {"prediction": None, "rule": None, "rationale": None, "evidence_references": [], "confidence": None,
            "limitations": None, "abstain_reason": reason,
            "facts": {"change_type": f.change_type, "direction": f.direction}}


def rules_markdown() -> str:
    lines = [
        "# Structured compatibility rules (" + RULESET_VERSION + ")",
        "",
        "> Generated from `src/api_sentinel/analysis/rules.py` by `python -m api_sentinel.analysis rules-doc`. "
        "Do not edit by hand.",
        f"> Fingerprint: `{ruleset_fingerprint()}`. Rules are tried in order; the first match wins; no match "
        "means abstain.",
        "> Inputs: taxonomy change type, direction, oasdiff rule-ID facets (what changed) and resolved spec "
        "evidence. **oasdiff severity is never used.**",
        "",
        "| # | Rule | Conditions | Prediction | Rationale | Evidence used | Known limitations | Confidence |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(RULES, 1):
        cells = [str(i), f"`{r.id}`", r.conditions, f"`{r.prediction}`", r.rationale,
                 ", ".join(f"`{e}`" for e in r.evidence_used), r.limitations, r.confidence]
        lines.append("| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |")
    lines += ["", "Abstention reasons: `direction_unknown` (a direction-dependent change without a request/response "
              "side) and `no_rule_matched`.", "",
              "These rules are a separate approach from the oasdiff severity reference baseline "
              "(`oasdiff_severity_semantic`, docs/EXPERIMENT_METHODOLOGY.md §3), which maps the diff tool's level "
              "and is never ground truth. Rules are frozen before final evaluation; changes may only be motivated by "
              "development records.", ""]
    return "\n".join(lines)
