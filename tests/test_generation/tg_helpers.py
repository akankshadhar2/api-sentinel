import json
from pathlib import Path

import pytest

from api_sentinel.experiments.llm import LLMResponse

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCHMARK = REPO_ROOT / "benchmark" / "v0.1"


class ScriptedClient:
    """Offline LLM stand-in that returns pre-written outputs in order and records every prompt it receives."""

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


def llm_assertion(kind: str, **kw) -> dict:
    a = {"kind": kind, "value_json": None, "values": None, "pointer": None, "type": None, "name": None,
         "contract": True}
    a.update(kw)
    return a


def llm_test(**kw) -> dict:
    """An LLM-format test for users-email-removed (valid by default)."""
    t = {
        "category": "compatibility",
        "title": "email still present",
        "rationale": "V1 clients read email",
        "method": "GET",
        "path": "/users/{user_id}",
        "path_params": [{"name": "user_id", "value_json": "1"}],
        "query_params": [],
        "headers": [],
        "body_json": None,
        "assertions": [llm_assertion("status_equals", value_json="200"),
                       llm_assertion("field_type", pointer="/email", type="string")],
        "predicted_v2": {"outcome": "fail", "failing_assertions": [1], "explanation": "email removed"},
    }
    t.update(kw)
    return t


@pytest.fixture
def scripted():
    return ScriptedClient
