"""Change-analysis predictors, plugged into the existing experiment runner (experiments/predictors.py REGISTRY).

    structured_rules     interpretable rule baseline (analysis/rules.py); no model calls
    llm_compatibility    LLM-only classifier with strict, evidence-grounded JSON output
    llm_impact           LLM impact reasoner (direct evidence vs inferred client impact); its
                         `compatibility_assessment` is the predicted label

All three take analysis records (analysis/records.py). The LLM components receive only `llm_view(record)`
(an allowlist: no gold labels, annotation decisions, oasdiff severity or rule IDs).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ..experiments.llm import LLMError, make_client
from ..experiments.prompts import load_prompt, render_variables
from . import llm_outputs as lo
from .records import citable_ids, llm_view, spec_ids
from .rules import RULES, RULESET_VERSION, classify, ruleset_fingerprint


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class StructuredRuleClassifier:
    uses_llm = False

    def __init__(self, cfg: dict, seed: int):
        self.labels = cfg["method"]["labels"]

    def describe(self) -> dict[str, Any]:
        return {"type": "structured_rules", "ruleset_version": RULESET_VERSION,
                "ruleset_sha256": ruleset_fingerprint(), "n_rules": len(RULES),
                "uses_oasdiff_severity": False,
                "rules_doc": "docs/CHANGE_ANALYSIS_RULES.md"}

    def predict(self, record: dict[str, Any]) -> dict[str, Any]:
        res = classify(record)
        details = {"ruleset_version": RULESET_VERSION, **res}
        if res["prediction"] is None:
            return {"predicted_label": None, "error": f"rule baseline abstained: {res['abstain_reason']}",
                    "error_kind": "rule_abstained", "details": details}
        if res["prediction"] not in self.labels:
            return {"predicted_label": None, "error": f"rule label {res['prediction']!r} not in method.labels",
                    "error_kind": "unmapped_input", "details": details}
        return {"predicted_label": res["prediction"], "confidence": res["confidence"],
                "rationale": f"[{res['rule']}] {res['rationale']}", "details": details}


class _LLMComponent:
    uses_llm = True
    schema_version = ""

    def __init__(self, cfg: dict, seed: int):
        self.labels = cfg["method"]["labels"]
        if self.labels != lo.LABELS:
            raise ValueError(f"{self.__class__.__name__} requires method.labels = {lo.LABELS}")
        self.prompt = load_prompt(cfg["prompt"]["template"], cfg["prompt"]["version"])
        self.client = make_client(cfg["model"], seed)

    # subclasses
    def schema(self, ids: list[str]) -> dict: ...
    def validate(self, text: str, ids: list[str], sids: list[str]) -> dict: ...
    def to_prediction(self, out: dict) -> dict: ...

    def describe(self) -> dict[str, Any]:
        return {"type": self.method_type, "output_schema_version": self.schema_version,
                "output_schema_example": self.schema(["<evidence ids of each record>"]),
                "input_fields": "analysis.records.LLM_INPUT_FIELDS (no gold, dispositions, severity or rule IDs)"}

    def render(self, record: dict) -> tuple[str, str, list[str], list[str]]:
        view = llm_view(record)
        ids, sids = citable_ids(record), spec_ids(record)
        system, user = render_variables(self.prompt, {
            "change_json": json.dumps(view, indent=2, sort_keys=True, ensure_ascii=False),
            "evidence_ids": ", ".join(ids),
            "labels": ", ".join(self.labels),
        })
        return system, user, ids, sids

    def predict(self, record: dict[str, Any]) -> dict[str, Any]:
        system, user, ids, sids = self.render(record)
        details: dict[str, Any] = {
            "prompt_template": f"{self.prompt.name}/{self.prompt.version}", "prompt_sha256": self.prompt.sha256,
            "rendered_prompt_sha256": _sha(system + "\n\x00\n" + user),
            "output_schema_version": self.schema_version, "supplied_evidence_ids": ids,
        }
        try:
            resp = self.client.complete(system, user, self.schema(ids))
        except LLMError as exc:
            return {"predicted_label": None, "error": str(exc), "error_kind": exc.kind, "details": details}
        out: dict[str, Any] = {"raw_output": resp.text, "usage": resp.usage_dict(), "details": details}
        if resp.stop_reason == "refusal":
            return {**out, "predicted_label": None, "error": "model refused (stop_reason=refusal)",
                    "error_kind": "refusal"}
        if resp.stop_reason == "max_tokens":
            return {**out, "predicted_label": None, "error": "truncated (stop_reason=max_tokens)",
                    "error_kind": "invalid_response"}
        try:
            parsed = self.validate(resp.text, ids, sids)
        except lo.OutputInvalid as exc:
            details["validation_errors"] = exc.errors
            return {**out, "predicted_label": None, "error": f"invalid output: {exc}",
                    "error_kind": "invalid_response"}
        details["structured_output"] = parsed
        details["evidence_references"] = lo.all_references(parsed)
        return {**out, **self.to_prediction(parsed)}


class LLMCompatibilityClassifier(_LLMComponent):
    method_type = "llm_compatibility"
    schema_version = lo.CLASSIFIER_SCHEMA_VERSION

    def schema(self, ids):
        return lo.classifier_schema(ids)

    def validate(self, text, ids, sids):
        return lo.validate_classifier(text, ids, sids)

    def to_prediction(self, out):
        return {"predicted_label": out["prediction"], "confidence": out["confidence"],
                "rationale": out["rationale"]}


class LLMImpactReasoner(_LLMComponent):
    method_type = "llm_impact"
    schema_version = lo.IMPACT_SCHEMA_VERSION

    def schema(self, ids):
        return lo.impact_schema(ids)

    def validate(self, text, ids, sids):
        return lo.validate_impact(text, ids, sids)

    def to_prediction(self, out):
        return {"predicted_label": out["compatibility_assessment"], "confidence": out["confidence"],
                "rationale": out["what_changed"]["statement"]}
