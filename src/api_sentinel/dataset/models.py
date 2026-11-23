"""Dataset-specific Pydantic models: source config, frozen selection, provenance, raw-finding index,
semantic candidate changes, collection log rows and annotation rows.

These do NOT replace the shared draft schemas in ``api_sentinel.schemas``. The relationship and
proposed schema changes are documented in docs/PILOT_REPORT.md ("Proposed shared-schema changes").
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

SLUG = r"^[a-z0-9][a-z0-9._-]*$"
SHA40 = r"^[0-9a-f]{40}$"
SHA256 = r"^[0-9a-f]{64}$"

HistoryType = Literal["release", "monthly_snapshot"]
GoldLabel = Literal["BREAKING", "POTENTIALLY_BREAKING", "NON_BREAKING"]

# Volatile fields differ between runs by nature; idempotency checks ignore them (store.py).
VOLATILE_KEYS = frozenset({"retrieved_at", "runtime_s", "discovered_at", "generated_at"})


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- configuration

class PreprocessConfig(_Strict):
    kind: Literal["bundle_redocly", "convert_swagger2openapi"]
    entry: Optional[str] = Field(default=None, description="Entry file inside spec_path (bundle only)")


class SourceConfig(_Strict):
    identity: str = Field(pattern=SLUG, description="One API product, e.g. 'twilio-api-v2010'")
    vendor: str = Field(pattern=SLUG, description="Vendor family = split group")
    title: str
    repo: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    spec_path: str = Field(description="File path, or directory path when preprocessing bundles it")
    spec_kind: Literal["file", "directory"] = "file"
    format: Literal["openapi3", "swagger2"]
    history: HistoryType
    tag_pattern: Optional[str] = Field(default=None, description="Regex for release tags (history=release)")
    months: list[str] = Field(default_factory=list, description="YYYY-MM snapshots (history=monthly_snapshot)")
    max_candidates: int = Field(ge=1, description="Max consecutive candidate pairs examined (newest first)")
    max_included: int = Field(default=3, ge=1)
    preprocessing: list[PreprocessConfig] = Field(default_factory=list)
    oasdiff_args: list[str] = Field(default_factory=list, description="Extra documented oasdiff flags for this source")
    expected_license: str
    notes: str = ""


class ToolPins(_Strict):
    oasdiff: str
    redocly_cli: str
    swagger2openapi: str


class PilotConfig(_Strict):
    dataset: str
    version: str
    tools: ToolPins
    sources: list[SourceConfig]

    @field_validator("sources")
    @classmethod
    def _unique(cls, v: list[SourceConfig]) -> list[SourceConfig]:
        ids = [s.identity for s in v]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate source identity")
        return v


# --------------------------------------------------------------------------- frozen selection

class CandidateVersion(_Strict):
    ref: str = Field(description="Tag name, or YYYY-MM for monthly snapshots")
    ref_type: Literal["tag", "monthly_snapshot"]
    commit_sha: str = Field(pattern=SHA40)
    commit_date: str
    object_sha: str = Field(pattern=SHA40, description="git blob (file) or tree (directory) SHA of spec_path")


class IdentitySelection(_Strict):
    identity: str
    versions: list[CandidateVersion] = Field(description="Chronological, oldest first")
    rule: str = Field(description="Human-readable selection rule applied")


class Selection(_Strict):
    dataset: str
    version: str
    discovered_at: str
    identities: list[IdentitySelection]


# --------------------------------------------------------------------------- provenance

class PreprocessStep(_Strict):
    kind: str
    tool: str
    tool_version: str
    command: list[str]
    input_sha256: str = Field(pattern=SHA256)
    output_sha256: str = Field(pattern=SHA256)
    runtime_s: float


class SpecVersion(_Strict):
    ref: str
    ref_type: str
    commit_sha: str = Field(pattern=SHA40)
    commit_date: str
    path: str
    object_sha: str = Field(pattern=SHA40)
    source_url: str
    download_url: str
    retrieved_at: str
    original_sha256: str = Field(pattern=SHA256, description="Bytes as downloaded (file or source tarball)")
    original_size: int
    preprocessing: list[PreprocessStep] = Field(default_factory=list)
    analyzed_file: str = Field(description="Path (relative to the dataset root) of the file given to oasdiff")
    analyzed_sha256: str = Field(pattern=SHA256)
    canonical_sha256: str = Field(pattern=SHA256, description="SHA-256 of canonical JSON (sorted keys)")
    spec_version: str = Field(description="openapi/swagger field of the analyzed file")
    info_version: Optional[str] = None
    validation: dict[str, JsonValue]


class LicenseEvidence(_Strict):
    spdx: str
    license_path: str
    license_blob_sha: str = Field(pattern=SHA40, description="LICENSE blob at the revision commit")
    license_url: str
    detected_by: str = "GitHub license API (repos/{repo}/license) + LICENSE blob at revision commit"


class OasdiffRun(_Strict):
    version: str
    command: list[str]
    exit_code: int
    runtime_s: float
    raw_output_file: str = Field(description="gzip-compressed verbatim oasdiff stdout")
    raw_output_sha256: str = Field(pattern=SHA256, description="SHA-256 of the UNCOMPRESSED oasdiff stdout")
    raw_output_gz_sha256: str = Field(pattern=SHA256)
    n_findings: int
    by_level: dict[str, int]


class ProvenanceManifest(_Strict):
    schema_version: Literal["pilot-provenance-0.1"] = "pilot-provenance-0.1"
    pair_id: str = Field(pattern=SLUG)
    dataset: str
    dataset_version: str
    vendor: str
    api_identity: str
    split_group: str
    repo: str
    history_type: HistoryType
    selection_rule: str
    base: SpecVersion
    revision: SpecVersion
    license: LicenseEvidence
    oasdiff: OasdiffRun
    normalization: dict[str, JsonValue]
    inclusion: dict[str, JsonValue]


# --------------------------------------------------------------------------- findings & changes

class RawFindingRef(_Strict):
    """Index entry pointing into the verbatim oasdiff output (which is never altered)."""

    raw_finding_id: str
    pair_id: str
    index: int = Field(ge=0, description="Position in the oasdiff JSON array")
    rule_id: str
    level: int
    operation: Optional[str] = None
    path: Optional[str] = None
    fingerprint: Optional[str] = None


class AffectedOperation(_Strict):
    method: Optional[str]
    path: Optional[str]
    operation_id: Optional[str] = None
    raw_finding_id: str


class SemanticChange(_Strict):
    schema_version: Literal["pilot-candidate-0.1"] = "pilot-candidate-0.1"
    candidate_id: str
    pair_id: str
    vendor: str
    api_identity: str
    rule_id: str
    candidate_scope: Literal["contract", "metadata"] = Field(
        description="metadata = documentation-only finding (api-version-changed, api-tag-*); kept, not queued for annotation")
    change_type: Optional[str] = Field(description="Taxonomy value; null when not reliably inferable")
    change_type_source: Optional[str] = None
    direction: Literal["request", "response", "other"]
    oasdiff_level: int = Field(description="FEATURE ONLY (1=INFO,2=WARN,3=ERR). Never a gold label.")
    oasdiff_severity: Literal["INFO", "WARN", "ERR"]
    raw_finding_ids: list[str] = Field(min_length=1)
    affected_operations: list[AffectedOperation] = Field(min_length=1)
    messages: list[str]
    grouping: dict[str, JsonValue] = Field(description="method, confidence, evidence")
    evidence: dict[str, JsonValue] = Field(description="Spec locations/values found; empty when not resolvable")
    needs_manual_review: bool
    review_reasons: list[str]


# --------------------------------------------------------------------------- log & annotation

class CollectionLogRow(_Strict):
    api_identity: str
    vendor: str
    pair_id: str
    base_ref: str
    base_commit: str
    revision_ref: str
    revision_commit: str
    status: Literal["included", "excluded"]
    reason: str
    n_raw_findings: Optional[int] = None
    n_semantic_changes: Optional[int] = None
    detail: str = ""


ANNOTATION_FIELDS = (
    "gold_label", "rationale", "evidence_base", "evidence_revision",
    "affected_client_behavior", "failure_mode", "confidence", "ambiguity_notes",
    "annotator", "annotated_at",
)


class AnnotationRow(_Strict):
    """One row of the annotation template. Context fields are prefilled; annotation fields start empty.

    oasdiff severity is deliberately NOT included (annotators are blind to the tool verdict).
    """

    candidate_id: str
    pair_id: str
    api_identity: str
    vendor: str
    rule_id: str
    change_type: Optional[str]
    direction: str
    messages: list[str] = Field(description="Up to 3 representative oasdiff messages; all are in candidate_changes")
    n_distinct_messages: int
    affected_operations: list[str] = Field(description="First 20 'METHOD path'; full list in candidate_changes")
    n_affected_operations: int
    auto_evidence: dict[str, Any]
    needs_manual_review: bool
    review_reasons: list[str]
    review_status: Literal["unreviewed", "annotated", "adjudicated"] = "unreviewed"
    gold_label: Optional[GoldLabel] = None
    rationale: str = ""
    evidence_base: str = ""
    evidence_revision: str = ""
    affected_client_behavior: str = ""
    failure_mode: str = ""
    confidence: Optional[Literal["low", "medium", "high"]] = None
    ambiguity_notes: str = ""
    annotator: str = ""
    annotated_at: str = ""
