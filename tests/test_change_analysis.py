"""Change analysis: rules, direction, missing evidence, LLM output validation, grounding, impact reasoning,
prompt fingerprints, runner integration (fake provider), unlabeled runs and the gold-split interface.

All unit tests use synthetic records; a few integration tests read the committed dev inputs.
"""

import copy
import csv
import json

import pytest

from api_sentinel.analysis import llm_outputs as lo
from api_sentinel.analysis.evaluation import GoldError, build_gold_splits, cohen_kappa
from api_sentinel.analysis.predictors import LLMCompatibilityClassifier, LLMImpactReasoner
from api_sentinel.analysis.records import FORBIDDEN_LLM_FIELDS, build_record, citable_ids, llm_view, spec_ids
from api_sentinel.analysis.rules import RULES, classify, rules_markdown, ruleset_fingerprint
from api_sentinel.experiments.config import resolve_config
from api_sentinel.experiments.llm import LLMError, LLMResponse
from api_sentinel.experiments.prompts import load_prompt
from api_sentinel.experiments.runner import rescore, run_experiment
from conftest import REPO_ROOT, read_jsonl

QUIET = lambda *_: None  # noqa: E731
DEV = REPO_ROOT / "data" / "analysis" / "pilot_v0.1" / "dev.jsonl"
EVAL = REPO_ROOT / "data" / "analysis" / "pilot_v0.1" / "eval_unlabeled.jsonl"
PROV = {"oasdiff": {"raw_output_file": "raw_findings/p.oasdiff.json.gz"},
        "base": {"ref": "1", "commit_sha": "a" * 40, "source_url": "u1", "analyzed_file": "b.json"},
        "revision": {"ref": "2", "commit_sha": "b" * 40, "source_url": "u2", "analyzed_file": "r.json"}}


# ----------------------------------------------------------------------------- synthetic records

def cand(change_type, direction="response", rule_id="x-rule", **kw):
    c = {"candidate_id": "p#c-000000000001", "pair_id": "p", "api_identity": "api", "vendor": "v",
         "change_type": change_type, "change_type_source": "rule_id_pattern" if change_type else None,
         "direction": direction, "rule_id": rule_id, "oasdiff_severity": "ERR",
         "messages": ["something changed"], "raw_finding_ids": ["p#r0000"],
         "affected_operations": [{"method": "GET", "path": "/x", "operation_id": "getX", "raw_finding_id": "p#r0000"}],
         "evidence": {}}
    c.update(kw)
    return c


def side(status, value=None, required=None, pointer="#/components/schemas/S/properties/p"):
    s = {"status": status, "pointer": pointer if status == "present" else None}
    if value is not None:
        s["value"] = value
    if required is not None:
        s["parent"] = {"pointer": "#/components/schemas/S", "property": "p", "property_required_in_parent": required}
    return s


def resolved(base, rev, diff=None):
    return {"candidate_id": "p#c-000000000001", "representative_raw_finding_id": "p#r0000",
            "base": base, "revision": rev, "difference": diff or {"differences": [{"kind": "changed", "path": "/x"}]},
            "change_visible_at_location": True, "manual_spec_lookup_required": False, "manual_lookup_reasons": []}


def rec(change_type, direction="response", rule_id="x-rule", res="default", **kw):
    if res == "default":
        res = resolved(side("present", {"type": "string"}), side("present", {"type": "string"}))
    return build_record(cand(change_type, direction, rule_id, **kw), PROV, res)


def pred(r):
    return classify(r)["prediction"]


# ----------------------------------------------------------------------------- rules: one test per rule family

