"""`python -m api_sentinel.analysis analyze BASE REVISION`: the single-pair entry point and the Workstream 2 hand-off.

Offline: oasdiff output is replayed from the committed 1.39.0 fixtures (tests/fixtures/oasdiff/1.39.0), so no
binary is needed. One test runs the real binary when oasdiff 1.39.0 is installed and checks it matches the replay.
"""

import json
import shutil
import subprocess

import pytest

from conftest import REPO_ROOT
from api_sentinel.analysis import analyze as az
from api_sentinel.analysis.cli import main as cli_main
from api_sentinel.schemas import ChangeRecord

SPECS = REPO_ROOT / "tests" / "fixtures" / "specs"
FIX = REPO_ROOT / "tests" / "fixtures" / "oasdiff" / "1.39.0"


def replay(pair):
    def fn(base_rel, revision_rel, cwd):
        return json.loads((FIX / f"{pair}.changelog.json").read_text())
    return fn


def run(tmp_path, pair, **kw):
    out = tmp_path / pair
    summary = az.analyze_pair(SPECS / pair / "base.yaml", SPECS / pair / "revision.yaml", out, pair_id=pair,
                              findings_fn=replay(pair), log=lambda *_: None, **kw)
    return out, summary


def lines(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


class FakeReasoner:
    """Stands in for LLMImpactReasoner: returns a fixed structured impact for every record."""

    def __init__(self):
        self.calls = 0

    def predict(self, record):
        self.calls += 1
        impact = {"compatibility_assessment": "BREAKING", "confidence": "high",
                  "what_changed": {"statement": f"changed {record['change_id']}", "evidence_references": []},
                  "failing_behaviors": [], "missing_context": []}
        return {"predicted_label": "BREAKING", "confidence": "high", "details": {"structured_output": impact},
                "usage": {"input_tokens": 1, "output_tokens": 1}}


def test_output_files_and_handoff(tmp_path):
    out, s = run(tmp_path, "enum-value-removed")
    for name in ("specs/base.yaml", "specs/revision.yaml", "oasdiff_changelog.json", "analysis_records.jsonl",
                 "results.jsonl", "changes.jsonl", "handoff.json", "summary.json", "report.md"):
        assert (out / name).is_file(), name
    assert not (out / "impacts.jsonl").exists()     # rules only: no LLM
    h = json.loads((out / "handoff.json").read_text())
    assert h["handoff_version"] == az.HANDOFF_VERSION
    assert (out / h["base_spec"]).read_bytes() == (SPECS / "enum-value-removed" / "base.yaml").read_bytes()
    assert h["impacts"] is None and h["n_changes"] == len(lines(out / "changes.jsonl"))
    assert s["llm"] is None and s["oasdiff"]["version"] == "1.39.0"


def test_exported_records_are_shared_schema_change_records(tmp_path):
    out, _ = run(tmp_path, "enum-value-removed")
    rows = lines(out / "changes.jsonl")
    assert rows
    for r in rows:
        ChangeRecord.model_validate(r)              # Workstream 2 loads exactly this model
        assert "gold_label" not in r                # predictions live in attributes, never as gold
        assert r["attributes"]["classification"]["label_source"] in ("rules", "unclassified")
        assert r["change_id"].startswith(r["attributes"]["analysis_change_id"])
    param = [r for r in rows if r["rule_id"] == "request-parameter-enum-value-removed"]
    assert param and param[0]["location"]["parameter_in"] == "query"
    assert param[0]["location"]["section"] == "parameter" and param[0]["direction"] == "request"


def test_one_record_per_affected_operation(tmp_path):
    out, s = run(tmp_path, "response-property-removed")
    rows = lines(out / "changes.jsonl")
    # one shared-schema change (Pet.tag) reaching two operations -> two ChangeRecords, ids .1 and .2
    assert s["n_contract_changes"] == 1 and len(rows) == 2
    assert sorted(r["change_id"].rsplit(".", 1)[1] for r in rows) == ["1", "2"]
    assert len({r["attributes"]["analysis_change_id"] for r in rows}) == 1
    ptrs = {r["operation"]["path"]: r["location"].get("json_pointer") for r in rows}
    assert ptrs == {"/pets": "/items/properties/tag", "/pets/{petId}": "/properties/tag"}
    assert all(r["location"]["status"] == "200" and r["location"]["section"] == "response" for r in rows)


def test_rules_and_severity_reported_separately(tmp_path):
    out, _ = run(tmp_path, "param-optional-to-required")
    (r,) = [x for x in lines(out / "results.jsonl") if x["scope"] == "contract"]
    assert r["rules"]["label"] == "BREAKING" and r["label"] == "BREAKING" and r["label_source"] == "rules"
    assert r["severity_baseline"]["oasdiff_level"] == "ERR"     # reference only
    assert "BREAKING" in (out / "report.md").read_text()


def test_llm_impacts_keyed_by_exported_change_ids(tmp_path):
    reasoner = FakeReasoner()
    out, s = run(tmp_path, "response-property-removed", reasoner=reasoner, llm_model={"provider": "fake"})
    changes, impacts = lines(out / "changes.jsonl"), lines(out / "impacts.jsonl")
    assert reasoner.calls == s["n_contract_changes"] == 1          # one request per semantic change, not per op
    assert [i["change_id"] for i in impacts] == [c["change_id"] for c in changes]
    assert all(i["impact"]["compatibility_assessment"] == "BREAKING" for i in impacts)
    assert json.loads((out / "handoff.json").read_text())["impacts"] == "impacts.jsonl"
    assert all(c["attributes"]["classification"]["label_source"] == "llm_impact" for c in changes)


def test_llm_call_cap(tmp_path):
    reasoner = FakeReasoner()
    out, s = run(tmp_path, "enum-value-removed", reasoner=reasoner, max_llm_calls=1)
    assert reasoner.calls == 1 and s["n_contract_changes"] > 1
    skipped = [r for r in lines(out / "results.jsonl") if r["llm_impact"] and r["llm_impact"]["error"]]
    assert skipped and all("max-llm-calls" in r["llm_impact"]["error"] for r in skipped)


def test_refuses_existing_output_and_swagger2(tmp_path):
    out, _ = run(tmp_path, "endpoint-added")
    with pytest.raises(az.AnalyzeError, match="already exists"):
        az.analyze_pair(SPECS / "endpoint-added" / "base.yaml", SPECS / "endpoint-added" / "revision.yaml", out,
                        findings_fn=replay("endpoint-added"))
    sw = tmp_path / "sw.yaml"
    sw.write_text('swagger: "2.0"\ninfo: {title: t, version: "1"}\npaths: {/a: {get: {responses: {}}}}\n')
    with pytest.raises(az.AnalyzeError, match="Swagger 2.0"):
        az.analyze_pair(sw, SPECS / "endpoint-added" / "revision.yaml", tmp_path / "x")
    with pytest.raises(az.AnalyzeError, match="pair id"):
        az.analyze_pair(SPECS / "endpoint-added" / "base.yaml", SPECS / "endpoint-added" / "revision.yaml",
                        tmp_path / "y", pair_id="bad id!")


def test_cli_requires_model_for_paid_llm(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        cli_main(["analyze", str(SPECS / "endpoint-added" / "base.yaml"),
                  str(SPECS / "endpoint-added" / "revision.yaml"), "--llm", "impact", "--out", str(tmp_path / "o")])
    assert e.value.code == 2 and "--model" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


def _oasdiff_ok():
    if shutil.which("oasdiff") is None:
        return False
    return subprocess.run(["oasdiff", "--version"], capture_output=True, text=True).stdout.strip() \
        == "oasdiff version 1.39.0"


@pytest.mark.skipif(not _oasdiff_ok(), reason="oasdiff 1.39.0 not installed")
def test_real_oasdiff_matches_replay(tmp_path):
    pair = "response-property-removed"
    out = tmp_path / "real"
    az.analyze_pair(SPECS / pair / "base.yaml", SPECS / pair / "revision.yaml", out, pair_id=pair,
                    log=lambda *_: None)
    replayed, _ = run(tmp_path, pair)
    strip = lambda rows: [{k: v for k, v in r.items() if k != "attributes"} for r in rows]
    assert strip(lines(out / "changes.jsonl")) == strip(lines(replayed / "changes.jsonl"))


# --------------------------------------------------------------------------- LLM outcome reporting (accepted / rejected)

def _impact(assessment, likelihood, basis):
    spec = ["base.element", "revision.element", "difference"]
    return {
        "what_changed": {"statement": "GET /pets/{petId} was removed", "evidence_references": spec},
        "affected_clients": [{"client_profile": "clients calling GET /pets/{petId}", "evidence_basis": basis}],
        "failing_behaviors": [{"previously_valid_behavior": "GET /pets/{petId}", "failure_mode": "request fails",
                               "why": "the operation no longer exists", "evidence_basis": basis,
                               "likelihood": likelihood, "evidence_references": spec}],
        "direct_evidence": [{"statement": "present in base, absent in revision", "evidence_references": spec}],
        "inferred_impact": [], "assumptions": [], "missing_context": [],
        "compatibility_assessment": assessment, "confidence": "high",
    }


class StubClient:
    """Returns a fixed text through the real LLMImpactReasoner, so the frozen validator decides."""

    def __init__(self, text, stop_reason="end_turn"):
        self.text, self.stop_reason = text, stop_reason

    def complete(self, system, user, schema):
        from api_sentinel.experiments.llm import LLMResponse
        return LLMResponse(text=self.text, model="stub", input_tokens=10, output_tokens=5,
                           cache_read_input_tokens=0, cache_creation_input_tokens=0, latency_s=0.0,
                           stop_reason=self.stop_reason, fallback_used=False, request_id="req_stub")


def real_reasoner(text, stop_reason="end_turn"):
    from api_sentinel.analysis.predictors import LLMImpactReasoner
    from api_sentinel.experiments.config import DEFAULT_LABELS
    r = LLMImpactReasoner({"method": {"type": "llm_impact", "labels": DEFAULT_LABELS},
                           "prompt": {"template": az.IMPACT_PROMPT[0], "version": az.IMPACT_PROMPT[1]},
                           "model": {"provider": "fake", "name": "stub"}}, 0)
    r.client = StubClient(text, stop_reason)
    return r


# The shape of the rejected gpt-4.1 output on this fixture: "affects all" claimed on inferred grounds.
REJECTED = json.dumps(_impact("BREAKING", "affects_all_clients_using_it", "inferred_client_impact"))
ACCEPTED = json.dumps(_impact("BREAKING", "affects_all_clients_using_it", "direct_specification_evidence"))


def test_accepted_llm_output_is_used_and_handed_off(tmp_path):
    out, s = run(tmp_path, "endpoint-removed", reasoner=real_reasoner(ACCEPTED), llm_model={"provider": "fake"})
    (r,) = [x for x in lines(out / "results.jsonl") if x["scope"] == "contract"]
    assert r["llm_impact"]["status"] == "accepted" and r["label_source"] == "llm_impact"
    assert r["impact"]["compatibility_assessment"] == "BREAKING"
    assert r["llm_diagnostics"]["raw_output"] == ACCEPTED and r["llm_diagnostics"]["validation_errors"] == []
    (imp,) = lines(out / "impacts.jsonl")
    assert imp["status"] == "accepted" and imp["impact"] == r["impact"] and imp["raw_output"] == ACCEPTED
    assert s["llm"]["outcomes"]["accepted"] == 1
    report = (out / "report.md").read_text()
    assert "LLM impact reasoning: attempted" in report and "accepted: BREAKING" in report
    assert "LLM impact not used" not in report


def test_rejected_llm_output_falls_back_to_rules_and_keeps_diagnostics(tmp_path):
    out, s = run(tmp_path, "endpoint-removed", reasoner=real_reasoner(REJECTED), llm_model={"provider": "fake"})
    (r,) = [x for x in lines(out / "results.jsonl") if x["scope"] == "contract"]
    # classification unchanged: rules-v1 decides when the LLM output is rejected
    assert r["label"] == r["rules"]["label"] == "BREAKING" and r["label_source"] == "rules"
    assert r["llm_impact"]["status"] == "rejected" and r["llm_impact"]["label"] is None
    assert r["impact"] is None
    diag = r["llm_diagnostics"]
    assert diag["raw_output"] == REJECTED and diag["error_kind"] == "invalid_response"
    assert any("must rest on direct specification evidence" in e for e in diag["validation_errors"])
    assert s["llm"]["outcomes"]["rejected"] == 1 and s["labels"] == {"BREAKING": 1}


def test_rejected_llm_output_never_reaches_the_handoff(tmp_path):
    out, _ = run(tmp_path, "endpoint-removed", reasoner=real_reasoner(REJECTED), llm_model={"provider": "fake"})
    (imp,) = lines(out / "impacts.jsonl")
    assert imp["impact"] is None and imp["status"] == "rejected"        # Workstream 2 reads only change_id + impact
    assert imp["raw_output"] == REJECTED and imp["validation_errors"]   # kept for diagnosis, never as impact
    for c in lines(out / "changes.jsonl"):
        attrs = c["attributes"]["classification"]
        assert attrs["llm_impact"]["status"] == "rejected"
        assert "raw_output" not in json.dumps(attrs) and REJECTED not in json.dumps(c)


def test_report_shows_rejection_reason(tmp_path):
    out, _ = run(tmp_path, "endpoint-removed", reasoner=real_reasoner(REJECTED), llm_model={"provider": "fake"})
    report = (out / "report.md").read_text()
    assert f"LLM impact reasoning: attempted ({'/'.join(az.IMPACT_PROMPT)}" in report and "1 rejected" in report
    assert "rejected (failed validation)" in report and "| rules |" in report
    assert "## LLM impact not used" in report
    assert "must rest on direct specification evidence" in report


def test_truncated_and_failed_calls_are_not_accepted(tmp_path):
    out, _ = run(tmp_path, "endpoint-removed", reasoner=real_reasoner(ACCEPTED, stop_reason="max_tokens"))
    (r,) = [x for x in lines(out / "results.jsonl") if x["scope"] == "contract"]
    assert r["llm_impact"]["status"] == "rejected" and r["impact"] is None and r["label_source"] == "rules"
    assert "truncated" in (out / "report.md").read_text()

    class Broken:
        def predict(self, record):
            return {"predicted_label": None, "error": "rate limited", "error_kind": "rate_limit"}

    out2, s2 = run(tmp_path / "b", "endpoint-removed", reasoner=Broken())
    (r2,) = [x for x in lines(out2 / "results.jsonl") if x["scope"] == "contract"]
    assert r2["llm_impact"]["status"] == "error" and r2["label_source"] == "rules"
    assert s2["llm"]["outcomes"]["error"] == 1


def test_rules_only_report_says_llm_not_run(tmp_path):
    out, _ = run(tmp_path, "endpoint-removed")
    report = (out / "report.md").read_text()
    assert "LLM impact reasoning: not run (rules only)" in report and "| not run |" in report
