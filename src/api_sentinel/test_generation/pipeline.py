"""Glue for one change: generate -> validate -> execute on V1 and V2 -> judge.

These plain functions are the integration surface for Workstream 3 (agent + memory). They hold no orchestration
state: the agent decides when to call them and what to store.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

from api_sentinel.schemas import ChangeRecord

from .benchmark import BenchmarkCase
from .comparator import invalid_verdict, judge
from .executor import execute
from .generator import GenerationResult, TestGenerator
from .models import TestCase, TestVerdict
from .spec_context import Spec
from .validator import ValidationReport, validate

AppFactory = Callable[[], Any]  # returns a fresh ASGI app (fresh state) or a base URL string


def verify_test(test: TestCase, v1_spec: Spec, v1_target: AppFactory, v2_target: AppFactory,
                change: Optional[ChangeRecord] = None, *, skip_validation: bool = False) -> TestVerdict:
    """Validate one test, then run it on V1 and V2 and judge the outcome."""
    if not skip_validation:
        report: ValidationReport = validate(test, v1_spec, change)
        if not report.valid:
            return invalid_verdict(test.test_id, test.change_id, report.errors)
    op = v1_spec.operation(test.request.method, test.request.path)
    v1 = execute(test, v1_target(), "v1", op)
    v2 = execute(test, v2_target(), "v2", op)
    return judge(test, v1, v2)


def verify_on_case(test: TestCase, case: BenchmarkCase, *, skip_validation: bool = False) -> TestVerdict:
    change = case.change(test.change_id).record
    return verify_test(test, case.load_spec("v1"), case.app_factory("v1"), case.app_factory("v2"), change,
                       skip_validation=skip_validation)


@dataclass
class TestResult:
    __test__ = False

    test: Optional[TestCase]   # None when the LLM output could not be decoded into a TestCase
    verdict: TestVerdict

    def to_dict(self) -> dict[str, Any]:
        return {**self.verdict.model_dump(mode="json"),
                "test": self.test.model_dump(mode="json") if self.test else None}


@dataclass
class ChangeRun:
    case_id: str
    change: ChangeRecord
    generation: Optional[GenerationResult]
    results: list[TestResult]


def run_change(case: BenchmarkCase, change_id: str, generator: TestGenerator,
               impact: Optional[dict] = None) -> ChangeRun:
    """Generate tests for one benchmark change and verify the final attempt's tests."""
    change = case.change(change_id).record
    v1, v2 = case.load_spec("v1"), case.load_spec("v2")
    gen = generator.generate(change, v1, v2, impact)
    results = []
    for cand in gen.final:
        if cand.index < 0:
            continue  # set-level problem (e.g. unparseable output, too few tests), not a test
        if not cand.valid:
            test_id = cand.test.test_id if cand.test else f"{change_id}-a{cand.attempt}-t{cand.index + 1}"
            results.append(TestResult(cand.test, invalid_verdict(test_id, change_id, cand.errors)))
            continue
        results.append(TestResult(cand.test, verify_test(
            cand.test, v1, case.app_factory("v1"), case.app_factory("v2"), change, skip_validation=True)))
    return ChangeRun(case_id=case.case_id, change=change, generation=gen, results=results)


def run_reference(case: BenchmarkCase, change_id: str) -> ChangeRun:
    """The hand-written reference tests for one change (human baseline)."""
    change = case.change(change_id).record
    tests = [r.test for r in case.reference_tests() if r.test.change_id == change_id]
    return ChangeRun(case_id=case.case_id, change=change, generation=None,
                     results=[TestResult(t, verify_on_case(t, case)) for t in tests])