@pytest.mark.parametrize("ct,direction,rule_id,expected", [
    ("endpoint_removed", "other", "api-path-removed-without-deprecation", "BREAKING"),
    ("endpoint_added", "other", "endpoint-added", "NON_BREAKING"),
    ("required_parameter_added", "request", "new-required-request-parameter", "BREAKING"),
    ("optional_parameter_added", "request", "new-optional-request-parameter", "NON_BREAKING"),
    ("parameter_became_required", "request", "request-parameter-became-required", "BREAKING"),
    ("parameter_became_optional", "request", "request-parameter-became-optional", "NON_BREAKING"),
    ("parameter_removed", "request", "request-parameter-removed", "POTENTIALLY_BREAKING"),
    ("required_property_added", "request", "new-required-request-property", "BREAKING"),
    ("optional_property_added", "request", "new-optional-request-property", "NON_BREAKING"),
    ("property_removed", "request", "request-property-removed", "POTENTIALLY_BREAKING"),
    ("property_became_required", "request", "request-property-became-required", "BREAKING"),
    ("property_became_optional", "request", "request-property-became-optional", "NON_BREAKING"),
    ("optional_property_added", "response", "response-optional-property-added", "NON_BREAKING"),
    ("required_property_added", "response", "response-required-property-added", "NON_BREAKING"),
    ("property_became_required", "response", "response-property-became-required", "NON_BREAKING"),
    ("property_became_optional", "response", "response-property-became-optional", "POTENTIALLY_BREAKING"),
    ("enum_value_added", "request", "request-property-enum-value-added", "NON_BREAKING"),
    ("enum_value_added", "response", "response-property-enum-value-added", "POTENTIALLY_BREAKING"),
    ("enum_value_removed", "request", "request-property-enum-value-removed", "BREAKING"),
    ("enum_value_removed", "response", "response-property-enum-value-removed", "NON_BREAKING"),
    ("constraint_tightened", "request", "request-property-max-length-decreased", "BREAKING"),
    ("constraint_tightened", "response", "response-property-max-length-decreased", "NON_BREAKING"),
    ("constraint_relaxed", "request", "request-property-max-length-increased", "NON_BREAKING"),
    ("constraint_relaxed", "response", "response-property-max-length-increased", "POTENTIALLY_BREAKING"),
    ("security_scope_added", "other", "api-security-scope-added", "BREAKING"),
    ("security_scope_removed", "other", "api-security-scope-removed", "NON_BREAKING"),
    ("response_status_added", "response", "response-non-success-status-added", "POTENTIALLY_BREAKING"),
    ("response_status_removed", "response", "response-success-status-removed", "BREAKING"),
    ("response_status_removed", "response", "response-non-success-status-removed", "NON_BREAKING"),
    ("media_type_added", "response", "response-media-type-added", "NON_BREAKING"),
    ("media_type_removed", "response", "response-media-type-removed", "BREAKING"),
    (None, "request", "request-optional-property-became-not-read-only", "NON_BREAKING"),
    (None, "response", "response-property-became-nullable", "POTENTIALLY_BREAKING"),
    (None, "request", "request-property-became-enum", "BREAKING"),
    (None, "request", "request-property-became-not-enum", "NON_BREAKING"),
    (None, "request", "request-property-any-of-removed", "BREAKING"),
    (None, "request", "request-property-one-of-added", "NON_BREAKING"),
    (None, "response", "response-property-one-of-added", "POTENTIALLY_BREAKING"),
    (None, "response", "response-property-any-of-removed", "NON_BREAKING"),
    (None, "response", "response-body-all-of-added", "POTENTIALLY_BREAKING"),
    (None, "other", "api-schema-removed", "NON_BREAKING"),
])
def test_rule_predictions(ct, direction, rule_id, expected):
    assert pred(rec(ct, direction, rule_id)) == expected


def test_every_rule_documents_conditions_rationale_evidence_and_limitations():
    ids = [r.id for r in RULES]
    assert len(ids) == len(set(ids))
    for r in RULES:
        assert r.conditions and r.rationale and r.evidence_used and r.limitations
        assert r.prediction in lo.LABELS and r.confidence in lo.CONFIDENCE
    doc = (REPO_ROOT / "docs" / "CHANGE_ANALYSIS_RULES.md").read_text()
    assert doc == rules_markdown(), "regenerate with: python -m api_sentinel.analysis rules-doc --force"
    assert ruleset_fingerprint() in doc


