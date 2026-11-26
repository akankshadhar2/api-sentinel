"""Workstream 2: LLM regression-test generation, validation, execution and evaluation.

Integration surface (plain functions/classes; the agent in Workstream 3 decides when to call them):

    Spec.load(path)                                   OpenAPI spec with $ref resolution
    TestGenerator(client, GenerationConfig(), model)  .generate(change, v1_spec, v2_spec, impact) -> GenerationResult
    validate(test, v1_spec, change)                   -> ValidationReport (errors / warnings)
    execute(test, app_or_base_url, "v1"|"v2", v1_op)  -> ExecutionResult
    judge(test, v1_result, v2_result)                 -> TestVerdict
    verify_test(test, v1_spec, v1_factory, v2_factory, change) -> TestVerdict  (validate + execute both + judge)

Schema status: PROPOSAL 0.1-draft. See docs/TEST_GENERATION.md.
"""

from .comparator import judge
from .executor import execute
from .generator import GenerationConfig, GenerationResult, TestGenerator
from .models import (
    TESTCASE_SCHEMA_VERSION,
    Assertion,
    AssertionResult,
    ExecutionResult,
    GeneratedTestSet,
    GenerationProvenance,
    PredictedV2,
    RequestSpec,
    TestCase,
    TestCategory,
    TestOutcome,
    TestVerdict,
)
from .pipeline import verify_test
from .spec_context import Spec
from .validator import ValidationReport, validate

__all__ = [
    "TESTCASE_SCHEMA_VERSION", "Assertion", "AssertionResult", "ExecutionResult", "GeneratedTestSet",
    "GenerationConfig", "GenerationProvenance", "GenerationResult", "PredictedV2", "RequestSpec", "Spec",
    "TestCase", "TestCategory", "TestGenerator", "TestOutcome", "TestVerdict", "ValidationReport", "execute",
    "judge", "validate", "verify_test",
]
