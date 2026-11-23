"""Deterministic mapping from oasdiff rule IDs to the draft ChangeType taxonomy (docs/SCHEMAS.md).

Mapping order: explicit rule-ID patterns first; then, for constraint rules only, the `effect` field of the
oasdiff checks catalog (narrows/widens). Anything else maps to None ("not reliably inferable") and the
candidate is flagged for manual review. Direction comes from the catalog's `direction` field.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

# (regex on rule id, change_type). First match wins. Values are ChangeType values from api_sentinel.schemas.
RULES: list[tuple[str, str]] = [
    (r"^endpoint-added$", "endpoint_added"),
    (r"^(api-path-removed|api-removed)-", "endpoint_removed"),
    (r"^endpoint-deprecated", "endpoint_deprecated"),
    (r"^(new-required-request-(default-)?parameter|new-request-path-parameter|new-required-request-header-property)", "required_parameter_added"),
    (r"^new-optional-request-(default-)?parameter", "optional_parameter_added"),
    (r"^request-parameter-removed", "parameter_removed"),
    (r"^request-parameter-became-required$", "parameter_became_required"),
    (r"^request-parameter-became-optional$", "parameter_became_optional"),
    (r"^request-parameter-(property-)?type-(changed|generalized|specialized)$", "parameter_type_changed"),
    (r"enum-value-added$", "enum_value_added"),
    (r"enum-value-removed$", "enum_value_removed"),
    (r"default-value-(added|changed|removed)$", "default_value_changed"),
    (r"pattern-added$", "pattern_tightened"),
    (r"pattern-changed$", "pattern_changed"),
    (r"pattern-(removed|generalized)$", "constraint_relaxed"),
    (r"max-length-decreased$", "max_length_decreased"),
    (r"^(new-required-request-property|response-required-property-added)$", "required_property_added"),
    (r"^(new-optional-request-property|response-optional-property-added)$", "optional_property_added"),
    (r"^(request|response)-.*property-removed$", "property_removed"),
    (r"property-became-required$", "property_became_required"),
    (r"property-became-optional$", "property_became_optional"),
    (r"^(request|response)-(body|property)-type-(changed|generalized|specialized)$", "property_type_changed"),
    (r"^response-(non-)?success-status-added$", "response_status_added"),
    (r"^response-(non-)?success-status-removed$", "response_status_removed"),
    (r"^(request-body|response)-media-type-added$", "media_type_added"),
    (r"^(request-body|response)-media-type-removed$", "media_type_removed"),
    (r"scope-added$", "security_scope_added"),
    (r"scope-removed$", "security_scope_removed"),
    (r"^api-(global-)?security-added$", "security_requirement_added"),
    (r"^api-(global-)?security-removed$", "security_requirement_removed"),
]
_COMPILED = [(re.compile(p), t) for p, t in RULES]


@lru_cache(maxsize=4)
def load_catalog(path: str) -> dict[str, dict]:
    return {c["id"]: c for c in json.loads(Path(path).read_text())}


def map_change_type(rule_id: str, catalog: dict[str, dict]) -> tuple[Optional[str], Optional[str]]:
    """Return (change_type, source) where source is 'rule_id_pattern', 'checks_effect' or None."""
    for rx, ctype in _COMPILED:
        if rx.search(rule_id):
            return ctype, "rule_id_pattern"
    meta = catalog.get(rule_id, {})
    if meta.get("kind") == "constraints":
        if meta.get("effect") == "narrows":
            return "constraint_tightened", "checks_effect"
        if meta.get("effect") == "widens":
            return "constraint_relaxed", "checks_effect"
    return None, None


def direction_of(rule_id: str, catalog: dict[str, dict]) -> str:
    d = catalog.get(rule_id, {}).get("direction")
    return d if d in ("request", "response") else "other"


def area_of(rule_id: str, catalog: dict[str, dict]) -> Optional[str]:
    return catalog.get(rule_id, {}).get("area")