def test_rules_never_read_oasdiff_severity():
    a, b = rec("enum_value_added", "response"), rec("enum_value_added", "response")
    b["tool_severity"] = "INFO"
    a["tool_severity"] = "ERR"
    assert classify(a) == classify(b)


# ----------------------------------------------------------------------------- direction and evidence-dependent rules

def test_same_change_differs_by_direction():
    assert pred(rec("enum_value_added", "request")) == "NON_BREAKING"
    assert pred(rec("enum_value_added", "response")) == "POTENTIALLY_BREAKING"
    assert pred(rec("enum_value_removed", "request")) == "BREAKING"
    assert pred(rec("enum_value_removed", "response")) == "NON_BREAKING"


def test_direction_is_never_inferred():
    r = rec("enum_value_added", "other")
    assert r["direction"] is None and "direction_not_applicable_or_unknown" in r["missing"]
    out = classify(r)
    assert out["prediction"] is None and out["abstain_reason"] == "direction_unknown"


def test_response_property_removal_uses_parent_required_evidence():
    req = resolved(side("present", {"type": "string"}, required=True), side("not_found"))
    opt = resolved(side("present", {"type": "string"}, required=False), side("not_found"))
    unk = resolved(side("present", {"type": "string"}), side("not_found"))
    assert classify(rec("property_removed", res=req))["rule"] == "response.property.removed_required"
    assert pred(rec("property_removed", res=req)) == "BREAKING"
    assert pred(rec("property_removed", res=opt)) == "POTENTIALLY_BREAKING"
    out = classify(rec("property_removed", res=unk))
    assert out["rule"] == "response.property.removed_unknown_requiredness" and out["confidence"] == "low"


def test_type_change_rules_use_type_sets_and_formats():
    s = lambda v: side("present", v)  # noqa: E731
    widened = resolved(s({"type": "string"}), s({"anyOf": [{"type": "string"}, {"type": "object"}]}))
    assert classify(rec("property_type_changed", "request", res=widened))["rule"] == "request.type.widened"
    assert pred(rec("property_type_changed", "response", res=widened)) == "BREAKING"
    fmt = resolved(s({"type": "string"}), s({"type": "string", "format": "uuid"}))
    assert pred(rec("property_type_changed", "request", res=fmt)) == "BREAKING"     # format added to a request
    assert pred(rec("property_type_changed", "response", res=fmt)) == "NON_BREAKING"  # response narrowed
    unknown = resolved(side("not_located"), side("not_located"))
    out = classify(rec("property_type_changed", "request", res=unknown))
    assert out["rule"] == "type.changed_incompatibly"


def test_missing_evidence_is_explicit_and_not_fabricated():
    r = rec("enum_value_added", "response", res=None)
    assert r["evidence"] is None and "resolved_evidence_unavailable" in r["missing"]
    assert spec_ids(r) == [] and citable_ids(r) == ["change.description", "operations.affected"]
    out = classify(r)
    assert out["prediction"] == "POTENTIALLY_BREAKING" and out["evidence_references"] == []
    amb = rec("enum_value_added", "response", res=resolved(
        {"status": "ambiguous", "candidate_pointers": ["#/a", "#/b"]}, {"status": "ambiguous"}, diff=None))
    assert {"base_element_ambiguous", "revision_element_ambiguous"} <= set(amb["missing"])
    item = next(i for i in amb["evidence_items"] if i["id"] == "base.element")
    assert "value" not in item and item["candidate_pointers"] == ["#/a", "#/b"]


def test_unmatched_change_abstains():
    out = classify(rec(None, "response", "some-unknown-rule"))
    assert out["prediction"] is None and out["abstain_reason"] == "no_rule_matched"


def test_raw_finding_references_are_preserved():
    r = rec("endpoint_added", "other")
    assert r["raw_finding_ids"] == ["p#r0000"] and r["representative_raw_finding_id"] == "p#r0000"
    assert r["raw_findings_file"] == "raw_findings/p.oasdiff.json.gz"


# ----------------------------------------------------------------------------- LLM input view

