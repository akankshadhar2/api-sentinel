from fastapi import FastAPI
from pydantic import BaseModel

from api_sentinel.test_generation import ExecutionResult, TestCase, TestOutcome
from api_sentinel.test_generation.comparator import judge, response_differences
from api_sentinel.test_generation.executor import _MISSING, execute, pointer_lookup, render_path
from api_sentinel.test_generation.models import AssertionResult, RequestSpec


def _app(email: bool, status: int = 200) -> FastAPI:
    app = FastAPI()

    class User(BaseModel):
        id: int
        name: str

    @app.get("/users/{user_id}", status_code=status)
    def get(user_id: int, verbose: bool = False):
        body = {"id": user_id, "name": "A b"}
        if email:
            body["email"] = "a@x"
        if verbose:
            body["verbose"] = True
        return body

    return app


def _test(assertions, **request) -> TestCase:
    req = {"method": "GET", "path": "/users/{user_id}", "path_params": {"user_id": 1}, **request}
    return TestCase.model_validate({
        "test_id": "t1", "change_id": "c#1", "category": "compatibility", "title": "t", "rationale": "r",
        "request": req, "assertions": assertions,
        "predicted_v2": {"outcome": "pass", "explanation": "x"},
    })


def test_pointer_lookup():
    doc = {"a": [{"b": 1}], "x/y": 2, "t~": 3}
    assert pointer_lookup(doc, "/a/0/b") == 1
    assert pointer_lookup(doc, "/x~1y") == 2
    assert pointer_lookup(doc, "/t~0") == 3
    assert pointer_lookup(doc, "") is doc
    assert pointer_lookup(doc, "/a/5") is _MISSING
    assert pointer_lookup(doc, "/a/b") is _MISSING


def test_render_path_quotes_values():
    req = RequestSpec(method="GET", path="/f/{name}", path_params={"name": "a b/c"})
    assert render_path(req) == "/f/a%20b%2Fc"


def test_execute_evaluates_every_assertion_kind():
    t = _test([
        {"kind": "status_equals", "value": 200},
        {"kind": "status_in", "values": [200, 201]},
        {"kind": "status_class", "value": "2xx"},
        {"kind": "field_present", "pointer": "/email"},
        {"kind": "field_absent", "pointer": "/phone"},
        {"kind": "field_type", "pointer": "/id", "type": "integer"},
        {"kind": "field_type", "pointer": "/id", "type": "number"},
        {"kind": "field_equals", "pointer": "/verbose", "value": True},
        {"kind": "header_present", "name": "Content-Type"},
    ], query_params={"verbose": True})
    r = execute(t, _app(email=True), "v1")
    assert r.error is None and r.status_code == 200
    assert [a.passed for a in r.assertion_results] == [True] * 9


def test_execute_records_failures_with_detail():
    t = _test([{"kind": "field_present", "pointer": "/email"}])
    r = execute(t, _app(email=False), "v2")
    assert not r.assertion_results[0].passed
    assert "missing" in r.assertion_results[0].detail


def test_execute_captures_transport_errors():
    t = _test([{"kind": "status_equals", "value": 200}])
    r = execute(t, "http://127.0.0.1:9", "v1")  # nothing listens on port 9
    assert r.error and r.status_code is None


def _result(version, passed, status=200, body=None, error=None):
    return ExecutionResult(version=version, status_code=status, body=body, error=error,
                           assertion_results=[AssertionResult(index=i, passed=p) for i, p in enumerate(passed)])


def test_judge_outcomes():
    t = _test([{"kind": "status_equals", "value": 200}, {"kind": "status_class", "value": "4xx", "contract": False}])
    assert judge(t, _result("v1", [True, True]), _result("v2", [True, True])).outcome is TestOutcome.COMPATIBLE
    assert judge(t, _result("v1", [False, True]), _result("v2", [True, True])).outcome is TestOutcome.INCONCLUSIVE
    assert judge(t, _result("v1", [True, True]), _result("v2", [False, True])).outcome \
        is TestOutcome.CONFIRMED_REGRESSION
    assert judge(t, _result("v1", [True, True]), _result("v2", [True, False])).outcome is TestOutcome.BEHAVIOR_CHANGED
    assert judge(t, _result("v1", [True, True]), _result("v2", [], error="boom")).outcome \
        is TestOutcome.EXECUTION_ERROR


def test_inconclusive_beats_v2_failure():
    """A test that is wrong about V1 is never reported as a regression, even if V2 also fails it."""
    t = _test([{"kind": "field_present", "pointer": "/phone"}])
    v = judge(t, _result("v1", [False]), _result("v2", [False]))
    assert v.outcome is TestOutcome.INCONCLUSIVE


def test_response_differences():
    v1 = _result("v1", [], status=200, body={"id": 1, "email": "x", "price": 1.5, "items": [{"a": 1}]})
    v2 = _result("v2", [], status=422, body={"id": 1, "price": "1.5", "items": [{"a": 1, "b": 2}]})
    diffs = response_differences(v1, v2)
    assert "status 200 in V1, 422 in V2" in diffs
    assert "field /email present in V1, missing in V2" in diffs
    assert "/price type number in V1, string in V2" in diffs
    assert "field /items/0/b added in V2" in diffs
