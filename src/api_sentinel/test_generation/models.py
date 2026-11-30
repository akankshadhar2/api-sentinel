"""Data contracts for regression-test generation, validation and execution (Workstream 2).

STATUS: PROPOSAL (schema version 0.1-draft). See docs/TEST_GENERATION.md.

Design principle: a generated test describes what an existing **V1 client relies on**. The test is
run against V1 first; if it does not pass there, the test (not the API) is wrong and the result is
INCONCLUSIVE. Only then is it run against V2. The LLM's guess about V2 is stored separately as a
hypothesis (``predicted_v2``) and never decides the verdict.

Tests are data, never code: requests are plain values and assertions come from a closed set of
deterministic checks.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from api_sentinel.schemas import HttpMethod

TESTCASE_SCHEMA_VERSION = "0.1-draft"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# =========================================================================== test definition

class TestCategory(str, Enum):
    __test__ = False

    POSITIVE = "positive"            # valid request that should keep working
    NEGATIVE = "negative"            # invalid request that should be rejected
    BOUNDARY = "boundary"            # min / max / empty / null values
    EDGE_CASE = "edge_case"          # unusual but meaningful combinations
    COMPATIBILITY = "compatibility"  # valid under V1, may behave differently under V2


class RequestSpec(_Model):
    method: HttpMethod
    path: str = Field(pattern=r"^/", description="Path template as written in the spec, e.g. /users/{user_id}")
    path_params: dict[str, JsonValue] = Field(default_factory=dict)
    query_params: dict[str, JsonValue] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    body: Optional[JsonValue] = Field(default=None, description="JSON request body; null means no body is sent")


JsonType = Literal["string", "integer", "number", "boolean", "array", "object", "null"]
_POINTER = Field(pattern=r"^(/.*)?$", description="RFC 6901 JSON pointer into the response body ('' = whole body)")


class _Assertion(_Model):
    contract: bool = Field(
        default=True,
        description=(
            "True if a base-conforming client depends on this check, so a V2 failure is a regression. "
            "False for checks that only document behavior (e.g. V1 rejecting an input that V2 now accepts)."
        ),
    )


class StatusEquals(_Assertion):
    kind: Literal["status_equals"] = "status_equals"
    value: int = Field(ge=100, le=599)


class StatusIn(_Assertion):
    kind: Literal["status_in"] = "status_in"
    values: list[Annotated[int, Field(ge=100, le=599)]] = Field(min_length=1)


class StatusClass(_Assertion):
    kind: Literal["status_class"] = "status_class"
    value: Literal["2xx", "3xx", "4xx", "5xx"]


class FieldPresent(_Assertion):
    kind: Literal["field_present"] = "field_present"
    pointer: str = _POINTER


class FieldAbsent(_Assertion):
    kind: Literal["field_absent"] = "field_absent"
    pointer: str = _POINTER


class FieldType(_Assertion):
    kind: Literal["field_type"] = "field_type"
    pointer: str = _POINTER
    type: JsonType


class FieldEquals(_Assertion):
    kind: Literal["field_equals"] = "field_equals"
    pointer: str = _POINTER
    value: JsonValue


class HeaderPresent(_Assertion):
    kind: Literal["header_present"] = "header_present"
    name: str = Field(min_length=1)


class MatchesV1ResponseSchema(_Assertion):
    """The response body conforms to the V1 spec's schema for the observed status and media type."""

    kind: Literal["matches_v1_response_schema"] = "matches_v1_response_schema"


Assertion = Annotated[
    Union[
        StatusEquals, StatusIn, StatusClass, FieldPresent, FieldAbsent, FieldType, FieldEquals,
        HeaderPresent, MatchesV1ResponseSchema,
    ],
    Field(discriminator="kind"),
]


class PredictedV2(_Model):
    """The LLM's hypothesis about V2. Scored in evaluation; never used to decide the verdict."""

    outcome: Literal["pass", "fail"]
    failing_assertions: list[int] = Field(default_factory=list, description="Indexes into TestCase.assertions")
    explanation: str = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> "PredictedV2":
        if self.outcome == "pass" and self.failing_assertions:
            raise ValueError("predicted outcome 'pass' cannot list failing assertions")
        if self.outcome == "fail" and not self.failing_assertions:
            raise ValueError("predicted outcome 'fail' must list at least one failing assertion")
        return self


class TestCase(_Model):
    """One regression test, traceable to the change that motivated it."""

    __test__ = False  # stop pytest from collecting this class

    test_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._#-]*$")
    change_id: str = Field(min_length=1, description="ChangeRecord.change_id this test targets")
    category: TestCategory
    title: str = Field(min_length=1)
    rationale: str = Field(min_length=1, description="Why this test exercises the change")
    request: RequestSpec
    assertions: list[Assertion] = Field(min_length=1, description="What a V1 client relies on; must all hold on V1")
    predicted_v2: PredictedV2

    @model_validator(mode="after")
    def _indexes_in_range(self) -> "TestCase":
        bad = [i for i in self.predicted_v2.failing_assertions if not 0 <= i < len(self.assertions)]
        if bad:
            raise ValueError(f"predicted_v2.failing_assertions out of range: {bad}")
        return self


class GenerationProvenance(_Model):
    prompt_template: str
    prompt_version: str
    model: str
    attempts: int = Field(ge=1, description="LLM calls, including retries with validation feedback")
    latency_ms: float = Field(ge=0)
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None


class GeneratedTestSet(_Model):
    """Everything generated for one change in one run."""

    schema_version: str = TESTCASE_SCHEMA_VERSION
    change_id: str
    tests: list[TestCase]
    provenance: GenerationProvenance


# =========================================================================== execution and verdicts

class AssertionResult(_Model):
    index: int = Field(ge=0)
    passed: bool
    detail: str = ""


class ExecutionResult(_Model):
    """One run of a test against one API version."""

    version: Literal["v1", "v2"]
    status_code: Optional[int] = None
    headers: dict[str, str] = Field(default_factory=dict)
    body: Optional[JsonValue] = None
    assertion_results: list[AssertionResult] = Field(default_factory=list)
    error: Optional[str] = Field(default=None, description="Transport or runner exception; set => execution error")
    duration_ms: float = Field(default=0, ge=0)

    @property
    def all_passed(self) -> bool:
        return self.error is None and all(r.passed for r in self.assertion_results)


class TestOutcome(str, Enum):
    __test__ = False

    INVALID_TEST = "INVALID_TEST"                  # rejected by validation, never executed
    EXECUTION_ERROR = "EXECUTION_ERROR"            # runner/transport failure on either version
    INCONCLUSIVE = "INCONCLUSIVE"                  # assertions do not hold on V1: the test is wrong
    COMPATIBLE = "COMPATIBLE"                      # all assertions hold on V1 and V2
    BEHAVIOR_CHANGED = "BEHAVIOR_CHANGED"          # only non-contract assertions fail on V2
    CONFIRMED_REGRESSION = "CONFIRMED_REGRESSION"  # a contract assertion holds on V1 and fails on V2


class TestVerdict(_Model):
    __test__ = False

    test_id: str
    change_id: str
    outcome: TestOutcome
    validation_errors: list[str] = Field(default_factory=list)
    v1: Optional[ExecutionResult] = None
    v2: Optional[ExecutionResult] = None
    evidence: list[str] = Field(default_factory=list, description="Human-readable V1-vs-V2 differences")
