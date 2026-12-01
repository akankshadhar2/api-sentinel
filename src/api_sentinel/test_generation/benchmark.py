"""Controlled benchmark: V1/V2 FastAPI mock services with seeded, independently labeled changes.

Layout (one directory per case)::

    benchmark/<version>/cases/<case_id>/
        app.py                 make_app(version: "v1" | "v2") -> FastAPI
        case.yaml              change records, gold labels, seeded-regression flags, hand-written reference tests
        v1.json, v2.json       OpenAPI specs exported from the apps (python -m api_sentinel.test_generation export-specs)

The specs are generated from the implementations, so each spec matches its implementation by construction.
`check_specs` fails if an app changed without re-exporting.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field

from api_sentinel.schemas import LabeledChangeRecord

from .models import TestCase, TestOutcome
from .spec_context import Spec

DEFAULT_BENCHMARK = Path("benchmark/v0.1")


class BenchmarkChange(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    record: LabeledChangeRecord
    seeded_regression: bool = Field(
        description="True if the V2 implementation makes some base-conforming V1 client request observably fail "
                    "a V1 contract expectation. This is the ground truth for regression detection."
    )
    notes: str = ""


class ReferenceTest(BaseModel):
    """A hand-written test and the outcome it must produce. Checks the harness; also a human-written baseline."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    test: TestCase
    expected_outcome: TestOutcome


class BenchmarkCaseSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    title: str
    description: str
    changes: list[BenchmarkChange] = Field(min_length=1)
    reference_tests: list[ReferenceTest] = Field(default_factory=list)


@dataclass
class BenchmarkCase:
    spec: BenchmarkCaseSpec
    directory: Path
    _module: Any = None

    @property
    def case_id(self) -> str:
        return self.spec.case_id

    @property
    def changes(self) -> list[BenchmarkChange]:
        return self.spec.changes

    def change(self, change_id: str) -> BenchmarkChange:
        for c in self.spec.changes:
            if c.record.change_id == change_id:
                return c
        raise KeyError(change_id)

    def _app_module(self) -> Any:
        if self._module is None:
            name = f"api_sentinel_benchmark_{self.case_id.replace('-', '_')}"
            spec = importlib.util.spec_from_file_location(name, self.directory / "app.py")
            if spec is None or spec.loader is None:
                raise ImportError(f"Cannot load {self.directory / 'app.py'}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            self._module = module
        return self._module

    def make_app(self, version: str) -> Any:
        """A fresh app instance (fresh in-memory state) for one test execution."""
        if version not in ("v1", "v2"):
            raise ValueError(f"version must be 'v1' or 'v2', not {version!r}")
        return self._app_module().make_app(version)

    def app_factory(self, version: str) -> Callable[[], Any]:
        return lambda: self.make_app(version)

    def spec_path(self, version: str) -> Path:
        return self.directory / f"{version}.json"

    def load_spec(self, version: str) -> Spec:
        return Spec.load(self.spec_path(version))

    def export_spec(self, version: str) -> dict[str, Any]:
        return self.make_app(version).openapi()

    def reference_tests(self) -> list[ReferenceTest]:
        return list(self.spec.reference_tests)


def load_case(directory: str | Path) -> BenchmarkCase:
    directory = Path(directory)
    spec = BenchmarkCaseSpec.model_validate(yaml.safe_load((directory / "case.yaml").read_text()))
    if spec.case_id != directory.name:
        raise ValueError(f"{directory}: case_id {spec.case_id!r} must match the directory name")
    for c in spec.changes:
        if c.record.pair_id != spec.case_id:
            raise ValueError(f"{directory}: change {c.record.change_id} has pair_id {c.record.pair_id!r}")
    return BenchmarkCase(spec=spec, directory=directory)


def load_benchmark(root: str | Path = DEFAULT_BENCHMARK, case_ids: Optional[list[str]] = None) -> list[BenchmarkCase]:
    root = Path(root)
    dirs = sorted(p for p in (root / "cases").iterdir() if (p / "case.yaml").is_file())
    cases = [load_case(d) for d in dirs if case_ids is None or d.name in case_ids]
    if case_ids is not None:
        missing = set(case_ids) - {c.case_id for c in cases}
        if missing:
            raise ValueError(f"Unknown benchmark cases: {sorted(missing)}")
    return cases


def _dump(spec: dict[str, Any]) -> str:
    return json.dumps(spec, indent=2, sort_keys=True) + "\n"


def export_specs(cases: list[BenchmarkCase]) -> list[Path]:
    written = []
    for case in cases:
        for version in ("v1", "v2"):
            path = case.spec_path(version)
            path.write_text(_dump(case.export_spec(version)))
            written.append(path)
    return written


def check_specs(cases: list[BenchmarkCase]) -> list[str]:
    """Problems where a committed spec no longer matches its implementation."""
    problems = []
    for case in cases:
        for version in ("v1", "v2"):
            path = case.spec_path(version)
            if not path.is_file():
                problems.append(f"{path} missing (run export-specs)")
            elif path.read_text() != _dump(case.export_spec(version)):
                problems.append(f"{path} is stale (run export-specs)")
    return problems
