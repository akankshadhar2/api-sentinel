"""Prompt versioning for the impact reasoner: v1 must stay byte-identical; v2 separates specification evidence
from context evidence. Grounding validation is unchanged (the v1 failure mode is still rejected). Offline only."""

import hashlib
import json
import subprocess

import pytest

from api_sentinel.analysis import llm_outputs as lo
from api_sentinel.analysis.predictors import LLMCompatibilityClassifier, LLMImpactReasoner
from api_sentinel.analysis.records import CONTEXT_ITEM_IDS, SPEC_ITEM_IDS
from api_sentinel.experiments.config import resolve_config
from api_sentinel.experiments.prompts import PROMPTS_DIR, load_prompt
from conftest import REPO_ROOT, read_jsonl

DEV = {r["change_id"]: r for r in read_jsonl(REPO_ROOT / "data" / "analysis" / "pilot_v0.1" / "dev.jsonl")}
STRIPE_ENUM = "stripe-api--2026-08--2026-09#c-554a6eb561f8"
STRIPE_MAXLEN = "stripe-api--2026-08--2026-09#c-2d4c3abfe50c"
DO_SCHEMA = "digitalocean-api-v2--2026-09--2026-10#c-44f4742f9663"
DO_PROP = "digitalocean-api-v2--2026-08--2026-09#c-6a7dc35f4511"

# Frozen BEFORE the v2 change. The impact_reasoning/v1 values equal the rendered_prompt_sha256 recorded in the real
# OpenAI run change-analysis-llm-impact-dev-openai-20261124T060608Z-2615a2da (what the model was actually sent).
V1_FILE_SHA = {"impact_reasoning": "5f07b5f0b9bb3407e3f3aad49e418e01acda8aa73402aa23f6f2b47431b2084f",
               "compatibility_classification": "7346fd67b37399000c5bd45cc06e40b6149c3ca9922df16e96323ff80f6cd192"}
V1_RENDERED_SHA = {
    "impact_reasoning": {
        STRIPE_ENUM: "e11d29fb0060c7ada2529e975cff27fc365ed42586e58b0233708ae32e671582",
        DO_SCHEMA: "9e1e1ff229ab24999e7aac553c2d8bbf0c79ceef600f141f0696877cf9f35a85",
        DO_PROP: "1dd3e31b113d8a289648804fb6259c7a8397b0fb0d545c45885186e25355eafd",
        STRIPE_MAXLEN: "7dee3d2ce145ac8984b5818530b54ac1f18062632b10ddcb9f7c072a0c4616ae",
    },
    "compatibility_classification": {
        STRIPE_ENUM: "d05d4282ca37d9bb0a04b028450232679520dfc7062032ffab017db868f1285e",
        STRIPE_MAXLEN: "9ea075d918222c3c8cc390095c65a2d779f2d84a947e925bedfa6c8404eb61fc",
        DO_PROP: "8d85d901f815c0d020aaa9671f7dd35c55b211441f0b4b7c6e861147b9241e18",
    },
}


def predictor(template, version, **method_extra):
    cls = LLMImpactReasoner if template == "impact_reasoning" else LLMCompatibilityClassifier
    method = "llm_impact" if template == "impact_reasoning" else "llm_compatibility"
    cfg = resolve_config({"experiment": {"name": "t"},
                          "dataset": {"name": "d", "version": "v", "split": "s", "labeled": False},
                          "method": {"type": method, **method_extra},
                          "model": {"provider": "fake", "name": "offline", "fallbacks": None},
                          "prompt": {"template": template, "version": version}})
    return cls(cfg, 1)


def rendered_sha(p, record):
    system, user, _, _ = p.render(record)
    return hashlib.sha256((system + "\n\x00\n" + user).encode()).hexdigest()


# ----------------------------------------------------------------------------- v1 regression

@pytest.mark.parametrize("template", sorted(V1_RENDERED_SHA))
def test_v1_prompt_file_and_rendered_prompts_are_byte_identical(template):
    p = predictor(template, "v1")
    assert p.prompt.sha256 == V1_FILE_SHA[template]
    for cid, sha in V1_RENDERED_SHA[template].items():
        assert rendered_sha(p, DEV[cid]) == sha, f"v1 rendering changed for {cid}"


def test_v1_files_unchanged_since_commit():
    for template in V1_FILE_SHA:
        rel = f"src/api_sentinel/prompts/{template}/v1.yaml"
        try:
            committed = subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=REPO_ROOT, capture_output=True,
                                       check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            pytest.skip("git history unavailable")
        assert (REPO_ROOT / rel).read_bytes() == committed


