"""Integration with Workstream 1 (records, rule classifier, impact reasoner), the record/spec cross-check, and the
pytest regression-suite runner."""

import json
import subprocess
import sys

import pytest
from tg_helpers import BENCHMARK, REPO_ROOT

from api_sentinel.analysis.predictors import StructuredRuleClassifier
from api_sentinel.analysis.records import FORBIDDEN_LLM_FIELDS, LLM_INPUT_FIELDS, llm_view, spec_ids
from api_sentinel.experiments.config import DEFAULT_LABELS
from api_sentinel.schemas import ChangeRecord
from api_sentinel.test_generation.benchmark import BenchmarkCase, BenchmarkCaseSpec, load_benchmark
from api_sentinel.test_generation.crosscheck import cross_check
from api_sentinel.test_generation.impact_adapter import (
    analysis_direction,
    case_records,
    export_records,
    generate_impacts,
)
from api_sentinel.test_generation.runner import load_impacts

CASES = {c.case_id: c for c in load_benchmark(BENCHMARK)}
# Workstream 1's resolver has no locator for these rules (custom rule id; api-security-anonymous-access-removed), on any data.
NOT_LOCATABLE = {"inventory-description-changed#c1", "reports-api-key-required#c1"}


def _record(case_id):
    return case_records(CASES[case_id])[0]


# --------------------------------------------------------------------------- direction mapping

@pytest.mark.parametrize("direction, expected", [
    ("request", "request"), ("parameter", "request"), ("response", "response"), ("security", None), ("global", None)])
def test_direction_mapping(direction, expected):
    rec = CASES["orders-status-required"].changes[0].record.model_copy(update={"direction": direction})
    assert analysis_direction(rec) == expected


def test_parameter_changes_reach_workstream1_as_request():
    assert _record("tickets-priority-enum-removed")["direction"] == "request"
    assert _record("reports-api-key-required")["direction"] is None


# --------------------------------------------------------------------------- records in Workstream 1 format

def test_records_have_the_real_record_shape():
    real = json.loads((REPO_ROOT / "data/analysis/pilot_v0.1/dev.jsonl").read_text().splitlines()[0])
    synthetic_only = {"provenance", "benchmark_case"}
    real_only = {"dev_source"}
    for rec in (r for c in CASES.values() for r in case_records(c)):
        assert set(rec) - synthetic_only == set(real) - real_only, rec["change_id"]
        assert rec["split_role"] == "synthetic" and rec["provenance"] == "synthetic"
        assert "gold_label" not in rec
        view = llm_view(rec)  # raises on any forbidden field
        assert set(view) == set(LLM_INPUT_FIELDS) and not FORBIDDEN_LLM_FIELDS & set(view)


def test_workstream1_resolver_locates_and_confirms_each_change():
    for rec in (r for c in CASES.values() for r in case_records(c)):
        ev = rec["evidence"]
        if rec["change_id"] in NOT_LOCATABLE:
            assert ev["manual_lookup_reasons"] == ["element_not_located_in_either_spec"]
            continue
        assert ev["change_visible_at_location"] is True, rec["change_id"]
        assert not ev["manual_spec_lookup_required"], (rec["change_id"], ev["manual_lookup_reasons"])
        assert spec_ids(rec), rec["change_id"]


def test_parent_requiredness_is_resolved():
    base = _record("users-email-removed")["evidence"]["base"]
    assert base["parent"]["property"] == "email" and base["parent"]["property_required_in_parent"] is True
    assert _record("users-email-removed")["evidence"]["difference"] == {"element": "removed"}
    diff = _record("tickets-priority-enum-removed")["evidence"]["difference"]["differences"]
    assert diff[0]["kind"] == "list_changed" and diff[0]["removed_values"] == ["medium"]


def test_rule_classifier_runs_on_every_record():
    clf = StructuredRuleClassifier({"method": {"labels": DEFAULT_LABELS}}, 0)
    preds = {r["change_id"]: clf.predict(r) for c in CASES.values() for r in case_records(c)}
    abstained = {cid for cid, p in preds.items() if p["predicted_label"] is None}
    # Workstream 1 rules-v1 has no rule for documentation-only changes, nor for oasdiff's
    # api-security-anonymous-access-removed (ERR); it only knows api-security-added.
    assert abstained == {"inventory-description-changed#c1", "reports-api-key-required#c1"}
    assert preds["tickets-priority-enum-removed#c1"]["predicted_label"] == "BREAKING"  # needs direction=request
    assert preds["users-email-removed#c1"]["predicted_label"] == "BREAKING"            # needs parent requiredness


