"""Predictors evaluated by the runner, selected by ``method.type`` in the config.

To add a method (for example the structured-rules baseline or the impact reasoner):
write a class with ``predict(record) -> dict`` and ``describe() -> dict``, then register
it in ``REGISTRY``. Set ``uses_llm = True`` if it needs ``model`` and ``prompt`` config.

``predict`` returns a dict with at least ``predicted_label`` (None = abstained/failed) and
optionally ``confidence``, ``rationale``, ``raw_output``, ``error``, ``error_kind``, ``usage``.

``error_kind`` classifies a failure. Kinds in ``COUNTED_ERROR_KINDS`` (failing API calls and
unusable model output) count toward ``experiment.max_consecutive_errors``. Other kinds,
such as ``unmapped_input`` (a data problem), are recorded but never stop a run.
"""

from __future__ import annotations

import json
from typing import Any

from .llm import LLMError, make_client
from .prompts import load_prompt

# Failures that suggest something systemic (API down, rate limited, model misbehaving) and so
# count toward the consecutive-error stop.
COUNTED_ERROR_KINDS = frozenset({"api_error", "rate_limit", "connection_error", "refusal", "invalid_response"})


class OasdiffSeverityBaseline:
    """Diff-tool baseline: map oasdiff's own severity level (``tool_severity``) to a label.

    This is the "what does the tool already say" reference point. The structured-rules
    baseline should beat it.
    """

    uses_llm = False
    MAPPING = {"ERR": "BREAKING", "WARN": "POTENTIALLY_BREAKING", "INFO": "NON_BREAKING"}

    def __init__(self, cfg: dict, seed: int):
        self.labels = cfg["method"]["labels"]

    def describe(self) -> dict[str, Any]:
        return {"type": "oasdiff_severity", "mapping": self.MAPPING}

    def predict(self, record: dict[str, Any]) -> dict[str, Any]:
        severity = record.get("tool_severity")
        label = self.MAPPING.get(severity)
        if label is None or label not in self.labels:
            return {
                "predicted_label": None,
                "error": f"no mapping for tool_severity={severity!r}",
                "error_kind": "unmapped_input",
            }
        return {"predicted_label": label, "confidence": 1.0, "rationale": f"oasdiff level {severity}"}


class LLMClassifier:
    """LLM-only baseline: the model labels one change record from its description alone."""

    uses_llm = True

    def __init__(self, cfg: dict, seed: int):
        self.labels = cfg["method"]["labels"]
        self.prompt = load_prompt(cfg["prompt"]["template"], cfg["prompt"]["version"])
        self.client = make_client(cfg["model"], seed)
        self.schema = {
            "type": "object",
            "properties": {
                "label": {"type": "string", "enum": self.labels},
                "confidence": {"type": "number"},
                "rationale": {"type": "string"},
            },
            "required": ["label", "confidence", "rationale"],
            "additionalProperties": False,
        }

    def describe(self) -> dict[str, Any]:
        return {"type": "llm_classifier", "output_schema": self.schema}

    def predict(self, record: dict[str, Any]) -> dict[str, Any]:
        system, user = self.prompt.render(record, self.labels)
        try:
            resp = self.client.complete(system, user, self.schema)
        except LLMError as exc:
            return {"predicted_label": None, "error": str(exc), "error_kind": exc.kind}

        out: dict[str, Any] = {"raw_output": resp.text, "usage": resp.usage_dict()}
        if resp.stop_reason == "refusal":
            return {**out, "predicted_label": None, "error": "model refused (stop_reason=refusal)",
                    "error_kind": "refusal"}
        if resp.stop_reason == "max_tokens":
            return {**out, "predicted_label": None, "error": "truncated (stop_reason=max_tokens); raise model.max_tokens",
                    "error_kind": "invalid_response"}
        try:
            parsed = json.loads(resp.text)
            label = parsed["label"]
        except (json.JSONDecodeError, KeyError, TypeError):
            return {**out, "predicted_label": None, "error": "could not parse model output as JSON",
                    "error_kind": "invalid_response"}
        if label not in self.labels:
            return {**out, "predicted_label": None, "error": f"label {label!r} not in {self.labels}",
                    "error_kind": "invalid_response"}
        return {
            **out,
            "predicted_label": label,
            "confidence": parsed.get("confidence"),
            "rationale": parsed.get("rationale"),
        }


REGISTRY = {
    "oasdiff_severity": OasdiffSeverityBaseline,
    "llm_classifier": LLMClassifier,
}

# Change-analysis workstream (src/api_sentinel/analysis/). Imported lazily: those modules import experiments.llm and
# experiments.prompts, so an eager import here would be circular.
LAZY_REGISTRY = {
    "structured_rules": "api_sentinel.analysis.predictors:StructuredRuleClassifier",
    "llm_compatibility": "api_sentinel.analysis.predictors:LLMCompatibilityClassifier",
    "llm_impact": "api_sentinel.analysis.predictors:LLMImpactReasoner",
    "hybrid_rules_llm": "api_sentinel.analysis.predictors:HybridRulesLLM",
    "oasdiff_severity_semantic": "api_sentinel.analysis.baselines:SemanticSeverityBaseline",
}


def _resolve(method: str):
    if method in REGISTRY:
        return REGISTRY[method]
    if method in LAZY_REGISTRY:
        import importlib
        module, name = LAZY_REGISTRY[method].split(":")
        return getattr(importlib.import_module(module), name)
    return None


def make_predictor(cfg: dict, seed: int):
    method = cfg["method"]["type"]
    cls = _resolve(method)
    if cls is None:
        raise ValueError(f"Unknown method.type {method!r}. Registered: {sorted(REGISTRY) + sorted(LAZY_REGISTRY)}")
    if cls.uses_llm and (cfg.get("model") is None or cfg.get("prompt") is None):
        raise ValueError(f"method.type={method} requires 'model' and 'prompt' sections in the config")
    if cls.uses_llm and not (cfg["prompt"].get("template") and cfg["prompt"].get("version")):
        raise ValueError("prompt.template and prompt.version are required")
    return cls(cfg, seed)
