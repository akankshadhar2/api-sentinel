"""Shared helpers for the Workstream 3 tests (offline: no network, no API key)."""

import json
from pathlib import Path

from api_sentinel.experiments.llm import LLMResponse

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCHMARK = REPO_ROOT / "benchmark" / "v0.1"
HANDOFF_ROOT = (REPO_ROOT / "results" / "final_annotation_free" / "annotation-free-eval-20261128T2000Z" / "runs"
                / "synthetic-e2e-analyze-v3-20261128T195708Z")


class ScriptedLLM:
    """Returns pre-written outputs in order and records every (system, user) prompt it receives."""

    provider = "scripted"

    def __init__(self, outputs: list):
        self.outputs = list(outputs)
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str, output_schema: dict) -> LLMResponse:
        self.calls.append((system, user))
        out = self.outputs.pop(0) if self.outputs else {"tests": []}
        if isinstance(out, Exception):
            raise out
        text = out if isinstance(out, str) else json.dumps(out)
        return LLMResponse(text=text, model="scripted", input_tokens=10, output_tokens=20,
                           cache_read_input_tokens=0, cache_creation_input_tokens=0, latency_s=0.0,
                           stop_reason="end_turn", fallback_used=False, request_id=None)


def assertion(kind: str, **kw) -> dict:
    a = {"kind": kind, "value_json": None, "values": None, "pointer": None, "type": None, "name": None,
         "contract": True}
    a.update(kw)
    return a


def wire_test(category="compatibility", user_id="1", assertions=None, predicted="fail", failing=(1,)) -> dict:
    """A test for users-email-removed (GET /users/{user_id}) in the LLM wire format."""
    return {
        "category": category, "title": f"{category} test", "rationale": "scripted",
        "method": "GET", "path": "/users/{user_id}",
        "path_params": [{"name": "user_id", "value_json": user_id}],
        "query_params": [], "headers": [], "body_json": None,
        "assertions": assertions if assertions is not None else [
            assertion("status_equals", value_json="200"), assertion("field_type", pointer="/email", type="string")],
        "predicted_v2": {"outcome": predicted, "failing_assertions": list(failing) if predicted == "fail" else [],
                         "explanation": "scripted"},
    }


# Round 1: a detecting compatibility test, a valid 404 test, and a test that is wrong about V1 (asserts /phone).
ROUND1 = {"tests": [
    wire_test(),
    wire_test("negative", "999", [assertion("status_equals", value_json="404")], predicted="pass"),
    wire_test("positive", "2", [assertion("field_present", pointer="/phone")], failing=(0,)),
]}
# Round 2 (after V1 feedback): the wrong test is fixed to assert what V1 really returns.
ROUND2 = {"tests": [
    wire_test(),
    wire_test("negative", "999", [assertion("status_equals", value_json="404")], predicted="pass"),
    wire_test("positive", "2", [assertion("status_equals", value_json="200"),
                                assertion("field_type", pointer="/name", type="string")], predicted="pass"),
]}