def test_v1_does_not_use_the_new_variables():
    for template in V1_FILE_SHA:
        text = (PROMPTS_DIR / template / "v1.yaml").read_text()
        assert "$spec_evidence_ids" not in text and "$context_evidence_ids" not in text


# ----------------------------------------------------------------------------- v2 rendering

def test_v2_is_a_new_file_with_its_own_fingerprint():
    v1, v2 = load_prompt("impact_reasoning", "v1"), load_prompt("impact_reasoning", "v2")
    assert v1.sha256 != v2.sha256 and v1.system == v2.system


@pytest.mark.parametrize("cid", [STRIPE_ENUM, STRIPE_MAXLEN, DO_PROP, DO_SCHEMA])
def test_v2_lists_specification_and_context_ids_per_record(cid):
    p = predictor("impact_reasoning", "v2")
    _, user, ids, sids = p.render(DEV[cid])
    cids = [i for i in ids if i in CONTEXT_ITEM_IDS]
    assert set(sids) <= set(SPEC_ITEM_IDS) and not set(sids) & set(cids) and set(sids) | set(cids) == set(ids)
    assert f"Specification evidence IDs (taken from the two specification versions): {', '.join(sids)}" in user
    assert f"Context evidence IDs (NOT specification evidence): {', '.join(cids)}" in user
    assert "$" not in user.split("## Change (JSON)")[0], "unrendered template variable"


def test_v2_evidence_instructions():
    _, user, _, _ = predictor("impact_reasoning", "v2").render(DEV[STRIPE_ENUM])
    assert '"operations.affected" is contextual information' in user
    assert "it is NOT specification evidence" in user
    assert ('"what_changed" and EVERY "direct_evidence" statement must each cite at least one SPECIFICATION '
            'evidence ID') in user
    assert "(from: base.element, revision.element, difference, base.operation, revision.operation)" in user
    assert 'must cite "base.operation" or "revision.operation" when present' in user
    assert "whose pointer contains that operation's" in user
    assert "never as the only citation" in user


def test_v2_with_no_specification_evidence_says_none():
    p = predictor("impact_reasoning", "v2", evidence_mode="description_only")
    _, user, ids, sids = p.render(DEV[STRIPE_ENUM])
    assert sids == [] and "Specification evidence IDs (taken from the two specification versions): none" in user
    assert "Context evidence IDs (NOT specification evidence): change.description, operations.affected" in user


def test_v2_keeps_the_llm_input_allowlist():
    r = DEV[STRIPE_ENUM]
    _, user, _, _ = predictor("impact_reasoning", "v2").render(r)
    assert r["rule_id"] not in user and '"tool_severity"' not in user and "gold_label" not in user


def test_v2_uses_the_same_output_schema_as_v1():
    r = DEV[STRIPE_ENUM]
    p1, p2 = predictor("impact_reasoning", "v1"), predictor("impact_reasoning", "v2")
    ids = p1.render(r)[2]
    assert p1.schema(ids) == p2.schema(p2.render(r)[2]) == lo.impact_schema(ids)


# ----------------------------------------------------------------------------- grounding is NOT weakened

def real_run_output(direct_refs_last):
    """Shape of the invalid v1 output observed on STRIPE_ENUM (statements abbreviated)."""
    return json.dumps({
        "what_changed": {"statement": "enum value added", "evidence_references": ["base.element", "difference"]},
        "affected_clients": [{"client_profile": "c", "evidence_basis": "inferred_client_impact"}],
        "failing_behaviors": [{"previously_valid_behavior": "b", "failure_mode": "f", "why": "w",
                               "evidence_basis": "inferred_client_impact", "likelihood": "depends_on_client_behavior",
                               "evidence_references": ["difference"]}],
        "direct_evidence": [{"statement": "base lacks the value", "evidence_references": ["base.element"]},
                            {"statement": "This affects POST /v1/webhook_endpoints.",
                             "evidence_references": direct_refs_last}],
        "inferred_impact": [{"statement": "s", "assumptions": ["A1"], "evidence_references": ["difference"]}],
        "assumptions": ["A1"], "missing_context": ["m"],
        "compatibility_assessment": "POTENTIALLY_BREAKING", "confidence": "high"})


def test_operations_affected_alone_is_still_rejected():
    r = DEV[STRIPE_ENUM]
    _, _, ids, sids = predictor("impact_reasoning", "v2").render(r)
    with pytest.raises(lo.OutputInvalid, match=r"direct_evidence\[1\]: cites no specification evidence"):
        lo.validate_impact(real_run_output(["operations.affected"]), ids, sids)


