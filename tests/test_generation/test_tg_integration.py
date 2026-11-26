"""Integration with Workstream 1 (impact reasoner) and the pytest regression-suite runner."""

import json
import subprocess
import sys

from tg_helpers import BENCHMARK, REPO_ROOT

from api_sentinel.analysis.records import FORBIDDEN_LLM_FIELDS, llm_view, spec_ids
from api_sentinel.test_generation.benchmark import load_benchmark
from api_sentinel.test_generation.impact_adapter import build_analysis_record, generate_impacts
from api_sentinel.test_generation.runner import load_impacts

CASES = {c.case_id: c for c in load_benchmark(BENCHMARK)}


def _record(case_id):
    c = CASES[case_id]
    return build_analysis_record(c.changes[0].record, c.load_spec("v1"), c.load_spec("v2"), case_id)


def test_analysis_record_has_spec_evidence_and_no_leaks():
    rec = _record("users-email-removed")
    view = llm_view(rec)  # raises if a forbidden field leaks
    assert not FORBIDDEN_LLM_FIELDS & set(view)
    items = {i["id"]: i for i in rec["evidence_items"]}
    assert items["base.element"]["status"] == "present" and items["base.element"]["value"]["type"] == "string"
    assert items["revision.element"]["status"] == "not_found"
    assert {"base.element", "revision.element", "base.operation"} <= set(spec_ids(rec))


def test_analysis_record_for_parameter_and_endpoint_changes():
    items = {i["id"]: i for i in _record("orders-status-required")["evidence_items"]}
    assert items["base.element"]["value"]["required"] is False
    assert items["revision.element"]["value"]["required"] is True
    items = {i["id"]: i for i in _record("items-delete-removed")["evidence_items"]}
    assert items["base.element"]["status"] == "present" and items["revision.element"]["status"] == "not_found"


def test_generate_impacts_with_offline_reasoner(tmp_path):
    out = tmp_path / "impacts.jsonl"
    cases = [CASES["users-email-removed"], CASES["search-limit-relaxed"]]
    rows = generate_impacts(cases, {"provider": "fake", "name": "fake"}, out, log=lambda _: None)
    assert all(r["impact"] and r["error"] is None for r in rows)
    impacts = load_impacts(str(out))
    assert set(impacts) == {"users-email-removed#c1", "search-limit-relaxed#c1"}
    assert "failing_behaviors" in impacts["users-email-removed#c1"]


def test_pytest_suite_reports_regressions_as_failures():
    proc = subprocess.run(
        [sys.executable, "-m", "api_sentinel.test_generation", "--benchmark", str(BENCHMARK), "suite",
         "--cases", "users-email-removed,orders-sort-added"],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 1, proc.stdout + proc.stderr  # pytest exit code 1 = some tests failed
    assert "1 failed, 2 passed, 1 skipped" in proc.stdout
    assert "ref-users-email-removed-1" in proc.stdout
