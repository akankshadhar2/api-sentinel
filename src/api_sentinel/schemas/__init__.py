"""Shared data contracts between API Sentinel workstreams.

STATUS: PROPOSAL (schema version 0.1-draft). Under review by the dataset and
test-generation owners. Do not depend on these from other modules until the review is
done. See docs/SCHEMAS.md.
"""

from .change import (
    CHANGE_ID_SCHEME,
    SCHEMA_VERSION,
    ChangeRecord,
    ChangeSource,
    ChangeType,
    Direction,
    GoldLabel,
    HttpMethod,
    LabeledChangeRecord,
    Location,
    Operation,
    ToolSeverity,
)
from .spec_pair import SpecPair

__all__ = [
    "CHANGE_ID_SCHEME", "SCHEMA_VERSION",
    "ChangeRecord", "ChangeSource", "ChangeType", "Direction", "GoldLabel", "HttpMethod",
    "LabeledChangeRecord", "Location", "Operation", "SpecPair", "ToolSeverity",
]