def test_llm_view_withholds_labels_severity_rule_ids_and_annotation_fields():
    r = rec("enum_value_added", "response")
    r.update(gold_label="BREAKING", disposition="labeled", sample_set="representative", design_weight=3.0)
    view = llm_view(r)
    text = json.dumps(view)
    assert not FORBIDDEN_LLM_FIELDS & set(view)
    for needle in ('"gold_label"', '"ERR"', '"x-rule"', '"disposition"', '"design_weight"', '"tool_severity"'):
        assert needle not in text


def test_committed_dev_and_eval_inputs_are_disjoint_and_carry_no_gold():
    dev, ev = read_jsonl(DEV), read_jsonl(EVAL)
    assert len(dev) == 30 and len(ev) == 180
    assert not {r["change_id"] for r in dev} & {r["change_id"] for r in ev}
    assert all("gold_label" not in r for r in dev + ev)
    assert all(r["evidence"] is not None for r in dev), "every dev record has resolved evidence"


# ----------------------------------------------------------------------------- output validation

IDS = ["change.description", "operations.affected", "base.element", "revision.element", "difference"]
SPEC = ["base.element", "revision.element", "difference"]


def good_classifier(**over):
    out = {"prediction": "POTENTIALLY_BREAKING", "rationale": "New response enum value.",
           "evidence_references": ["difference"], "affected_client_behavior": "exhaustive switch on status",
           "potential_failure_mode": "unhandled enum value", "assumptions": ["A4"],
           "uncertainty": "Client enum handling unknown.", "confidence": "high"}
    out.update(over)
    return json.dumps(out)


def test_valid_classifier_output_passes():
    assert lo.validate_classifier(good_classifier(), IDS, SPEC)["prediction"] == "POTENTIALLY_BREAKING"


@pytest.mark.parametrize("text,needle", [
    ("not json", "not valid JSON"),
    (good_classifier(prediction="MAYBE"), "not allowed"),
    (good_classifier(confidence=0.9), "expected string"),
    (json.dumps({"prediction": "BREAKING"}), "missing"),
    (good_classifier(extra="x"), "unexpected key"),
    (good_classifier(rationale="  "), "empty string"),
    (good_classifier(evidence_references=["base.element", "spec.made_up"]), "not allowed"),
    (good_classifier(evidence_references=[]), "cites no evidence"),
    (good_classifier(evidence_references=["change.description"]), "no specification evidence"),
    (good_classifier(evidence_references=["difference", "difference"]), "duplicate"),
])
def test_invalid_classifier_outputs_are_rejected(text, needle):
    with pytest.raises(lo.OutputInvalid) as e:
        lo.validate_classifier(text, IDS, SPEC)
    assert needle in str(e.value)


def test_tool_description_alone_is_enough_only_when_no_spec_evidence_exists():
    text = good_classifier(evidence_references=["change.description"])
    assert lo.validate_classifier(text, ["change.description"], [])


def test_schema_restricts_references_to_supplied_ids():
    s = lo.classifier_schema(IDS)
    assert s["properties"]["evidence_references"]["items"]["enum"] == IDS
    assert s["additionalProperties"] is False and set(s["required"]) == set(s["properties"])


def good_impact(assessment="POTENTIALLY_BREAKING", likelihood="depends_on_client_behavior",
                basis="inferred_client_impact", **over):
    out = {
        "what_changed": {"statement": "Enum value added.", "evidence_references": ["difference"]},
        "affected_clients": [{"client_profile": "closed-enum deserializers", "evidence_basis": "inferred_client_impact"}],
        "failing_behaviors": [{"previously_valid_behavior": "switch over status", "failure_mode": "unknown value",
                               "why": "value not in old enum", "evidence_basis": basis, "likelihood": likelihood,
                               "evidence_references": ["difference"]}],
        "direct_evidence": [{"statement": "revision enum has a new value", "evidence_references": ["difference"]}],
        "inferred_impact": [{"statement": "exhaustive switches fail", "assumptions": ["A4"],
                             "evidence_references": ["difference"]}],
        "assumptions": ["A4"], "missing_context": ["client enum handling"],
        "compatibility_assessment": assessment, "confidence": "medium",
    }
    out.update(over)
    return json.dumps(out)


