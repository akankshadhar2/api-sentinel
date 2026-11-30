import json

from tg_helpers import BENCHMARK, ScriptedClient, llm_assertion, llm_test

from api_sentinel.experiments.llm import LLMError
from api_sentinel.test_generation import TestOutcome
from api_sentinel.test_generation.benchmark import load_case
from api_sentinel.test_generation.generator import (
    OUTPUT_SCHEMA,
    GenerationConfig,
    TestGenerator,
    decode_test,
)
from api_sentinel.test_generation.pipeline import run_change

CASE = load_case(BENCHMARK / "cases" / "users-email-removed")
CHANGE = CASE.changes[0].record


def _gen(outputs, **cfg):
    client = ScriptedClient(outputs)
    settings = {"min_tests": 1, **cfg}
    return TestGenerator(client, GenerationConfig(**settings), "scripted"), client


def test_output_schema_is_openai_strict_compatible():
    def walk(node, path="$"):
        if isinstance(node, dict) and node.get("type") == "object":
            assert node.get("additionalProperties") is False, path
            assert set(node["required"]) == set(node["properties"]), path
            for k, v in node["properties"].items():
                walk(v, f"{path}.{k}")
        elif isinstance(node, dict) and "items" in node:
            walk(node["items"], f"{path}[]")
    walk(OUTPUT_SCHEMA)


def test_decode_test_maps_llm_fields():
    item = llm_test(query_params=[{"name": "verbose", "value_json": "true"}],
                    body_json=None,
                    assertions=[llm_assertion("status_in", values=[200, 201]),
                                llm_assertion("status_class", value_json='"2xx"'),
                                llm_assertion("field_equals", pointer="/name", value_json='"Alice"', contract=False),
                                llm_assertion("header_present", name="content-type")],
                    predicted_v2={"outcome": "pass", "failing_assertions": [], "explanation": "x"})
    t = decode_test(item, "c#1", "c#1-a1-t1")
    assert t.request.path_params == {"user_id": 1}
    assert t.request.query_params == {"verbose": True}
    assert t.assertions[1].value == "2xx"
    assert t.assertions[2].value == "Alice" and t.assertions[2].contract is False


def test_prompt_contains_allowlisted_change_and_context_switches():
    gen, client = _gen([{"tests": [llm_test()]}])
    gen.generate(CHANGE, CASE.load_spec("v1"), CASE.load_spec("v2"), impact={"compatibility_assessment": "BREAKING"})
    system, user = client.calls[0]
    assert '"change_type": "property_removed"' in user
    assert "gold_label" not in user and "tool_severity" not in user and "BREAKING" in user  # impact shown
    assert "### V1" in user and "### V2" in user
    gen2, client2 = _gen([{"tests": [llm_test()]}], include_spec=False, include_impact=False, few_shot=True)
    gen2.generate(CHANGE, CASE.load_spec("v1"), CASE.load_spec("v2"), impact={"compatibility_assessment": "BREAKING"})
    user2 = client2.calls[0][1]
    assert "### V1" not in user2 and "BREAKING" not in user2 and "/invoices/{invoice_id}" in user2


def test_valid_first_attempt_uses_one_call():
    gen, client = _gen([{"tests": [llm_test(), llm_test(category="positive")]}])
    res = gen.generate(CHANGE, CASE.load_spec("v1"), CASE.load_spec("v2"))
    assert len(client.calls) == 1 and res.provenance.attempts == 1
    assert len(res.valid_tests) == 2 and res.error is None
    assert res.valid_tests[0].test_id == "users-email-removed#c1-a1-t1"


def test_repair_sends_validator_errors_back():
    bad = llm_test(assertions=[llm_assertion("status_equals", value_json="200"),
                               llm_assertion("field_present", pointer="/phone")])
    gen, client = _gen([{"tests": [bad]}, {"tests": [llm_test()]}])
    res = gen.generate(CHANGE, CASE.load_spec("v1"), CASE.load_spec("v2"))
    assert len(client.calls) == 2
    assert "/phone cannot exist in the V1 response schema" in client.calls[1][1]
    assert [c.valid for c in res.candidates] == [False, True]
    assert len(res.valid_tests) == 1


def test_no_repair_when_max_attempts_is_one():
    gen, client = _gen([{"tests": [llm_test(path="/nope")]}], max_attempts=1)
    res = gen.generate(CHANGE, CASE.load_spec("v1"), CASE.load_spec("v2"))
    assert len(client.calls) == 1 and res.valid_tests == []


def test_unparseable_output_and_too_few_tests():
    gen, _ = _gen(["not json", "also not json"])
    res = gen.generate(CHANGE, CASE.load_spec("v1"), CASE.load_spec("v2"))
    assert res.provenance.attempts == 2 and not res.valid_tests
    assert "not the required JSON object" in res.final[0].errors[0]
    gen, _ = _gen([{"tests": [llm_test()]}] * 2, min_tests=3)
    res = gen.generate(CHANGE, CASE.load_spec("v1"), CASE.load_spec("v2"))
    assert any("at least 3 required" in e for c in res.final for e in c.errors)


def test_llm_error_is_recorded_not_raised():
    gen, _ = _gen([LLMError("rate limited", kind="rate_limit")])
    res = gen.generate(CHANGE, CASE.load_spec("v1"), CASE.load_spec("v2"))
    assert res.error.startswith("rate_limit") and res.final == []


def test_run_change_end_to_end_confirms_regression():
    invalid = llm_test(title="bad", path_params=[{"name": "user_id", "value_json": "not json"}])
    gen, _ = _gen([{"tests": [llm_test(), llm_test(category="negative", title="unknown user",
                                                   path_params=[{"name": "user_id", "value_json": "999"}],
                                                   assertions=[llm_assertion("status_equals", value_json="404")],
                                                   predicted_v2={"outcome": "pass", "failing_assertions": [],
                                                                 "explanation": "x"}),
                                    invalid]}], max_attempts=1)
    run = run_change(CASE, CHANGE.change_id, gen)
    outcomes = [r.verdict.outcome for r in run.results]
    assert outcomes == [TestOutcome.CONFIRMED_REGRESSION, TestOutcome.COMPATIBLE, TestOutcome.INVALID_TEST]
    assert run.results[2].test is None
    assert json.dumps(run.results[0].to_dict())  # serializable
