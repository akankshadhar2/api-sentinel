"""OpenAPI helpers: load a spec, resolve $refs, extract one operation, validate values against schemas.

Supports OpenAPI 3.0 and 3.1 JSON/YAML documents with internal ($ref: '#/...') references, which is
what the controlled benchmark and the oasdiff fixtures use. 3.0 ``nullable: true`` is translated to
a JSON-Schema type union so that both versions validate with the same Draft 2020-12 validator.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml
from jsonschema import Draft202012Validator

_PARAM_RE = re.compile(r"{([^}/]+)}")
_SCHEMA_KEYWORDS_DROPPED = {"example", "examples", "xml", "externalDocs", "discriminator", "deprecated",
                            "readOnly", "writeOnly"}
_MAX_REF_DEPTH = 12


class SpecError(ValueError):
    pass


def load_spec(path: str | Path) -> dict[str, Any]:
    text = Path(path).read_text()
    data = json.loads(text) if str(path).endswith(".json") else yaml.safe_load(text)
    if not isinstance(data, dict) or "paths" not in data:
        raise SpecError(f"{path} is not an OpenAPI document (no 'paths')")
    return data


def path_template_params(path: str) -> list[str]:
    return _PARAM_RE.findall(path)


def _pointer_get(doc: Any, pointer: str) -> Any:
    node = doc
    for raw in pointer.lstrip("/").split("/") if pointer.strip("/") else []:
        key = raw.replace("~1", "/").replace("~0", "~")
        node = node[int(key)] if isinstance(node, list) else node[key]
    return node


def resolve(spec: dict[str, Any], node: Any, _seen: tuple[str, ...] = ()) -> Any:
    """Return a copy of ``node`` with internal $refs inlined. Recursive refs are cut to ``{}`` (accept anything)."""
    if isinstance(node, list):
        return [resolve(spec, x, _seen) for x in node]
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if isinstance(ref, str):
        if not ref.startswith("#"):
            raise SpecError(f"External $ref not supported: {ref}")
        if ref in _seen or len(_seen) >= _MAX_REF_DEPTH:
            return {}
        try:
            target = _pointer_get(spec, ref[1:])
        except (KeyError, IndexError, ValueError):
            raise SpecError(f"Unresolvable $ref: {ref}") from None
        merged = resolve(spec, target, (*_seen, ref))
        siblings = {k: v for k, v in node.items() if k != "$ref"}
        if siblings and isinstance(merged, dict):  # 3.1 allows siblings next to $ref
            merged = {**merged, **resolve(spec, siblings, _seen)}
        return merged
    return {k: resolve(spec, v, _seen) for k, v in node.items()}


def to_json_schema(schema: Any) -> Any:
    """OpenAPI schema object -> plain JSON Schema (Draft 2020-12). Input must already be resolved."""
    if isinstance(schema, list):
        return [to_json_schema(s) for s in schema]
    if not isinstance(schema, dict):
        return schema
    out = {k: to_json_schema(v) for k, v in schema.items() if k not in _SCHEMA_KEYWORDS_DROPPED}
    if out.pop("nullable", False):
        t = out.get("type")
        if isinstance(t, str):
            out["type"] = [t, "null"]
        elif isinstance(t, list) and "null" not in t:
            out["type"] = [*t, "null"]
        elif "enum" in out and None not in out["enum"]:
            out["enum"] = [*out["enum"], None]
    # 3.0 exclusiveMinimum/Maximum are booleans; 3.1 / JSON Schema uses numbers.
    for flag, bound in (("exclusiveMinimum", "minimum"), ("exclusiveMaximum", "maximum")):
        if isinstance(out.get(flag), bool):
            if out.pop(flag) and bound in out:
                out[flag] = out.pop(bound)
    return out


def schema_errors(value: Any, schema: Optional[dict[str, Any]], where: str) -> list[str]:
    """Validation errors of ``value`` against a resolved OpenAPI schema (empty list = valid or no schema)."""
    if not schema:
        return []
    validator = Draft202012Validator(to_json_schema(schema))
    errors = []
    for err in sorted(validator.iter_errors(value), key=lambda e: list(e.absolute_path)):
        loc = "/".join(str(p) for p in err.absolute_path)
        errors.append(f"{where}{'/' + loc if loc else ''}: {err.message}")
    return errors


@dataclass
class OperationView:
    """One operation of one spec, with $refs resolved."""

    method: str
    path: str
    parameters: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)  # (in, name) -> parameter
    request_body: Optional[dict[str, Any]] = None   # resolved requestBody object
    responses: dict[str, dict[str, Any]] = field(default_factory=dict)  # status -> resolved response object
    security: Optional[list[dict[str, Any]]] = None
    raw: dict[str, Any] = field(default_factory=dict)

    def params_in(self, location: str) -> dict[str, dict[str, Any]]:
        return {name: p for (loc, name), p in self.parameters.items() if loc == location}

    def json_body_schema(self) -> tuple[bool, Optional[dict[str, Any]]]:
        """(required, schema) for an application/json request body; (False, None) if there is none."""
        if not self.request_body:
            return False, None
        content = self.request_body.get("content", {})
        media = content.get("application/json") or next(
            (v for k, v in content.items() if k.endswith("+json")), None)
        return bool(self.request_body.get("required")), (media or {}).get("schema")

    def response_schema(self, status: int | str) -> Optional[dict[str, Any]]:
        status = str(status)
        resp = self.responses.get(status) or self.responses.get(f"{status[0]}XX") or self.responses.get("default")
        if not resp:
            return None
        content = resp.get("content", {})
        media = content.get("application/json") or next(
            (v for k, v in content.items() if k.endswith("+json")), None)
        return (media or {}).get("schema")

    def summary(self) -> dict[str, Any]:
        """Compact, resolved view for the LLM prompt."""
        out: dict[str, Any] = {"method": self.method, "path": self.path}
        if self.parameters:
            out["parameters"] = [
                {k: v for k, v in p.items() if k in ("name", "in", "required", "schema", "description")}
                for p in self.parameters.values()
            ]
        if self.request_body:
            out["requestBody"] = self.request_body
        out["responses"] = self.responses
        if self.security is not None:
            out["security"] = self.security
        return out


class Spec:
    def __init__(self, document: dict[str, Any], name: str = "spec"):
        self.doc = document
        self.name = name

    @classmethod
    def load(cls, path: str | Path) -> "Spec":
        return cls(load_spec(path), name=str(path))

    def operations(self) -> list[tuple[str, str]]:
        ops = []
        for path, item in (self.doc.get("paths") or {}).items():
            for method in item:
                if method.lower() in {"get", "put", "post", "delete", "options", "head", "patch", "trace"}:
                    ops.append((method.upper(), path))
        return ops

    def has_operation(self, method: str, path: str) -> bool:
        return (method.upper(), path) in self.operations()

    def operation(self, method: str, path: str) -> Optional[OperationView]:
        item = (self.doc.get("paths") or {}).get(path)
        if not isinstance(item, dict):
            return None
        item = resolve(self.doc, item)
        op = item.get(method.lower())
        if not isinstance(op, dict):
            return None
        params: dict[tuple[str, str], dict[str, Any]] = {}
        for p in [*item.get("parameters", []), *op.get("parameters", [])]:  # operation-level overrides path-level
            params[(p["in"], p["name"])] = p
        security = op.get("security", self.doc.get("security"))
        return OperationView(
            method=method.upper(), path=path, parameters=params, request_body=op.get("requestBody"),
            responses={str(k): v for k, v in (op.get("responses") or {}).items()},
            security=copy.deepcopy(security), raw=op,
        )

    def security_header_names(self, op: OperationView) -> list[str]:
        """Header names required by the operation's apiKey-in-header security schemes."""
        schemes = resolve(self.doc, (self.doc.get("components") or {}).get("securitySchemes") or {})
        names = []
        for requirement in op.security or []:
            for scheme_name in requirement:
                s = schemes.get(scheme_name, {})
                if s.get("type") == "apiKey" and s.get("in") == "header":
                    names.append(s["name"])
        return names
