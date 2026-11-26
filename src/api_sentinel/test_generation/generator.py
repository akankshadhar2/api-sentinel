"""LLM regression-test generation: change (+ spec slice, + impact assessment) -> validated structured tests.

Pipeline per change:
  1. render the versioned prompt (prompts/test_generation/<version>.yaml) with the context the strategy allows
  2. call the LLM with a strict JSON output schema (OpenAI/Anthropic/fake clients from experiments/llm.py)
  3. decode each test into a TestCase (models.py) and validate it deterministically (validator.py)
  4. if any test is invalid and attempts remain, re-prompt once with the validation errors as feedback

Every attempt is recorded, so evaluation can report raw first-attempt validity and validity after repair.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from pydantic import ValidationError

from api_sentinel.experiments.llm import LLMError
from api_sentinel.experiments.prompts import PROMPT_FIELDS, PROMPTS_DIR, load_prompt, render_variables
from api_sentinel.schemas import ChangeRecord

from .models import GeneratedTestSet, GenerationProvenance, TestCase, TestCategory
from .spec_context import Spec
from .validator import validate

CATEGORIES = [c.value for c in TestCategory]
ASSERTION_KINDS = ["status_equals", "status_in", "status_class", "field_present", "field_absent", "field_type",
                   "field_equals", "header_present", "matches_v1_response_schema"]
JSON_TYPES = ["string", "integer", "number", "boolean", "array", "object", "null"]
METHODS = ["GET", "PUT", "POST", "DELETE", "OPTIONS", "HEAD", "PATCH", "TRACE"]
NOT_PROVIDED = "(not provided)"


# =========================================================================== LLM output schema (OpenAI-strict safe)

def _obj(props: dict[str, Any]) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_STR = {"type": "string"}
_NULLABLE_STR = {"type": ["string", "null"]}
_NAME_VALUE = _obj({"name": _STR, "value_json": _STR})

OUTPUT_SCHEMA: dict[str, Any] = _obj({
    "tests": {"type": "array", "items": _obj({
        "category": {"type": "string", "enum": CATEGORIES},
        "title": _STR,
        "rationale": _STR,
        "method": {"type": "string", "enum": METHODS},
        "path": _STR,
        "path_params": {"type": "array", "items": _NAME_VALUE},
        "query_params": {"type": "array", "items": _NAME_VALUE},
        "headers": {"type": "array", "items": _obj({"name": _STR, "value": _STR})},
        "body_json": _NULLABLE_STR,
        "assertions": {"type": "array", "items": _obj({
            "kind": {"type": "string", "enum": ASSERTION_KINDS},
            "value_json": _NULLABLE_STR,
            "values": {"type": ["array", "null"], "items": {"type": "integer"}},
            "pointer": _NULLABLE_STR,
            "type": {"type": ["string", "null"], "enum": [*JSON_TYPES, None]},
            "name": _NULLABLE_STR,
            "contract": {"type": "boolean"},
        })},
        "predicted_v2": _obj({
            "outcome": {"type": "string", "enum": ["pass", "fail"]},
            "failing_assertions": {"type": "array", "items": {"type": "integer"}},
            "explanation": _STR,
        }),
    })},
})


# =========================================================================== decoding

class DecodeError(ValueError):
    pass


def _json(text: Optional[str], where: str) -> Any:
    if text is None:
        raise DecodeError(f"{where}: value_json is required")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise DecodeError(f"{where}: invalid JSON text {text!r} ({exc.msg})") from None


def _assertion(a: dict[str, Any], i: int) -> dict[str, Any]:
    kind, where = a.get("kind"), f"assertion {i}"
    out: dict[str, Any] = {"kind": kind, "contract": bool(a.get("contract", True))}
    if kind == "status_equals":
        out["value"] = _json(a.get("value_json"), where)
    elif kind == "status_in":
        out["values"] = a.get("values")
    elif kind == "status_class":
        out["value"] = _json(a.get("value_json"), where)
    elif kind in ("field_present", "field_absent"):
        out["pointer"] = a.get("pointer")
    elif kind == "field_type":
        out["pointer"], out["type"] = a.get("pointer"), a.get("type")
    elif kind == "field_equals":
        out["pointer"], out["value"] = a.get("pointer"), _json(a.get("value_json"), where)
    elif kind == "header_present":
        out["name"] = a.get("name")
    return out


def decode_test(item: dict[str, Any], change_id: str, test_id: str) -> TestCase:
    """LLM output item -> TestCase. Raises DecodeError or pydantic.ValidationError."""
    if not isinstance(item, dict):
        raise DecodeError("test is not a JSON object")
    pairs = lambda key: {p["name"]: _json(p.get("value_json"), f"{key} '{p.get('name')}'")  # noqa: E731
                         for p in item.get(key) or []}
    body_text = item.get("body_json")
    data = {
        "test_id": test_id,
        "change_id": change_id,
        "category": item.get("category"),
        "title": item.get("title"),
        "rationale": item.get("rationale"),
        "request": {
            "method": item.get("method"),
            "path": item.get("path"),
            "path_params": pairs("path_params"),
            "query_params": pairs("query_params"),
            "headers": {h["name"]: h["value"] for h in item.get("headers") or []},
            "body": None if body_text in (None, "", "null") else _json(body_text, "body_json"),
        },
        "assertions": [_assertion(a, i) for i, a in enumerate(item.get("assertions") or [])],
        "predicted_v2": item.get("predicted_v2"),
    }
    return TestCase.model_validate(data)


def _errors_of(exc: Exception) -> list[str]:
    if isinstance(exc, ValidationError):
        return [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]
    return [str(exc)]


# =========================================================================== results

@dataclass
class Candidate:
    """One generated test from one attempt: decoded (or not) and validated."""

    attempt: int
    index: int
    raw: Any
    test: Optional[TestCase]
    errors: list[str]
    warnings: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return self.test is not None and not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {"attempt": self.attempt, "index": self.index, "valid": self.valid, "errors": self.errors,
                "warnings": self.warnings, "raw": self.raw,
                "test": self.test.model_dump(mode="json") if self.test else None}


@dataclass
class GenerationResult:
    change_id: str
    candidates: list[Candidate]          # every attempt
    final: list[Candidate]               # the last attempt's tests (valid and invalid)
    provenance: GenerationProvenance
    error: Optional[str] = None          # LLM call failure (no tests)
    rendered_prompt_sha256: str = ""

    @property
    def valid_tests(self) -> list[TestCase]:
        return [c.test for c in self.final if c.valid]

    def test_set(self) -> GeneratedTestSet:
        return GeneratedTestSet(change_id=self.change_id, tests=self.valid_tests, provenance=self.provenance)


# =========================================================================== generator

@dataclass
class GenerationConfig:
    prompt_template: str = "test_generation"
    prompt_version: str = "v1"
    include_spec: bool = True       # resolved V1/V2 operation definitions
    include_impact: bool = True     # Workstream 1 impact assessment, when one is supplied
    few_shot: bool = False          # one worked example (different API and change type than the benchmark)
    min_tests: int = 3
    max_tests: int = 6
    max_attempts: int = 2           # 1 = no repair; 2 = one re-prompt with validation feedback

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "GenerationConfig":
        unknown = set(d) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError(f"unknown generation settings: {sorted(unknown)}")
        return cls(**d)


def _load_example(version: str) -> str:
    data = json.loads((PROMPTS_DIR / "test_generation" / "examples" / f"{version}.json").read_text())
    return (f"Change:\n{json.dumps(data['change'], indent=1)}\n\n"
            f"Output:\n{json.dumps(data['output'], indent=1)}")


def change_view(change: ChangeRecord) -> dict[str, Any]:
    """Allowlisted change fields for the prompt (no gold label, no tool severity, no rule id)."""
    dumped = change.model_dump(mode="json", exclude_none=True)
    return {k: dumped[k] for k in PROMPT_FIELDS if k in dumped}


def spec_section(change: ChangeRecord, v1: Spec, v2: Spec) -> str:
    if change.operation is None:
        return "The change is not tied to a single operation."
    parts = []
    for label, spec in (("V1", v1), ("V2", v2)):
        op = spec.operation(change.operation.method, change.operation.path)
        body = json.dumps(op.summary(), indent=1, sort_keys=True) if op else "operation does not exist in this version"
        parts.append(f"### {label}\n{body}")
    return "\n\n".join(parts)


class TestGenerator:
    __test__ = False

    def __init__(self, client: Any, cfg: GenerationConfig, model_name: str):
        self.client = client
        self.cfg = cfg
        self.model_name = model_name
        self.prompt = load_prompt(cfg.prompt_template, cfg.prompt_version)
        self.example = _load_example(cfg.prompt_version) if cfg.few_shot else NOT_PROVIDED

    def render(self, change: ChangeRecord, v1: Spec, v2: Spec, impact: Optional[dict]) -> tuple[str, str]:
        op = change.operation
        return render_variables(self.prompt, {
            "change_json": json.dumps(change_view(change), indent=2, sort_keys=True),
            "spec_section": spec_section(change, v1, v2) if self.cfg.include_spec else NOT_PROVIDED,
            "impact_section": (json.dumps(impact, indent=1, sort_keys=True)
                               if self.cfg.include_impact and impact else NOT_PROVIDED),
            "examples_section": self.example,
            "categories": ", ".join(CATEGORIES),
            "min_tests": str(self.cfg.min_tests),
            "max_tests": str(self.cfg.max_tests),
            "method": op.method if op else "(see change)",
            "path": op.path if op else "(see change)",
        })

    def _evaluate(self, text: str, attempt: int, change: ChangeRecord, v1: Spec) -> list[Candidate]:
        try:
            payload = json.loads(text)
            items = payload["tests"]
            if not isinstance(items, list):
                raise TypeError("'tests' is not a list")
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            return [Candidate(attempt, -1, text[:2000], None, [f"output is not the required JSON object: {exc}"])]
        out = []
        for i, item in enumerate(items):
            test_id = f"{change.change_id}-a{attempt}-t{i + 1}"
            try:
                test = decode_test(item, change.change_id, test_id)
            except (DecodeError, ValidationError) as exc:
                out.append(Candidate(attempt, i, item, None, _errors_of(exc)))
                continue
            report = validate(test, v1, change)
            out.append(Candidate(attempt, i, item, test, report.errors, report.warnings))
        if len(items) < self.cfg.min_tests:
            out.append(Candidate(attempt, -1, None, None,
                                 [f"only {len(items)} tests returned; at least {self.cfg.min_tests} required"]))
        return out

    @staticmethod
    def _feedback(user: str, text: str, candidates: list[Candidate]) -> str:
        problems = "\n".join(
            f"- test {c.index}: " + "; ".join(c.errors) if c.index >= 0 else "- " + "; ".join(c.errors)
            for c in candidates if not c.valid)
        return (f"{user}\n\n## Your previous answer\n{text}\n\n## Problems found by the validator\n{problems}\n\n"
                "Return the complete corrected set of tests (valid tests may be kept unchanged).")

    def generate(self, change: ChangeRecord, v1: Spec, v2: Spec, impact: Optional[dict] = None
                 ) -> GenerationResult:
        system, user = self.render(change, v1, v2, impact)
        rendered_sha = hashlib.sha256(f"{system}\n\x00\n{user}".encode()).hexdigest()
        candidates: list[Candidate] = []
        final: list[Candidate] = []
        tokens_in = tokens_out = 0
        attempts = 0
        start = time.perf_counter()
        error = None
        prompt_user = user
        for attempt in range(1, self.cfg.max_attempts + 1):
            attempts = attempt
            try:
                resp = self.client.complete(system, prompt_user, OUTPUT_SCHEMA)
            except LLMError as exc:
                error = f"{exc.kind}: {exc}"
                break
            tokens_in += resp.input_tokens or 0
            tokens_out += resp.output_tokens or 0
            text = resp.text if resp.stop_reason != "max_tokens" else ""
            final = self._evaluate(text, attempt, change, v1)
            if resp.stop_reason == "max_tokens":
                final[0].errors.append("output truncated (max_tokens)")
            candidates.extend(final)
            if all(c.valid for c in final):
                break
            prompt_user = self._feedback(user, text, final)
        provenance = GenerationProvenance(
            prompt_template=self.cfg.prompt_template, prompt_version=self.cfg.prompt_version,
            model=self.model_name, attempts=attempts, latency_ms=(time.perf_counter() - start) * 1000,
            input_tokens=tokens_in, output_tokens=tokens_out)
        return GenerationResult(change_id=change.change_id, candidates=candidates, final=final,
                                provenance=provenance, error=error, rendered_prompt_sha256=rendered_sha)
