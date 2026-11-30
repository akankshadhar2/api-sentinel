"""PROPOSED shared schema for a base/revision OpenAPI spec pair. See docs/SCHEMAS.md."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .change import PAIR_ID_PATTERN


class SpecPair(BaseModel):
    """Two versions of one API, compared base -> revision.

    Proposed on-disk layout (owned by the dataset workstream):
        data/specs/<pair_id>/base.yaml
        data/specs/<pair_id>/revision.yaml
        data/specs/<pair_id>/pair.yaml      <- this model, serialized
    """

    model_config = ConfigDict(extra="forbid")

    pair_id: str = Field(pattern=PAIR_ID_PATTERN, description="Stable slug, e.g. 'stripe-2024-06-20--2024-09-30'")
    base_path: str = Field(description="Repo-relative path to the older spec (YAML or JSON)")
    revision_path: str = Field(description="Repo-relative path to the newer spec")
    api_name: Optional[str] = None
    base_version: Optional[str] = Field(default=None, description="info.version or release tag of the base")
    revision_version: Optional[str] = None
    source_url: Optional[str] = Field(default=None, description="Where the specs were obtained")
    license: Optional[str] = Field(default=None, description="License of the spec files (SPDX id if known)")
    notes: Optional[str] = None

    @field_validator("base_path", "revision_path")
    @classmethod
    def _relative_path(cls, v: str) -> str:
        if v.startswith("/") or "\\" in v or ".." in v.split("/"):
            raise ValueError("paths must be repo-relative POSIX paths without '..'")
        return v