def test_export_records(tmp_path):
    out = tmp_path / "v0.1"
    manifest = export_records(list(CASES.values()), out, root=REPO_ROOT)
    records = [json.loads(x) for x in (out / "records.jsonl").read_text().splitlines()]
    labels = [json.loads(x) for x in (out / "labels_provisional.jsonl").read_text().splitlines()]
    assert len(records) == len(labels) == manifest["n_records"] == len(CASES)
    assert all("gold_label" not in r for r in records)
    assert {lab["label_status"] for lab in labels} == {"provisional_author_proposed"}
    assert records[0]["base_spec"]["analyzed_file"].startswith("benchmark/v0.1/cases/")
    assert set(manifest["manual_spec_lookup_required"]) == NOT_LOCATABLE


def test_generate_impacts_with_offline_reasoner(tmp_path):
    out = tmp_path / "impacts.jsonl"
    rows = generate_impacts([CASES["users-email-removed"], CASES["search-limit-relaxed"]],
                            {"provider": "fake", "name": "fake"}, out, log=lambda _: None)
    assert all(r["impact"] and r["error"] is None for r in rows)
    impacts = load_impacts(str(out))
    assert set(impacts) == {"users-email-removed#c1", "search-limit-relaxed#c1"}
    assert "failing_behaviors" in impacts["users-email-removed#c1"]


def test_load_workstream_one_predictions(tmp_path):
    path = tmp_path / "predictions.jsonl"
    impact = {"failing_behaviors": ["A client reads a removed field."]}
    rows = [
        {"change_id": "c1", "details": {"structured_output": impact}, "error": None},
        {"change_id": "c2", "details": None, "error": "model call failed"},
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    assert load_impacts(str(path)) == {"c1": impact, "c2": None}


# --------------------------------------------------------------------------- record/spec cross-check

def test_all_records_match_their_specs():
    problems = [p for c in CASES.values() for p in cross_check(c)]
    assert problems == []


def _mutated(case_id: str, **record_updates) -> BenchmarkCase:
    case = CASES[case_id]
    ch = case.changes[0]
    rec = ChangeRecord.model_validate({**ch.record.model_dump(mode="json", exclude={"gold_label"}),
                                       **record_updates})
    data = case.spec.model_dump(mode="json")
    data["changes"][0]["record"] = {**rec.model_dump(mode="json"), "gold_label": "BREAKING"}
    return BenchmarkCase(spec=BenchmarkCaseSpec.model_validate(data), directory=case.directory)


@pytest.mark.parametrize("case_id, updates, expect", [
    ("users-email-removed", {"before": {"name": "email", "type": "integer"}}, "before.type"),
    ("users-email-removed", {"before": {"name": "email", "required": False}}, "before.required"),
    ("users-email-removed", {"after": {"name": "email"}}, "after: record describes"),
    ("profiles-bio-maxlength", {"after": {"name": "bio", "maxLength": 40}}, "after.maxLength"),
    ("orders-sort-added", {"before": {"name": "sort"}}, "the element is absent in the spec"),
    ("users-create-bio-added", {"before": None, "after": {"name": "bio", "nullable": False}}, "after.nullable"),
    ("tickets-priority-enum-removed", {"after": {"enum": ["low", "medium", "high"]}}, "after.enum"),
    ("reports-api-key-required", {"after": {"OtherScheme": []}}, "after.security"),
])
def test_cross_check_detects_wrong_records(case_id, updates, expect):
    problems = cross_check(_mutated(case_id, **updates))
    assert any(expect in p for p in problems), problems


# --------------------------------------------------------------------------- pytest regression suite

def test_pytest_suite_reports_regressions_as_failures():
    proc = subprocess.run(
        [sys.executable, "-m", "api_sentinel.test_generation", "--benchmark", str(BENCHMARK), "suite",
         "--cases", "users-email-removed,orders-sort-added"],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 1, proc.stdout + proc.stderr  # pytest exit code 1 = some tests failed
    assert "1 failed, 2 passed, 1 skipped" in proc.stdout
    assert "ref-users-email-removed-1" in proc.stdout


def test_committed_export_is_up_to_date(tmp_path):
    """data/synthetic/v0.1 must be re-exported whenever the benchmark changes."""
    committed = REPO_ROOT / "data" / "synthetic" / "v0.1"
    export_records(list(CASES.values()), tmp_path, root=REPO_ROOT)
    for name in ("records.jsonl", "labels_provisional.jsonl"):
        assert (tmp_path / name).read_text() == (committed / name).read_text(), \
            f"{name} is stale: run python -m api_sentinel.test_generation export-records"
