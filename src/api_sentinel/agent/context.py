"""Prompt sections the agent adds: retrieved memory and execution feedback.

Integrity rules (each one is tested in tests/test_agent/):
- Memory comes only from **other** spec pairs (``Retriever``), and only from tests that were verified by execution.
- Execution feedback reports only what the **V1** service did. V2 results are never shown to the model, because
  feeding V2 behavior back would let the agent "discover" a regression from the answer key instead of from the
  contract. Feedback can therefore make tests valid; it cannot make them detect more by peeking.
- Nothing here contains a gold label, seeded-regression flag or oasdiff severity of the change under test.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from api_sentinel.test_generation.models import TestCase, TestOutcome, TestVerdict

from ..memory.features import describe
from ..memory.retrieval import Hit

MAX_TESTS_PER_HIT = 2
MAX_BODY_CHARS = 400
NEEDS_FEEDBACK = frozenset({TestOutcome.INVALID_TEST.value, TestOutcome.INCONCLUSIVE.value,
                            TestOutcome.EXECUTION_ERROR.value})

MEMORY_HEADER = (
    "## Memory: verified tests from similar past API changes (retrieved by the agent)\n"
    "These come from OTHER APIs that were tested before. Each test below was executed against that API's V1 and V2 "
    "services and gave a conclusive result. Use them only as patterns for well-formed requests and assertions. "
    "Do NOT copy paths, parameters, fields or values that the V1 definition above does not contain; the change "
    "and the V1/V2 definitions above always take precedence."
)

FEEDBACK_HEADER = (
    "## Execution feedback from the previous round (V1 only)\n"
    "The tests below were run against the real V1 service and could not be used: they were invalid, or an "
    "assertion did not hold on V1 (so the test was wrong about V1), or the request failed. The actual V1 response "
    "is shown. Write a new complete set of tests that fixes these problems: keep every assertion consistent with "
    "what V1 actually returns and with the V1 specification. Tests that worked are listed so you can keep them "
    "unchanged."
)


def needs_feedback(verdict: TestVerdict) -> bool:
    """True when the TEST is at fault (invalid, wrong about V1, or failing on V1).

    An execution error on V2 alone is not the test's fault (it may be the regression itself), so it is kept as is
    and never fed back: feeding it back would both discard evidence and tell the model something about V2."""
    outcome = getattr(verdict.outcome, "value", verdict.outcome)
    if outcome == TestOutcome.EXECUTION_ERROR.value:
        return verdict.v1 is None or verdict.v1.error is not None
    return outcome in NEEDS_FEEDBACK


def _compact_test(test: dict[str, Any]) -> dict[str, Any]:
    req = {k: v for k, v in test["request"].items() if v not in (None, {}, [])}
    return {"category": test["category"], "request": req,
            "assertions": [{k: v for k, v in a.items() if v is not None} for a in test["assertions"]]}


def memory_section(hits: list[Hit]) -> str:
    if not hits:
        return ""
    parts = [MEMORY_HEADER]
    for i, h in enumerate(hits, 1):
        parts.append(f"### Past change {i} (similarity {h.score:.2f}): {describe(h.item.features)}")
        if h.item.change.message:
            parts.append(f"Change: {h.item.change.message}")
        tests = sorted(h.tests, key=lambda t: (t.category != "compatibility", t.test_key))[:MAX_TESTS_PER_HIT]
        for t in tests:
            parts.append(f"Verified test (outcome on that API: {t.outcome}):\n"
                         f"{json.dumps(_compact_test(t.test), sort_keys=True)}")
    return "\n".join(parts)


def _v1_observation(v: TestVerdict) -> str:
    r = v.v1
    if r is None:
        return "not executed"
    if r.error:
        return f"request failed: {r.error}"
    body = json.dumps(r.body, sort_keys=True) if r.body is not None else "(no body)"
    if len(body) > MAX_BODY_CHARS:
        body = body[:MAX_BODY_CHARS] + "...(truncated)"
    failed = [f"assertion {a.index}: {a.detail}" for a in r.assertion_results if not a.passed]
    return f"status {r.status_code}, body {body}" + (f"; failed on V1: {'; '.join(failed)}" if failed else "")


def feedback_section(results: list[tuple[Optional[TestCase], TestVerdict]]) -> str:
    """Feedback on one round's executed tests. Uses V1 observations and validation errors only."""
    bad, good = [], []
    for test, verdict in results:
        outcome = getattr(verdict.outcome, "value", verdict.outcome)
        shown = json.dumps(_compact_test(test.model_dump(mode="json")), sort_keys=True) if test else "(not decodable)"
        if needs_feedback(verdict):
            if outcome == TestOutcome.INVALID_TEST.value:
                why = "rejected by the validator: " + "; ".join(verdict.validation_errors[:5])
            elif outcome == TestOutcome.EXECUTION_ERROR.value:
                why = "execution error on V1: " + _v1_observation(verdict)
            else:
                why = "wrong about V1. Actual V1 response: " + _v1_observation(verdict)
            bad.append(f"- {shown}\n  Problem: {why}")
        elif outcome != TestOutcome.EXECUTION_ERROR.value:
            good.append(f"- {shown}")   # a V2-only error is neither fixed nor listed (it would reveal V2 behavior)
    if not bad:
        return ""
    parts = [FEEDBACK_HEADER, "### Tests that need fixing", *bad]
    if good:
        parts += ["### Tests that worked (keep or improve)", *good]
    return "\n".join(parts)