def test_valid_impact_output_separates_direct_and_inferred():
    out = lo.validate_impact(good_impact(), IDS, SPEC)
    assert out["direct_evidence"] and out["inferred_impact"][0]["assumptions"]


@pytest.mark.parametrize("kwargs,needle", [
    ({"likelihood": "affects_all_clients_using_it", "basis": "direct_specification_evidence"},
     "POTENTIALLY_BREAKING but"),
    ({"assessment": "BREAKING"}, "BREAKING requires"),
    ({"assessment": "NON_BREAKING"}, "NON_BREAKING but"),
    ({"assessment": "BREAKING", "likelihood": "affects_all_clients_using_it"}, "must rest on direct"),
    ({"direct_evidence": []}, "at least one directly evidenced"),
    ({"inferred_impact": [{"statement": "s", "assumptions": [], "evidence_references": []}]}, "state its assumptions"),
    ({"what_changed": {"statement": "s", "evidence_references": ["nope"]}}, "not allowed"),
])
def test_invalid_impact_outputs_are_rejected(kwargs, needle):
    with pytest.raises(lo.OutputInvalid) as e:
        lo.validate_impact(good_impact(**kwargs), IDS, SPEC)
    assert needle in str(e.value)


# ----------------------------------------------------------------------------- predictors with scripted clients

class Scripted:
    def __init__(self, texts):
        self.texts, self.calls = list(texts), []

    def complete(self, system, user, schema):
        self.calls.append((system, user, schema))
        t = self.texts.pop(0)
        if isinstance(t, LLMError):
            raise t
        return LLMResponse(text=t, model="scripted", input_tokens=10, output_tokens=5, cache_read_input_tokens=0,
                           cache_creation_input_tokens=0, latency_s=0.0, stop_reason="end_turn",
                           fallback_used=False, request_id=None)


def llm_cfg(method, template):
    return resolve_config({
        "experiment": {"name": "t", "seed": 1}, "dataset": {"name": "d", "version": "v", "split": "s",
                                                            "labeled": False},
        "method": {"type": method}, "model": {"provider": "fake", "name": "offline", "fallbacks": None},
        "prompt": {"template": template, "version": "v1"}})


def dev_record():
    return read_jsonl(DEV)[2]


def test_classifier_predictor_valid_invalid_and_api_error():
    p = LLMCompatibilityClassifier(llm_cfg("llm_compatibility", "compatibility_classification"), 1)
    r = dev_record()
    ids = citable_ids(r)
    spec = [i for i in ids if i in spec_ids(r)]
    p.client = Scripted([good_classifier(evidence_references=spec[:1]),
                         good_classifier(evidence_references=["made.up"]),
                         LLMError("boom", kind="rate_limit")])
    ok = p.predict(r)
    assert ok["predicted_label"] == "POTENTIALLY_BREAKING" and ok["details"]["evidence_references"] == spec[:1]
    assert len(ok["details"]["rendered_prompt_sha256"]) == 64
    system, user, schema = p.client.calls[0]
    assert schema["properties"]["evidence_references"]["items"]["enum"] == ids
    assert '"tool_severity"' not in user and r["rule_id"] not in user and "gold_label" not in user
    bad = p.predict(r)
    assert bad["predicted_label"] is None and bad["error_kind"] == "invalid_response"
    assert bad["details"]["validation_errors"] and bad["raw_output"]
    err = p.predict(r)
    assert err["predicted_label"] is None and err["error_kind"] == "rate_limit"


def test_impact_predictor_uses_assessment_and_validates_consistency():
    p = LLMImpactReasoner(llm_cfg("llm_impact", "impact_reasoning"), 1)
    r = dev_record()
    sid = spec_ids(r)[0]
    fix = lambda t: t.replace('"difference"', json.dumps(sid))  # noqa: E731
    p.client = Scripted([fix(good_impact()), fix(good_impact(assessment="BREAKING"))])
    ok = p.predict(r)
    assert ok["predicted_label"] == "POTENTIALLY_BREAKING"
    assert ok["details"]["structured_output"]["inferred_impact"]
    bad = p.predict(r)
    assert bad["error_kind"] == "invalid_response" and "BREAKING requires" in bad["error"]


