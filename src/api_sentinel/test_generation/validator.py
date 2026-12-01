"""Deterministic validation of generated tests against the V1 OpenAPI spec and the targeted change.

Tests describe V1 client behavior, so they are validated against the **V1** spec:

  * structure               (done by the Pydantic models when parsing)
  * operation exists in V1  (method + path template)
  * relevance               (same change_id; same operation as the change, when the change has one)
  * request conformance     (path/query/header parameters, security headers, JSON body vs schema)
      - positive / boundary / edge_case / compatibility: the request must conform to V1 (assumption A1)
      - negative: may violate V1; must expect a 4xx; rejecting an invalid request is not a client contract
  * assertion sanity        (status codes documented, response pointers exist in the V1 response schema)

Errors make a test INVALID_TEST (never executed). Warnings are recorded for analysis only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from api_sentinel.schemas import ChangeRecord

from .models import (
    FieldEquals,
    FieldPresent,
    FieldType,
    StatusClass,
    StatusEquals,
    StatusIn,
    TestCase,
    TestCategory,
)
from .spec_context import OperationView, Spec, path_template_params, schema_errors


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    conformance_violations: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.errors


# =========================================================================== helpers

def _coerce(value: Any, schema: Optional[dict]) -> Any:
    """Query/path/header values travel as strings; accept '5' for an integer parameter, as a server would."""
    if not isinstance(value, str) or not schema:
        return value
    types = schema.get("type")
    types = types if isinstance(types, list) else [types]
    if "integer" in types and value.lstrip("-").isdigit():
        return int(value)
    if "number" in types:
        try:
            return float(value)
        except ValueError:
            pass
    if "boolean" in types and value in ("true", "false"):
        return value == "true"
    return value


def expected_statuses(test: TestCase) -> Optional[set[int]]:
    """Statuses the test expects, if its status assertions pin them down (status_class -> None)."""
    statuses: Optional[set[int]] = None
    for a in test.assertions:
        if isinstance(a, StatusEquals):
            new = {a.value}
        elif isinstance(a, StatusIn):
            new = set(a.values)
        else:
            continue
        statuses = new if statuses is None else statuses & new
    return statuses


def _expects_only_4xx(test: TestCase) -> bool:
    found = False
    for a in test.assertions:
        if isinstance(a, StatusEquals):
            found, ok = True, 400 <= a.value < 500
        elif isinstance(a, StatusIn):
            found, ok = True, all(400 <= v < 500 for v in a.values)
        elif isinstance(a, StatusClass):
            found, ok = True, a.value == "4xx"
        else:
            continue
        if not ok:
            return False
    return found


def schema_has_pointer(schema: Any, pointer: str) -> Optional[bool]:
    """Whether a JSON pointer can exist in instances of ``schema``. None = cannot tell (open schema)."""
    if pointer == "":
        return True
    return _has_path(schema, [p.replace("~1", "/").replace("~0", "~") for p in pointer[1:].split("/")])


def _has_path(node: Any, parts: list[str]) -> Optional[bool]:
    if not parts:
        return True
    if not isinstance(node, dict) or not node:
        return None
    variants = node.get("anyOf") or node.get("oneOf") or node.get("allOf")
    if variants:
        results = [_has_path(v, parts) for v in variants]
        if any(r is True for r in results):
            return True
        return None if any(r is None for r in results) else False
    key, rest = parts[0], parts[1:]
    types = node.get("type")
    types = types if isinstance(types, list) else [types]
    if "array" in types or "items" in node:
        return _has_path(node.get("items", {}), rest) if key.isdigit() else False
    if "object" in types or "properties" in node:
        props = node.get("properties", {})
        if key in props:
            return _has_path(props[key], rest)
        if node.get("additionalProperties") not in (None, False) or not props:
            return None
        return False
    return None


# =========================================================================== request conformance

def request_violations(test: TestCase, op: OperationView, spec: Spec) -> list[str]:
    req = test.request
    out: list[str] = []

    template = set(path_template_params(op.path))
    given = set(req.path_params)
    out += [f"path parameter '{n}' missing" for n in sorted(template - given)]
    out += [f"path parameter '{n}' is not in the path template" for n in sorted(given - template)]
    path_params = op.params_in("path")
    for name in sorted(template & given):
        schema = (path_params.get(name) or {}).get("schema")
        out += schema_errors(_coerce(req.path_params[name], schema), schema, f"path parameter '{name}'")

    query = op.params_in("query")
    for name, p in sorted(query.items()):
        if p.get("required") and name not in req.query_params:
            out.append(f"required query parameter '{name}' missing")
    for name, value in sorted(req.query_params.items()):
        if name not in query:
            out.append(f"query parameter '{name}' is not defined in V1")
            continue
        schema = query[name].get("schema")
        values = value if isinstance(value, list) and (schema or {}).get("type") != "array" else [value]
        for v in values:
            out += schema_errors(_coerce(v, schema), schema, f"query parameter '{name}'")

    headers = {k.lower(): v for k, v in req.headers.items()}
    for name, p in sorted(op.params_in("header").items()):
        if p.get("required") and name.lower() not in headers:
            out.append(f"required header '{name}' missing")
        elif name.lower() in headers:
            schema = p.get("schema")
            out += schema_errors(_coerce(headers[name.lower()], schema), schema, f"header '{name}'")
    for name in spec.security_header_names(op):
        if name.lower() not in headers:
            out.append(f"security header '{name}' missing")

    body_required, body_schema = op.json_body_schema()
    if req.body is None:
        if body_required:
            out.append("required JSON request body missing")
    elif op.request_body is None:
        out.append(f"{op.method} {op.path} defines no request body in V1")
    else:
        out += schema_errors(req.body, body_schema, "body")
    return out


# =========================================================================== entry point

def validate(test: TestCase, v1_spec: Spec, change: Optional[ChangeRecord] = None) -> ValidationReport:
    report = ValidationReport()
    req = test.request

    if change is not None:
        if test.change_id != change.change_id:
            report.errors.append(f"test targets change {test.change_id!r}, expected {change.change_id!r}")
        if change.operation is not None and (req.method, req.path) != (change.operation.method,
                                                                         change.operation.path):
            report.errors.append(
                f"test exercises {req.method} {req.path}, but the change is on "
                f"{change.operation.method} {change.operation.path}")

    op = v1_spec.operation(req.method, req.path)
    if op is None:
        report.errors.append(f"{req.method} {req.path} does not exist in the V1 spec")
        return report

    violations = request_violations(test, op, v1_spec)
    report.conformance_violations = violations
    if test.category is TestCategory.NEGATIVE:
        if not _expects_only_4xx(test):
            report.errors.append("negative test must assert a 4xx status")
        if violations:
            for i, a in enumerate(test.assertions):
                if isinstance(a, (StatusEquals, StatusIn, StatusClass)) and a.contract:
                    report.errors.append(
                        f"assertion {i}: rejecting a V1-invalid request is not a client contract; set contract=false")
    elif violations:
        report.errors.extend(f"request does not conform to V1: {v}" for v in violations)

    statuses = expected_statuses(test)
    if statuses is not None:
        if not statuses:
            report.errors.append("status assertions contradict each other")
        for s in sorted(statuses):
            if str(s) not in op.responses and f"{str(s)[0]}XX" not in op.responses and "default" not in op.responses \
                    and not (400 <= s < 500):
                report.warnings.append(f"status {s} is not documented for {op.method} {op.path} in V1")
    else:
        report.warnings.append("no status_equals/status_in assertion")

    if statuses and len(statuses) == 1:
        schema = op.response_schema(next(iter(statuses)))
        for i, a in enumerate(test.assertions):
            if isinstance(a, (FieldPresent, FieldType, FieldEquals)) and schema:
                if schema_has_pointer(schema, a.pointer) is False:
                    report.errors.append(f"assertion {i}: {a.pointer} cannot exist in the V1 response schema")
    return report