@pytest.mark.parametrize("refs", [["base.operation"], ["revision.operation", "operations.affected"], ["base.element"]])
def test_operation_claims_citing_specification_items_pass(refs):
    r = DEV[STRIPE_ENUM]
    _, _, ids, sids = predictor("impact_reasoning", "v2").render(r)
    assert lo.validate_impact(real_run_output(refs), ids, sids)


def test_v2_runs_through_the_runner_with_the_fake_provider(project):
    from api_sentinel.experiments.runner import run_experiment
    cfg = resolve_config({
        "experiment": {"name": "v2", "seed": 13},
        "dataset": {"name": "real-pilot", "version": "v0.1", "split": "dev", "labeled": False, "limit": 4,
                    "path": str(REPO_ROOT / "data" / "analysis" / "pilot_v0.1" / "dev.jsonl")},
        "method": {"type": "llm_impact"},
        "model": {"provider": "fake", "name": "offline", "fallbacks": None},
        "prompt": {"template": "impact_reasoning", "version": "v2"}})
    out = run_experiment(cfg, project, log=lambda *_: None)
    meta = json.loads((out / "metadata.json").read_text())
    assert meta["status"] == "completed" and meta["prompt"]["version"] == "v2"
    assert meta["prompt"]["sha256"] == load_prompt("impact_reasoning", "v2").sha256
    assert all(p["details"]["prompt_template"] == "impact_reasoning/v2" for p in read_jsonl(out / "predictions.jsonl"))


# ----------------------------------------------------------------------------- frozen selection (amendment A1)

V2_FILE_SHA = "ac91fb570218d4243ed98e79c4cbeadb4f12d0f87c65ed6bc853bb91c4c3d3a5"
V1_RUN = "change-analysis-llm-impact-dev-openai-20261124T060608Z-2615a2da"
V2_RUN = "change-analysis-llm-impact-dev-openai-20261124T061507Z-cb8dc7e4"


V3_FILE_SHA = "fbc41a19e3fe1f9523db891186f828e956caa21ff7ea9dc797dd43403c5ca81b"


def test_frozen_impact_prompt_is_v3_and_v2_is_unchanged():
    """A1 froze v2; A2 (2026-11-28) superseded it with v3. Both files keep their recorded fingerprints."""
    import yaml
    assert load_prompt("impact_reasoning", "v2").sha256 == V2_FILE_SHA, "v2 must not change once published"
    assert load_prompt("impact_reasoning", "v3").sha256 == V3_FILE_SHA, "v3 must not change once frozen"
    cfg = yaml.safe_load((REPO_ROOT / "experiments" / "configs" / "change_analysis_llm_impact_eval.yaml").read_text())
    assert cfg["prompt"] == {"template": "impact_reasoning", "version": "v3"}
    assert cfg["experiment"]["stage"] == "final_evaluation"
    # Classifier-based final configs keep the classifier v1 prompt.
    for name in ("change_analysis_llm_compat_eval.yaml", "change_analysis_hybrid_eval.yaml",
                 "change_analysis_ablation_eval.yaml"):
        c = yaml.safe_load((REPO_ROOT / "experiments" / "configs" / name).read_text())
        assert c["prompt"] == {"template": "compatibility_classification", "version": "v1"}, name


def test_v1_is_preserved_alongside_v2():
    assert (PROMPTS_DIR / "impact_reasoning" / "v1.yaml").is_file()
    assert load_prompt("impact_reasoning", "v1").sha256 == V1_FILE_SHA["impact_reasoning"]


def test_freeze_document_records_both_fingerprints_and_runs():
    doc = (REPO_ROOT / "docs" / "METHODOLOGY_FREEZE.md").read_text()
    for needle in (V1_FILE_SHA["impact_reasoning"], V2_FILE_SHA, V1_RUN, V2_RUN, "Outcome: CONFIRMED",
                   "A1 (2026-11-24, §12) made `impact_reasoning/v2`",
                   "FROZEN impact prompt for final evaluation is `impact_reasoning/v3`"):
        assert needle in doc, needle


@pytest.mark.parametrize("run,version,sha", [(V1_RUN, "v1", V1_FILE_SHA["impact_reasoning"]), (V2_RUN, "v2", V2_FILE_SHA)])
def test_recorded_dev_runs_match_the_prompt_files(run, version, sha):
    d = REPO_ROOT / "results" / "change_analysis_dev_openai" / run
    if not d.is_dir():
        pytest.skip("run directory not present in this checkout")
    meta = json.loads((d / "metadata.json").read_text())
    assert meta["prompt"]["version"] == version and meta["prompt"]["sha256"] == sha
    assert meta["dataset"]["split"] == "dev" and meta["model"]["response_models"] == ["gpt-4.1-2025-04-14"]
