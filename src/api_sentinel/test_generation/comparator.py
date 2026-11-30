"""Compare V1 and V2 executions of one test and decide its outcome.

Rule (docs/TEST_GENERATION.md): assertions describe what a V1 client relies on.
  - any execution error                       -> EXECUTION_ERROR
  - an assertion fails on V1                  -> INCONCLUSIVE (the test is wrong, not the API)
  - a contract assertion fails on V2          -> CONFIRMED_REGRESSION
  - only non-contract assertions fail on V2   -> BEHAVIOR_CHANGED
  - everything holds on V2                    -> COMPATIBLE
Raw response differences are reported as evidence but never decide the outcome on their own.
"""

from __future__ import annotations

import json
from typing import Any

from .executor import json_type
from .models import ExecutionResult, TestCase, TestOutcome, TestVerdict


def _shape_diff(v1: Any, v2: Any, path: str = "", depth: int = 0, out: list[str] | None = None) -> list[str]:
    """Structural differences: added/removed keys and type changes (first array item only, 3 levels deep)."""
    out = [] if out is None else out
    if depth > 3:
        return out
    if isinstance(v1, dict) and isinstance(v2, dict):
        for k in sorted(v1.keys() - v2.keys()):
            out.append(f"field {path}/{k} present in V1, missing in V2")
        for k in sorted(v2.keys() - v1.keys()):
            out.append(f"field {path}/{k} added in V2")
        for k in sorted(v1.keys() & v2.keys()):
            _shape_diff(v1[k], v2[k], f"{path}/{k}", depth + 1, out)
    elif isinstance(v1, list) and isinstance(v2, list):
        if v1 and v2:
            _shape_diff(v1[0], v2[0], f"{path}/0", depth + 1, out)
        elif bool(v1) != bool(v2):
            out.append(f"array {path or '<body>'} has {len(v1)} items in V1, {len(v2)} in V2")
    elif json_type(v1) != json_type(v2) and not {json_type(v1), json_type(v2)} <= {"integer", "number"}:
        out.append(f"{path or '<body>'} type {json_type(v1)} in V1, {json_type(v2)} in V2")
    return out


def response_differences(v1: ExecutionResult, v2: ExecutionResult) -> list[str]:
    diffs = []
    if v1.status_code != v2.status_code:
        diffs.append(f"status {v1.status_code} in V1, {v2.status_code} in V2")
    diffs.extend(_shape_diff(v1.body, v2.body))
    return diffs


def judge(test: TestCase, v1: ExecutionResult, v2: ExecutionResult) -> TestVerdict:
    base = {"test_id": test.test_id, "change_id": test.change_id, "v1": v1, "v2": v2}
    if v1.error or v2.error:
        errs = [f"{r.version}: {r.error}" for r in (v1, v2) if r.error]
        return TestVerdict(outcome=TestOutcome.EXECUTION_ERROR, evidence=errs, **base)

    v1_failed = [r for r in v1.assertion_results if not r.passed]
    if v1_failed:
        evidence = [f"assertion {r.index} ({test.assertions[r.index].kind}) fails on V1: {r.detail}"
                    for r in v1_failed]
        return TestVerdict(outcome=TestOutcome.INCONCLUSIVE, evidence=evidence, **base)

    v2_failed = [r for r in v2.assertion_results if not r.passed]
    evidence = [f"assertion {r.index} ({test.assertions[r.index].kind}"
                f"{'' if test.assertions[r.index].contract else ', non-contract'}) holds on V1, fails on V2: {r.detail}"
                for r in v2_failed]
    evidence.extend(response_differences(v1, v2))
    if any(test.assertions[r.index].contract for r in v2_failed):
        outcome = TestOutcome.CONFIRMED_REGRESSION
    elif v2_failed:
        outcome = TestOutcome.BEHAVIOR_CHANGED
    else:
        outcome = TestOutcome.COMPATIBLE
    return TestVerdict(outcome=outcome, evidence=evidence, **base)


def invalid_verdict(test_id: str, change_id: str, errors: list[str]) -> TestVerdict:
    return TestVerdict(test_id=test_id, change_id=change_id, outcome=TestOutcome.INVALID_TEST,
                       validation_errors=errors)


def verdict_summary(v: TestVerdict) -> str:
    lines = [f"{v.test_id}: {v.outcome.value}"]
    for r in (v.v1, v.v2):
        if r is not None:
            lines.append(f"  {r.version}: status={r.status_code} "
                         f"body={json.dumps(r.body)[:120] if r.body is not None else '-'}")
    lines.extend(f"  - {e}" for e in v.evidence or v.validation_errors)
    return "\n".join(lines)