def test_prompt_fingerprints_are_stable_and_change_with_input():
    p = LLMCompatibilityClassifier(llm_cfg("llm_compatibility", "compatibility_classification"), 1)
    a, b = read_jsonl(DEV)[:2]
    s1, u1, *_ = p.render(a)
    s2, u2, *_ = p.render(copy.deepcopy(a))
    assert (s1, u1) == (s2, u2)
    assert p.render(b)[1] != u1
    for tpl in ("compatibility_classification", "impact_reasoning"):
        prompt = load_prompt(tpl, "v1")
        assert len(prompt.sha256) == 64 and "$change_json" in prompt.user and "$evidence_ids" in prompt.user
        for phrase in ("Do not invent", "evidence_references", "Return only the JSON"):
            assert phrase.lower() in prompt.user.lower()


# ----------------------------------------------------------------------------- runner integration (fake provider)

def analysis_cfg(method, template=None, **extra):
    cfg = {"experiment": {"name": f"t-{method}", "seed": 3},
           "dataset": {"name": "real-pilot", "version": "v0.1", "split": "dev", "path": str(DEV), "labeled": False},
           "method": {"type": method}, "output": {"results_dir": "results"}}
    if template:
        cfg["model"] = {"provider": "fake", "name": "offline", "fallbacks": None}
        cfg["prompt"] = {"template": template, "version": "v1"}
    cfg.update(extra)
    return resolve_config(cfg)


@pytest.mark.parametrize("method,template", [
    ("structured_rules", None),
    ("llm_compatibility", "compatibility_classification"),
    ("llm_impact", "impact_reasoning"),
])
def test_runner_executes_each_approach_offline_without_metrics(project, method, template):
    out = run_experiment(analysis_cfg(method, template), project, log=QUIET)
    meta = json.loads((out / "metadata.json").read_text())
    metrics = json.loads((out / "metrics.json").read_text())
    preds = read_jsonl(out / "predictions.jsonl")
    assert meta["status"] == "completed" and len(preds) == 30
    assert metrics["evaluated"] is False and "accuracy" not in metrics and "macro" not in metrics
    assert all(p["gold_label"] is None and p["correct"] is None for p in preds)
    assert all(p["details"] is not None and p["api_identity"] for p in preds)
    assert meta["dataset"]["sha256"] and meta["dataset"]["path"].endswith("dev.jsonl")
    if template:
        assert meta["prompt"]["template"] == template and len(meta["prompt"]["sha256"]) == 64
        assert meta["usage"]["tokens"]["input"] > 0
        assert all(p["predicted_label"] is not None for p in preds), "fake outputs must pass validation"
        assert all(p["details"]["evidence_references"] for p in preds)
    else:
        assert meta["method"]["ruleset_version"] == "rules-v1" and meta["method"]["uses_oasdiff_severity"] is False
    with open(out / "error_analysis.csv") as fh:
        assert list(csv.DictReader(fh)) == []
    assert rescore(out)["match"]


def test_runner_rule_baseline_is_reproducible(project):
    from api_sentinel.experiments.runner import reproduce
    orig = run_experiment(analysis_cfg("structured_rules"), project, log=QUIET)
    _, cmp = reproduce(orig, project, log=QUIET)
    assert cmp["identical"] and cmp["prediction_agreement"] == 1.0


def test_unlabeled_split_refuses_gold_labels(project, tmp_path):
    bad = tmp_path / "bad.jsonl"
    r = read_jsonl(DEV)[0]
    r["gold_label"] = "BREAKING"
    bad.write_text(json.dumps(r) + "\n")
    cfg = analysis_cfg("structured_rules")
    cfg["dataset"]["path"] = str(bad)
    from api_sentinel.experiments.runner import ExperimentError
    with pytest.raises(ExperimentError, match="carries a gold_label"):
        run_experiment(cfg, project, log=QUIET)


