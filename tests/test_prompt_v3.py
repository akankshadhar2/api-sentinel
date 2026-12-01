"""Amendment A2: prompt impact_reasoning/v3, adopted 2026-11-28 (docs/METHODOLOGY_FREEZE.md §12). Offline, deterministic.

What these tests do and do not show:
- v1/v2 files are unchanged; v3 is a new file with its own recorded fingerprint, the same output schema, the same
  input allowlist and the same validator.
- The recorded LIVE gpt-4.1-2025-04-14 outputs in tests/fixtures/llm/a2/ are replayed through the unchanged validator:
  the two v2 outputs are still rejected with the A2 error (validation is not weakened), and the two v3 outputs pass.
  These are recordings of real calls, used as regression data. They are NOT evidence that a future live call will
  succeed; the opt-in live test (tests/test_live_impact.py) checks that.
"""

import json
import re

import pytest

from conftest import REPO_ROOT
from api_sentinel.analysis import analyze as az
from api_sentinel.analysis import llm_outputs as lo
from api_sentinel.analysis.predictors import LLMImpactReasoner
from api_sentinel.experiments.config import DEFAULT_LABELS
from api_sentinel.experiments.prompts import PROMPTS_DIR, load_prompt

V1_SHA = "5f07b5f0b9bb3407e3f3aad49e418e01acda8aa73402aa23f6f2b47431b2084f"
V2_SHA = "ac91fb570218d4243ed98e79c4cbeadb4f12d0f87c65ed6bc853bb91c4c3d3a5"
V3_SHA = "fbc41a19e3fe1f9523db891186f828e956caa21ff7ea9dc797dd43403c5ca81b"
A2_ERROR = "a failure claimed for all clients must rest on direct specification evidence, not inference"
REC = REPO_ROOT / "tests" / "fixtures" / "llm" / "a2"
SPECS = REPO_ROOT / "tests" / "fixtures" / "specs"
FIX = REPO_ROOT / "tests" / "fixtures" / "oasdiff" / "1.39.0"
RUNTIME_CODE = re.compile(r"\b[45]\d\d\b")


def reasoner(version):
    return LLMImpactReasoner({"method": {"type": "llm_impact", "labels": DEFAULT_LABELS},
                              "prompt": {"template": "impact_reasoning", "version": version},
                              "model": {"provider": "fake", "name": "offline"}}, 0)


def recorded(name):
    return json.loads((REC / f"{name}.json").read_text())


def endpoint_removed_record(tmp_path):
    out = tmp_path / "er"
    az.analyze_pair(SPECS / "endpoint-removed" / "base.yaml", SPECS / "endpoint-removed" / "revision.yaml", out,
                    pair_id="endpoint-removed", log=lambda *_: None,
                    findings_fn=lambda *a: json.loads((FIX / "endpoint-removed.changelog.json").read_text()))
    return json.loads((out / "analysis_records.jsonl").read_text().splitlines()[0])


# ----------------------------------------------------------------------------- fingerprints and file integrity

def test_fingerprints_v1_v2_unchanged_v3_recorded():
    assert load_prompt("impact_reasoning", "v1").sha256 == V1_SHA
    assert load_prompt("impact_reasoning", "v2").sha256 == V2_SHA
    assert load_prompt("impact_reasoning", "v3").sha256 == V3_SHA, "v3 must not change once published"


def test_v3_keeps_v2_system_prompt_and_all_other_v2_instructions():
    v2, v3 = load_prompt("impact_reasoning", "v2"), load_prompt("impact_reasoning", "v3")
    assert v2.system == v3.system
    # Exactly these v2 lines were rewritten by A2; every other v2 line must survive verbatim.
    replaced = {"- Direct evidence = what the cited specification evidence items show. Inferred impact = anything about clients.",
                "Every inferred impact must state its assumptions.",
                "specification evidence (e.g. a new required request property);"}
    v3_lines = {ln.strip() for ln in v3.user.splitlines()}
    missing = [ln.strip() for ln in v2.user.splitlines()
               if ln.strip() and ln.strip() not in replaced and ln.strip() not in v3_lines]
    assert missing == [], f"v3 dropped v2 instructions: {missing}"


IMPACT_CONFIGS = ("change_analysis_llm_impact_dev.yaml", "change_analysis_llm_impact_dev_openai.yaml",
                  "change_analysis_llm_impact_offline.yaml", "change_analysis_llm_impact_eval.yaml")


def test_freeze_document_records_a2_proposal_results_and_adoption():
    doc = (REPO_ROOT / "docs" / "METHODOLOGY_FREEZE.md").read_text()
    for needle in ("A2: added prompt `impact_reasoning/v3`", V3_SHA, V2_SHA, "Status: PROPOSED",
                   "C1 MET", "C2 PARTIALLY MET", "Decision: ADOPTED (2026-11-28, by the dataset owner)",
                   "stripe-api--2026-08--2026-09#c-554a6eb561f8", "not to a v3 regression",
                   "| Impact prompt | **FROZEN: `impact_reasoning/v3`**"):
        assert needle in doc, needle


