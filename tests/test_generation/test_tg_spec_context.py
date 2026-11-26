from pathlib import Path

import pytest

from api_sentinel.test_generation.spec_context import (
    Spec,
    SpecError,
    path_template_params,
    resolve,
    schema_errors,
    to_json_schema,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "specs"


def test_operation_from_oasdiff_fixture_resolves_refs():
    spec = Spec.load(FIXTURES / "response-property-removed" / "base.yaml")
    op = spec.operation("GET", "/pets/{petId}")
    assert op is not None
    assert ("path", "petId") in op.parameters
    schema = op.response_schema(200)
    assert set(schema["properties"]) == {"id", "name", "tag", "status"}
    assert spec.operation("DELETE", "/pets/{petId}") is None
    assert spec.has_operation("get", "/pets")


def test_recursive_ref_is_cut():
    doc = {"paths": {}, "components": {"schemas": {"Node": {
        "type": "object", "properties": {"child": {"$ref": "#/components/schemas/Node"}}}}}}
    node = resolve(doc, {"$ref": "#/components/schemas/Node"})
    assert node["type"] == "object"
    assert node["properties"]["child"] == {}  # the self-reference is cut to "anything"


def test_unresolvable_ref_raises():
    with pytest.raises(SpecError):
        resolve({"paths": {}}, {"$ref": "#/components/schemas/Missing"})


def test_openapi30_nullable_and_exclusive_bounds():
    js = to_json_schema({"type": "integer", "nullable": True, "minimum": 0, "exclusiveMinimum": True})
    assert js["type"] == ["integer", "null"]
    assert js["exclusiveMinimum"] == 0 and "minimum" not in js
    assert schema_errors(None, {"type": "string", "nullable": True}, "x") == []
    assert schema_errors(0, {"type": "integer", "minimum": 0, "exclusiveMinimum": True}, "x")


def test_schema_errors_report_location():
    errs = schema_errors({"a": "x"}, {"type": "object", "properties": {"a": {"type": "integer"}}}, "body")
    assert errs and errs[0].startswith("body/a:")


def test_path_template_params():
    assert path_template_params("/a/{x}/b/{y_id}") == ["x", "y_id"]


def test_security_header_names():
    spec = Spec.load(Path(__file__).resolve().parents[2] / "benchmark/v0.1/cases/reports-api-key-required/v2.json")
    op = spec.operation("GET", "/reports")
    assert spec.security_header_names(op) == ["X-API-Key"]