def test_invalid_outputs_count_toward_consecutive_error_stop(project, monkeypatch):
    from api_sentinel.experiments import llm
    from api_sentinel.experiments.runner import ExperimentStopped
    monkeypatch.setattr(llm.FakeClient, "complete",
                        lambda self, s, u, schema: Scripted(["{}"]).complete(s, u, schema))
    cfg = analysis_cfg("llm_compatibility", "compatibility_classification")
    cfg["experiment"]["max_consecutive_errors"] = 3
    with pytest.raises(ExperimentStopped) as e:
        run_experiment(cfg, project, log=QUIET)
    assert e.value.termination["consecutive_errors"][0]["error_kind"] == "invalid_response"


# ----------------------------------------------------------------------------- evaluation interface (synthetic annotations)

def write_annotations(tmp, rows_a, rows_b, adjudication):
    (tmp / "assignments").mkdir(parents=True)
    for name, rows in (("annotator_A", rows_a), ("annotator_B", rows_b)):
        (tmp / "assignments" / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    cols = ["candidate_id", "adjudicated_disposition", "adjudicated_label"]
    with open(tmp / "adjudication_template.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in adjudication:
            w.writerow(r)


def ann(cid, disp="labeled", label="BREAKING", status="annotated"):
    return {"candidate_id": cid, "disposition": disp, "gold_label": label, "review_status": status}


def test_gold_split_builder_on_synthetic_annotations(tmp_path):
    ev = [{"change_id": c, "sample_set": s, "design_weight": w} for c, s, w in
          (("c1", "representative", 2.0), ("c2", "representative", 1.0), ("c3", "targeted", None),
           ("c4", "representative", 1.0), ("c5", "representative", 1.0))]
    evf = tmp_path / "eval_unlabeled.jsonl"
    evf.write_text("".join(json.dumps(r) + "\n" for r in ev))
    ann_dir = tmp_path / "ann"
    write_annotations(ann_dir,
                      [ann("c1"), ann("c2", "not_a_change", None), ann("c5", label="NON_BREAKING")],
                      [ann("c1"), ann("c3", label="POTENTIALLY_BREAKING"), ann("c4", status="unreviewed"),
                       ann("c5", label="BREAKING")],
                      [{"candidate_id": "c5", "adjudicated_disposition": "", "adjudicated_label": ""}])
    rep = build_gold_splits(evf, ann_dir, tmp_path / "gold")
    gold = read_jsonl(tmp_path / "gold" / "eval_representative.jsonl")
    assert [(r["change_id"], r["gold_label"], r["gold_source"]) for r in gold] == [("c1", "BREAKING", "double_agreed")]
    assert read_jsonl(tmp_path / "gold" / "eval_targeted.jsonl")[0]["gold_label"] == "POTENTIALLY_BREAKING"
    s = rep["by_sample_set"]["representative"]
    assert s["n_excluded"] == {"not_a_change": 1} and s["n_pending"] == 2  # c4 unreviewed, c5 disagreement
    assert rep["representative_weighted_excluded_share"] == pytest.approx(1 / 5)
    assert rep["agreement"]["n_both_labeled"] == 2 and rep["agreement"]["label_percent_agreement"] == 0.5


def test_gold_builder_rejects_label_on_excluded_disposition(tmp_path):
    evf = tmp_path / "e.jsonl"
    evf.write_text(json.dumps({"change_id": "c1", "sample_set": "representative", "design_weight": 1.0}) + "\n")
    write_annotations(tmp_path / "ann", [ann("c1", "not_a_change", "BREAKING")], [], [])
    with pytest.raises(GoldError, match="must leave gold_label empty"):
        build_gold_splits(evf, tmp_path / "ann", tmp_path / "gold")


def test_cohen_kappa():
    assert cohen_kappa(["a", "b", "a", "b"], ["a", "b", "a", "b"]) == 1.0
    assert cohen_kappa(["a", "a", "b", "b"], ["a", "b", "a", "b"]) == 0.0
    assert cohen_kappa([], []) is None
