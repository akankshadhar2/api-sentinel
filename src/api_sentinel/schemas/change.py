"""PROPOSED shared schema for a single detected API change. See docs/SCHEMAS.md.

Field names match the existing dataset convention (data/README.md) and the names the
experiment runner reads (``CONTEXT_FIELDS`` in experiments/runner.py and
``PROMPT_FIELDS`` in experiments/prompts.py), so records validated here load unchanged
in the existing runner.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

SCHEMA_VERSION = "0.1-draft"

# Identifier of the change-ID algorithm (see docs/SCHEMAS.md, "Change IDs"). Records written by
# the analysis pipeline carry id_scheme="v1". Hand-written records (e.g. data/sample/v0.1)
# carry no id_scheme, and their change_id only has to be unique within its split.
CHANGE_ID_SCHEME = "v1"

_SLUG = r"[A-Za-z0-9][A-Za-z0-9._-]*"
PAIR_ID_PATTERN = rf"^{_SLUG}$"
CHANGE_ID_PATTERN = re.compile(rf"^(?P<pair>{_SLUG})#(?P<suffix>[A-Za-z0-9._-]+)$")


class ChangeType(str, Enum):
    """Normalized change taxonomy (v1 draft).

    Values marked (v0.1) already appear in data/sample/v0.1 and must be kept, because published
    datasets are immutable. ``direction`` says whether a property change is in a request or a
    response, so property types are not duplicated per direction.
    """

    # Endpoints
    ENDPOINT_ADDED = "endpoint_added"                          # (v0.1)
    ENDPOINT_REMOVED = "endpoint_removed"                      # (v0.1)
    ENDPOINT_DEPRECATED = "endpoint_deprecated"

    # Parameters (path / query / header / cookie)
    OPTIONAL_PARAMETER_ADDED = "optional_parameter_added"      # (v0.1)
    REQUIRED_PARAMETER_ADDED = "required_parameter_added"
    PARAMETER_REMOVED = "parameter_removed"
    PARAMETER_BECAME_REQUIRED = "parameter_became_required"
    PARAMETER_BECAME_OPTIONAL = "parameter_became_optional"
    PARAMETER_TYPE_CHANGED = "parameter_type_changed"          # (v0.1)

    # Schema properties (request or response body; see `direction`)
    OPTIONAL_PROPERTY_ADDED = "optional_property_added"        # (v0.1)
    REQUIRED_PROPERTY_ADDED = "required_property_added"        # (v0.1)
    PROPERTY_REMOVED = "property_removed"                      # (v0.1)
    PROPERTY_BECAME_REQUIRED = "property_became_required"
    PROPERTY_BECAME_OPTIONAL = "property_became_optional"
    PROPERTY_TYPE_CHANGED = "property_type_changed"            # (v0.1)

    # Enumerations
    ENUM_VALUE_ADDED = "enum_value_added"                      # (v0.1)
    ENUM_VALUE_REMOVED = "enum_value_removed"

    # Validation constraints
    PATTERN_TIGHTENED = "pattern_tightened"                    # (v0.1)
    PATTERN_CHANGED = "pattern_changed"        # direction of the change unknown (oasdiff cannot tell)
    MAX_LENGTH_DECREASED = "max_length_decreased"              # (v0.1)
    CONSTRAINT_TIGHTENED = "constraint_tightened"  # other min/max/length/items constraints, narrower
    CONSTRAINT_RELAXED = "constraint_relaxed"      # other min/max/length/items constraints, wider
    DEFAULT_VALUE_CHANGED = "default_value_changed"            # (v0.1)

    # Responses and media types
    RESPONSE_STATUS_ADDED = "response_status_added"            # (v0.1)
    RESPONSE_STATUS_REMOVED = "response_status_removed"
    MEDIA_TYPE_ADDED = "media_type_added"
    MEDIA_TYPE_REMOVED = "media_type_removed"

    # Security
    SECURITY_SCOPE_ADDED = "security_scope_added"              # (v0.1)
    SECURITY_SCOPE_REMOVED = "security_scope_removed"
    SECURITY_REQUIREMENT_ADDED = "security_requirement_added"
    SECURITY_REQUIREMENT_REMOVED = "security_requirement_removed"

    # Anything the taxonomy mapping does not cover yet (always logged, never silently dropped)
    OTHER = "other"


class Direction(str, Enum):
    """Which side of the client/server contract the change affects (v0.1 values)."""

    REQUEST = "request"
    RESPONSE = "response"
    PARAMETER = "parameter"
    SECURITY = "security"
    GLOBAL = "global"


class ToolSeverity(str, Enum):
    """oasdiff's own level. Kept as a feature for the reference baseline; never shown to the LLM."""

    ERR = "ERR"
    WARN = "WARN"
    INFO = "INFO"


