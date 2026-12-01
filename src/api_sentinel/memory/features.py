"""Deterministic features of a change, used to index and retrieve similar past cases.

Retrieval must be explainable and reproducible, so it uses structured features (change type, direction, location)
plus a small bag of words, not embeddings from a paid API. Direction is normalized with Workstream 2's mapping
(``parameter`` -> ``request``; ``security``/``global`` -> none), the mapping agreed with Workstream 1.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from api_sentinel.schemas import ChangeRecord
from api_sentinel.test_generation.impact_adapter import analysis_direction

# Change types grouped into families; a family match is partial evidence of similarity.
FAMILIES: dict[str, str] = {
    "endpoint_added": "endpoint", "endpoint_removed": "endpoint", "endpoint_deprecated": "endpoint",
    "optional_parameter_added": "parameter", "required_parameter_added": "parameter",
    "parameter_removed": "parameter", "parameter_became_required": "parameter",
    "parameter_became_optional": "parameter", "parameter_type_changed": "parameter",
    "optional_property_added": "property", "required_property_added": "property", "property_removed": "property",
    "property_became_required": "property", "property_became_optional": "property",
    "property_type_changed": "property",
    "enum_value_added": "enum", "enum_value_removed": "enum",
    "pattern_tightened": "constraint", "pattern_changed": "constraint", "max_length_decreased": "constraint",
    "constraint_tightened": "constraint", "constraint_relaxed": "constraint", "default_value_changed": "constraint",
    "response_status_added": "response", "response_status_removed": "response",
    "media_type_added": "response", "media_type_removed": "response",
    "security_scope_added": "security", "security_scope_removed": "security",
    "security_requirement_added": "security", "security_requirement_removed": "security",
}

_STOP = frozenset("a an and are as at be by for from in is it of on or the to with this that was were".split())
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*")


def family(change_type: str) -> str:
    return FAMILIES.get(change_type, "other")


def tokenize(text: str) -> list[str]:
    """Lower-case words, with camelCase and snake_case split, stop words and 1-letter words removed."""
    out = []
    for word in _WORD.findall(_CAMEL.sub(" ", text or "").replace("_", " ")):
        w = word.lower()
        if len(w) > 1 and w not in _STOP:
            out.append(w)
    return out


def _value(x: Any) -> Any:
    return getattr(x, "value", x)


def _text_of(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, sort_keys=True)


def change_features(change: ChangeRecord) -> dict[str, Any]:
    """Structured features plus the token list used for the lexical part of the similarity."""
    op, loc = change.operation, change.location
    path = op.path if op else ""
    text = " ".join([
        change.message or "", path, loc.parameter_name or "", loc.json_pointer or "",
        _text_of(change.before), _text_of(change.after),
    ])
    return {
        "change_type": _value(change.change_type),
        "family": family(_value(change.change_type)),
        "direction": analysis_direction(change),
        "method": op.method if op else None,
        "path": path or None,
        "section": loc.section,
        "parameter_in": loc.parameter_in,
        "status": loc.status,
        "tokens": tokenize(text),
    }


def describe(features: dict[str, Any]) -> str:
    """One-line human-readable summary used in prompts and reports."""
    where = " ".join(x for x in (features.get("method"), features.get("path")) if x) or "(no operation)"
    direction: Optional[str] = features.get("direction")
    return f"{features['change_type']} ({direction or 'n/a'}) on {where}"
