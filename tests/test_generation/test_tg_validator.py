from tg_helpers import BENCHMARK

import pytest

from api_sentinel.test_generation import TestCase
from api_sentinel.test_generation.benchmark import load_case
from api_sentinel.test_generation.validator import schema_has_pointer, validate


def _case(name):
    c = load_case(BENCHMARK / "cases" / name)
    return c, c.load_spec("v1"), c.changes[0].record


def _t(category="compatibility", assertions=None, **request) -> TestCase:
    return TestCase.model_validate({
        "test_id": "t1", "change_id": request.pop("change_id", "users-email-removed#c1"), "category": category,
        "title": "t", "rationale": "r",
        "request": {"method": "GET", "path": "/users/{user_id}", "path_params": {"user_id": 1}, **request},
        "assertions": assertions or [{"kind": "status_equals", "value": 200}],
        "predicted_v2": {"outcome": "pass", "explanation": "x"},
    })


def test_valid_test_passes():
    _, spec, change = _case("users-email-removed")
    r = validate(_t(assertions=[{"kind": "status_equals", "value": 200},
                                {"kind": "field_type", "pointer": "/email", "type": "string"}]), spec, change)
    assert r.valid and not r.warnings


@pytest.mark.parametrize("request_kw, message", [
    ({"path": "/people/{user_id}"}, "does not exist in the V1 spec"),
    ({"method": "POST"}, "does not exist in the V1 spec"),
    ({"path_params": {}}, "path parameter 'user_id' missing"),
    ({"path_params": {"user_id": 1, "x": 2}}, "is not in the path template"),
    ({"path_params": {"user_id": "abc"}}, "path parameter 'user_id'"),
    ({"query_params": {"debug": True}}, "query parameter 'debug' is not defined"),
    ({"body": {"a": 1}}, "defines no request body"),
])
def test_request_conformance_errors(request_kw, message):
    _, spec, change = _case("users-email-removed")
    r = validate(_t(**request_kw), spec, change)
    assert not r.valid
    assert any(message in e for e in r.errors), r.errors


def test_string_path_value_coerced_like_a_server():
    _, spec, change = _case("users-email-removed")
    assert validate(_t(path_params={"user_id": "2"}), spec, change).valid


def test_relevance_wrong_change_and_operation():
    _, spec, change = _case("users-email-removed")
    r = validate(_t(change_id="other#c1"), spec, change)
    assert any("targets change" in e for e in r.errors)
    _, spec2, change2 = _case("orders-status-required")
    r = validate(_t(change_id=change2.change_id), _case("users-email-removed")[1], change2)
    assert any("but the change is on GET /orders" in e for e in r.errors)


def test_required_query_param_and_body_rules():
    _, spec, change = _case("users-create-phone-required")
    post = dict(method="POST", path="/users", path_params={}, change_id=change.change_id)
    assert not validate(_t(**post), spec, change).valid                          # body missing
    assert not validate(_t(body={"name": "x"}, **post), spec, change).valid      # email missing
    ok = validate(_t(body={"name": "x", "email": "e"}, assertions=[{"kind": "status_equals", "value": 201}],
                     **post), spec, change)
    assert ok.valid, ok.errors


def test_negative_tests():
    _, spec, change = _case("search-limit-relaxed")
    base = dict(path="/search", path_params={}, change_id=change.change_id)
    # invalid request (limit above V1 max) with a contract rejection -> error
    r = validate(_t("negative", [{"kind": "status_equals", "value": 422}],
                    query_params={"q": "a", "limit": 75}, **base), spec, change)
    assert any("not a client contract" in e for e in r.errors)
    # same with contract=false -> valid
    r = validate(_t("negative", [{"kind": "status_class", "value": "4xx", "contract": False}],
                    query_params={"q": "a", "limit": 75}, **base), spec, change)
    assert r.valid, r.errors
    # negative test must expect 4xx
    r = validate(_t("negative", [{"kind": "status_equals", "value": 200}],
                    query_params={"q": "a", "limit": 75}, **base), spec, change)
    assert any("must assert a 4xx" in e for e in r.errors)
    # non-negative test may not send an invalid request
    r = validate(_t("boundary", [{"kind": "status_equals", "value": 200}],
                    query_params={"q": "a", "limit": 75}, **base), spec, change)
    assert any("does not conform to V1" in e for e in r.errors)


def test_pointer_must_exist_in_v1_response_schema():
    _, spec, change = _case("users-email-removed")
    r = validate(_t(assertions=[{"kind": "status_equals", "value": 200},
                                {"kind": "field_present", "pointer": "/phone"}]), spec, change)
    assert any("/phone cannot exist" in e for e in r.errors)


def test_security_header_required_in_v1():
    c, _, change = _case("reports-api-key-required")
    v2 = c.load_spec("v2")  # in V2 the header is required
    t = _t(path="/reports", path_params={}, change_id=change.change_id)
    assert any("security header 'X-API-Key' missing" in e for e in validate(t, v2, change).errors)


def test_schema_has_pointer():
    s = {"type": "array", "items": {"type": "object", "properties": {
        "a": {"anyOf": [{"type": "string"}, {"type": "object", "properties": {"b": {"type": "integer"}}}]}}}}
    assert schema_has_pointer(s, "/0/a") is True
    assert schema_has_pointer(s, "/0/a/b") is True
    assert schema_has_pointer(s, "/0/zzz") is False
    assert schema_has_pointer(s, "/x") is False
    assert schema_has_pointer({"type": "object"}, "/any") is None