class ChangeSource(str, Enum):
    OASDIFF = "oasdiff"
    CUSTOM = "custom"


class GoldLabel(str, Enum):
    """Default label set. Matches the experiment runner's default ``method.labels``."""

    BREAKING = "BREAKING"
    POTENTIALLY_BREAKING = "POTENTIALLY_BREAKING"
    NON_BREAKING = "NON_BREAKING"


HttpMethod = Literal["GET", "PUT", "POST", "DELETE", "OPTIONS", "HEAD", "PATCH", "TRACE"]


class Operation(BaseModel):
    """The HTTP operation a change belongs to. Absent for spec-wide changes (e.g. global security)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    method: HttpMethod
    path: str = Field(pattern=r"^/", description="Path template as written in the spec, e.g. /pets/{petId}")
    operation_id: Optional[str] = None


class Location(BaseModel):
    """Where inside the operation the change is. All fields optional; an empty Location is valid.

    ``section`` values used so far: requestBody, response, parameter, security, path.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    section: Optional[str] = None
    status: Optional[str] = Field(default=None, description="Response status code as a string, e.g. '200'")
    media_type: Optional[str] = None
    parameter_in: Optional[Literal["path", "query", "header", "cookie"]] = None
    parameter_name: Optional[str] = None
    json_pointer: Optional[str] = Field(default=None, description="RFC 6901 pointer within the schema")


class ChangeRecord(BaseModel):
    """One normalized API change between a base and a revision spec. Unlabeled."""

    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    change_id: str = Field(description="'<pair_id>#<suffix>'; unique within a dataset split")
    pair_id: str = Field(pattern=PAIR_ID_PATTERN)
    source: ChangeSource
    rule_id: str = Field(min_length=1, description="oasdiff check id, or 'custom:<rule-name>'")
    operation: Optional[Operation] = None
    location: Location = Field(default_factory=Location)
    change_type: ChangeType
    direction: Direction
    before: Optional[JsonValue] = Field(default=None, description="The changed element in the base spec, if known")
    after: Optional[JsonValue] = Field(default=None, description="The changed element in the revision, if known")
    message: Optional[str] = Field(default=None, description="Human-readable description (oasdiff 'text')")
    tool_severity: Optional[ToolSeverity] = None

    # Additions to the v0.1 convention. All optional, so existing data stays valid.
    id_scheme: Optional[str] = Field(default=None, description="Change-ID algorithm, e.g. 'v1'; null if hand-assigned")
    oasdiff_fingerprint: Optional[str] = Field(
        default=None,
        pattern=r"^[0-9a-f]{12}$",
        description="oasdiff 'fingerprint' (12 hex). Part of the change-ID key for oasdiff findings; see docs/SCHEMAS.md",
    )
    attributes: dict[str, JsonValue] = Field(
        default_factory=dict, description="Extra tool output kept for traceability (e.g. oasdiff 'section', 'source')"
    )

    @model_validator(mode="after")
    def _check_change_id(self) -> "ChangeRecord":
        m = CHANGE_ID_PATTERN.match(self.change_id)
        if not m:
            raise ValueError(f"change_id {self.change_id!r} must look like '<pair_id>#<suffix>'")
        if m.group("pair") != self.pair_id:
            raise ValueError(f"change_id {self.change_id!r} does not start with pair_id {self.pair_id!r}")
        return self

    @model_validator(mode="after")
    def _check_rule_id_source(self) -> "ChangeRecord":
        is_custom = self.rule_id.startswith("custom:")
        if (self.source == ChangeSource.CUSTOM.value) != is_custom:
            raise ValueError("rule_id must start with 'custom:' exactly when source == 'custom'")
        return self


class LabeledChangeRecord(ChangeRecord):
    """A ChangeRecord with a gold label: the line format of data/<name>/<version>/<split>.jsonl."""

    gold_label: GoldLabel
