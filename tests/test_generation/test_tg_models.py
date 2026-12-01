import pytest
from pydantic import ValidationError

from api_sentinel.test_generation import TestCase, TestCategory


def _removed_field_test(**overrides) -> dict:
    data = {
        "test_id": "t-001",
        "change_id": "users-v1-v2#001",
        "category": "compatibility",
        "title": "GET /users/{user_id} still returns email",
        "rationale": "V2 removes the email response property; V1 clients may read it.",
        "request": {"method": "GET", "path": "/users/{user_id}", "path_params": {"user_id": 1}},
        "assertions": [
            {"kind": "status_equals", "value": 200},
            {"kind": "field_present", "pointer": "/email"},
            {"kind": "field_type", "pointer": "/email", "type": "string"},
        ],
        "predicted_v2": {"outcome": "fail", "failing_assertions": [1, 2], "explanation": "email removed"},
    }
    data.update(overrides)
    return data


def test_valid_test_case_round_trips():
    tc = TestCase.model_validate(_removed_field_test())
    assert tc.category is TestCategory.COMPATIBILITY
    assert tc.assertions[1].kind == "field_present"
    assert tc.assertions[0].contract is True
    assert TestCase.model_validate_json(tc.model_dump_json()) == tc


def test_unknown_assertion_kind_rejected():
    data = _removed_field_test(assertions=[{"kind": "python_code", "code": "assert True"}])
    with pytest.raises(ValidationError):
        TestCase.model_validate(data)


def test_unknown_field_rejected():
    with pytest.raises(ValidationError):
        TestCase.model_validate(_removed_field_test(expected_v2={"status_code": 200}))


def test_prediction_index_out_of_range_rejected():
    data = _removed_field_test(predicted_v2={"outcome": "fail", "failing_assertions": [7], "explanation": "x"})
    with pytest.raises(ValidationError, match="out of range"):
        TestCase.model_validate(data)


@pytest.mark.parametrize("pred", [
    {"outcome": "pass", "failing_assertions": [0], "explanation": "x"},
    {"outcome": "fail", "failing_assertions": [], "explanation": "x"},
])
def test_inconsistent_prediction_rejected(pred):
    with pytest.raises(ValidationError):
        TestCase.model_validate(_removed_field_test(predicted_v2=pred))


def test_empty_assertions_rejected():
    with pytest.raises(ValidationError):
        TestCase.model_validate(_removed_field_test(assertions=[]))