@pytest.mark.parametrize("name", IMPACT_CONFIGS)
def test_all_impact_configs_pin_v3(name):
    import yaml
    cfg = yaml.safe_load((REPO_ROOT / "experiments" / "configs" / name).read_text())
    assert cfg["prompt"] == {"template": "impact_reasoning", "version": "v3"}, name
    assert cfg["method"]["type"] == "llm_impact"


def test_analyze_defaults_to_the_frozen_prompt():
    assert az.IMPACT_PROMPT == ("impact_reasoning", "v3")


# ----------------------------------------------------------------------------- v3 rendering

def test_v3_same_output_schema_and_input_allowlist_as_v2(tmp_path):
    rec = endpoint_removed_record(tmp_path)
    r2, r3 = reasoner("v2"), reasoner("v3")
    _, u2, ids2, sids2 = r2.render(rec)
    _, u3, ids3, sids3 = r3.render(rec)
    assert (ids2, sids2) == (ids3, sids3)
    assert r2.schema(ids2) == r3.schema(ids3)
    for forbidden in ('"rule_id"', '"tool_severity"', "api-path-removed-without-deprecation"):
        assert forbidden not in u3
    assert "Specification evidence IDs (taken from the two specification versions): " + ", ".join(sids3) in u3


def test_v3_defines_evidence_basis_for_failing_behaviors(tmp_path):
    _, user, _, _ = reasoner("v3").render(endpoint_removed_record(tmp_path))
    assert '"evidence_basis" (in "affected_clients" and "failing_behaviors")' in user
    assert "MUST have evidence_basis direct_specification_evidence" in user
    assert "Inferred impact = anything about clients" not in user          # the contradictory v2 sentence
    assert "Operation removed" in user and "Optional request parameter became required" in user
    assert "Do NOT state specific runtime behavior" in user


# ----------------------------------------------------------------------------- recorded live outputs vs the validator

@pytest.mark.parametrize("fixture", ["endpoint-removed", "param-optional-to-required"])
def test_recorded_v2_failures_are_still_rejected(fixture):
    """The exact A2 failure pattern: validation is unchanged and not weakened."""
    r = recorded(f"v2-{fixture}")
    assert r["prompt"] == "impact_reasoning/v2" and r["prompt_sha256"] == V2_SHA and r["status"] == "rejected"
    with pytest.raises(lo.OutputInvalid) as e:
        lo.validate_impact(r["raw_output"], r["evidence_ids"], r["spec_evidence_ids"])
    assert e.value.errors == [f"$.failing_behaviors[0]: {A2_ERROR}"]
    fb = json.loads(r["raw_output"])["failing_behaviors"][0]
    assert (fb["likelihood"], fb["evidence_basis"]) == ("affects_all_clients_using_it", "inferred_client_impact")


@pytest.mark.parametrize("fixture", ["endpoint-removed", "param-optional-to-required"])
def test_recorded_v3_outputs_pass_the_unchanged_validator(fixture):
    r = recorded(f"v3-{fixture}")
    assert r["prompt"] == "impact_reasoning/v3" and r["prompt_sha256"] == V3_SHA
    assert r["model"] == "gpt-4.1-2025-04-14" and r["status"] == "accepted" and r["request_id"]
    out = lo.validate_impact(r["raw_output"], r["evidence_ids"], r["spec_evidence_ids"])
    assert out["compatibility_assessment"] == "BREAKING"
    for b in out["failing_behaviors"]:
        if b["likelihood"] == "affects_all_clients_using_it":
            assert b["evidence_basis"] == "direct_specification_evidence"
    strict = json.dumps([out["what_changed"], out["failing_behaviors"], out["direct_evidence"]])
    assert not RUNTIME_CODE.search(strict), "status codes may appear only in inferred_impact / missing_context"


# ----------------------------------------------------------------------------- analyze records the prompt it ran

def test_analyze_records_the_prompt_version_and_fingerprint_it_used(tmp_path):
    """Bookkeeping only (the offline fake provider answers): the summary must name v3 when v3 ran."""
    out = tmp_path / "o"
    az.analyze_pair(SPECS / "endpoint-removed" / "base.yaml", SPECS / "endpoint-removed" / "revision.yaml", out,
                    pair_id="endpoint-removed", reasoner=reasoner("v3"), llm_model={"provider": "fake"},
                    log=lambda *_: None,
                    findings_fn=lambda *a: json.loads((FIX / "endpoint-removed.changelog.json").read_text()))
    s = json.loads((out / "summary.json").read_text())
    assert s["llm"]["prompt"] == "impact_reasoning/v3" and s["llm"]["prompt_sha256"] == V3_SHA
    assert "impact_reasoning/v3" in (out / "report.md").read_text()
    assert json.loads((out / "handoff.json").read_text())["impact_schema"].startswith("impact_reasoning/v3")


def test_v3_file_exists_next_to_v1_and_v2():
    assert {p.name for p in (PROMPTS_DIR / "impact_reasoning").glob("v*.yaml")} >= {"v1.yaml", "v2.yaml", "v3.yaml"}
