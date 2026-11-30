"""pytest regression suite generated from structured tests (run through `python -m api_sentinel.test_generation suite`).

Each structured test becomes one pytest item that runs the request against V1 and V2 (HTTPX, in-process FastAPI
apps) and maps the verdict to a pytest result, the way a CI regression suite would report it:

    CONFIRMED_REGRESSION  -> FAILED  (with the V1/V2 evidence)
    COMPATIBLE            -> PASSED
    BEHAVIOR_CHANGED      -> PASSED  (non-contract difference, reported as a warning)
    INCONCLUSIVE          -> SKIPPED (the test is wrong about V1)
    INVALID_TEST          -> SKIPPED (rejected by validation; never executed)
    EXECUTION_ERROR       -> ERROR

Source of tests (environment variables, set by the CLI):
    SENTINEL_BENCHMARK  benchmark root (default benchmark/v0.1)
    SENTINEL_RUN_DIR    a results/<run> directory: run its generated tests (changes.jsonl)
                        if unset, the benchmark's hand-written reference tests are used
    SENTINEL_CASES      optional comma-separated case ids
This file is not collected by the repository's default `pytest` run (it lives outside tests/).
"""

from __future__ import annotations

import json
import os
import warnings
from pathlib import Path

import pytest

from api_sentinel.test_generation.benchmark import DEFAULT_BENCHMARK, load_benchmark
from api_sentinel.test_generation.comparator import verdict_summary
from api_sentinel.test_generation.models import TestCase, TestOutcome
from api_sentinel.test_generation.pipeline import verify_on_case


def _items() -> list[tuple[str, TestCase]]:
    cases = load_benchmark(os.environ.get("SENTINEL_BENCHMARK", str(DEFAULT_BENCHMARK)),
                           [c for c in os.environ.get("SENTINEL_CASES", "").split(",") if c] or None)
    by_change = {ch.record.change_id: c.case_id for c in cases for ch in c.changes}
    run_dir = os.environ.get("SENTINEL_RUN_DIR")
    items = []
    if run_dir:
        for line in (Path(run_dir) / "changes.jsonl").read_text().splitlines():
            row = json.loads(line)
            if row["change_id"] not in by_change:
                continue
            for v in row["verdicts"]:
                if v.get("test"):
                    items.append((by_change[row["change_id"]], TestCase.model_validate(v["test"])))
    else:
        items = [(c.case_id, r.test) for c in cases for r in c.reference_tests()]
    return items


_CASES = {c.case_id: c for c in load_benchmark(os.environ.get("SENTINEL_BENCHMARK", str(DEFAULT_BENCHMARK)))}
_ITEMS = _items()


@pytest.mark.parametrize("case_id, test", _ITEMS, ids=[t.test_id for _, t in _ITEMS])
def test_api_compatibility(case_id: str, test: TestCase) -> None:
    verdict = verify_on_case(test, _CASES[case_id])
    summary = verdict_summary(verdict)
    if verdict.outcome is TestOutcome.CONFIRMED_REGRESSION:
        pytest.fail(f"[{test.category.value}] {test.title}\n{summary}", pytrace=False)
    if verdict.outcome is TestOutcome.EXECUTION_ERROR:
        raise RuntimeError(summary)
    if verdict.outcome in (TestOutcome.INCONCLUSIVE, TestOutcome.INVALID_TEST):
        pytest.skip(f"{verdict.outcome.value}: " + "; ".join(verdict.evidence or verdict.validation_errors))
    if verdict.outcome is TestOutcome.BEHAVIOR_CHANGED:
        warnings.warn(f"{test.test_id}: behavior changed (non-contract): {'; '.join(verdict.evidence)}")
