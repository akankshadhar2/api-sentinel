"""Experiment configuration: loading, defaults, overrides, validation, hashing.

A config is a plain nested dict (loaded from YAML). ``load_config`` returns the
*resolved* config, with every default filled in, and that is exactly what gets written to
``results/<id>/config.yaml``. Re-running that file therefore reproduces the run
even if code defaults change later.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterable

import yaml

DEFAULT_LABELS = ["BREAKING", "POTENTIALLY_BREAKING", "NON_BREAKING"]

DEFAULTS: dict[str, Any] = {
    # max_consecutive_errors: stop the run after this many consecutive API failures or invalid
    # model responses (null disables). The run is then marked "stopped", never "completed".
    # stage: "development" (default) or "final_evaluation". Records marked split_role=eval_heldout can only be run
    # with stage final_evaluation, which in turn requires labeled data and a clean, committed git tree.
    "experiment": {"name": None, "description": "", "seed": 0, "max_consecutive_errors": 5,
                   "stage": "development"},
    # labeled=false: an inference-only split without gold labels (e.g. the change-analysis dev subset). The run
    # records predictions but computes NO accuracy/precision/recall/F1 (metrics.json says "not evaluated").
    "dataset": {"name": None, "version": None, "split": None, "path": None, "limit": None, "labeled": True},
    "method": {"type": None, "labels": DEFAULT_LABELS, "positive_label": "BREAKING"},
    "model": None,
    "prompt": None,
    # weights: null, or {field: design_weight, stratum_field: variance_stratum, population_field: variance_stratum_N,
    # sample_field: variance_stratum_n} for design-weighted metrics (API-balanced representative annotation sample
    # only; see docs/METHODOLOGY_FREEZE.md).
    "evaluation": {"bootstrap_samples": 1000, "confidence": 0.95, "weights": None},
    "output": {"results_dir": "results"},
}

MODEL_DEFAULTS: dict[str, Any] = {
    "provider": "anthropic",
    "name": "claude-opus-5-5",
    "max_tokens": 4096,
    # Thinking depth on current Claude models. Set explicitly: the model default can
    # differ between model versions, which would silently change an experiment.
    "effort": "medium",
    # Current Claude models reject sampling parameters, so this must stay null for
    # provider=anthropic. It is still recorded so the setting is explicit in every run.
    "temperature": None,
    # Server-side refusal fallback. A fallback means another model answered, so each
    # prediction records `fallback_used` and metadata counts them. Set to null to disable.
    "fallbacks": "default",
    "max_retries": 2,
    "timeout_s": 120,
}

PROMPT_DEFAULTS: dict[str, Any] = {"template": None, "version": None}

PROVIDERS = {"anthropic", "openai", "fake"}
# OpenAI `reasoning_effort` values accepted by the installed SDK (openai 3.58); null omits the parameter.
OPENAI_EFFORT_LEVELS = {None, "none", "minimal", "low", "medium", "high", "xhigh", "max"}
STAGES = {"development", "final_evaluation"}
EFFORT_LEVELS = {None, "low", "medium", "high", "xhigh", "max"}

# Key names that look like credentials. Configs are committed, so secrets must come from
# the environment (.env) only.
_SECRET_KEY_RE = re.compile(
    r"(api[_-]?key|secret|password|passwd|auth[_-]?token|access[_-]?token|bearer|credential)",
    re.IGNORECASE,
)


class ConfigError(ValueError):
    """Raised for an invalid or unsafe experiment config."""


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def apply_overrides(cfg: dict, overrides: Iterable[str]) -> dict:
    """Apply ``a.b.c=value`` overrides; values are parsed as YAML (so ``5``, ``null``, ``[a,b]`` work)."""
    cfg = copy.deepcopy(cfg)
    for item in overrides:
        if "=" not in item:
            raise ConfigError(f"Override must look like key.path=value, got {item!r}")
        dotted, raw = item.split("=", 1)
        keys = dotted.strip().split(".")
        node = cfg
        for key in keys[:-1]:
            if node.get(key) is None:
                node[key] = {}
            if not isinstance(node[key], dict):
                raise ConfigError(f"Cannot set {dotted!r}: {key!r} is not a mapping")
            node = node[key]
        node[keys[-1]] = yaml.safe_load(raw)
    return cfg


def find_secret_keys(obj: Any, path: str = "") -> list[str]:
    hits: list[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            here = f"{path}.{key}" if path else str(key)
            if _SECRET_KEY_RE.search(str(key)):
                hits.append(here)
            hits.extend(find_secret_keys(value, here))
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            hits.extend(find_secret_keys(value, f"{path}[{i}]"))
    return hits


def resolve_config(raw: dict) -> dict:
    """Fill defaults and validate. Returns a new dict."""
    if not isinstance(raw, dict):
        raise ConfigError("Config must be a YAML mapping")

    secret_keys = find_secret_keys(raw)
    if secret_keys:
        raise ConfigError(
            "Config contains credential-like keys "
            f"{secret_keys}. Put secrets in .env (see .env.example), never in configs."
        )

    cfg = deep_merge(DEFAULTS, raw)
    if raw.get("model") is not None:
        cfg["model"] = deep_merge(MODEL_DEFAULTS, raw["model"])
    if raw.get("prompt") is not None:
        cfg["prompt"] = deep_merge(PROMPT_DEFAULTS, raw["prompt"])

    _require(cfg, "experiment.name", "dataset.name", "dataset.version", "dataset.split", "method.type")

    seed = cfg["experiment"]["seed"]
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ConfigError(f"experiment.seed must be an integer, got {seed!r}")

    max_errors = cfg["experiment"]["max_consecutive_errors"]
    if max_errors is not None and (not isinstance(max_errors, int) or isinstance(max_errors, bool) or max_errors < 1):
        raise ConfigError(
            f"experiment.max_consecutive_errors must be a positive integer or null, got {max_errors!r}"
        )

    labels = cfg["method"]["labels"]
    if not isinstance(labels, list) or len(labels) < 2 or len(set(labels)) != len(labels):
        raise ConfigError("method.labels must be a list of at least two distinct labels")
    if cfg["method"]["positive_label"] not in labels:
        raise ConfigError("method.positive_label must be one of method.labels")

    if cfg["experiment"]["stage"] not in STAGES:
        raise ConfigError(f"experiment.stage must be one of {sorted(STAGES)}")
    if cfg["experiment"]["stage"] == "final_evaluation" and not cfg["dataset"]["labeled"]:
        raise ConfigError("experiment.stage=final_evaluation requires dataset.labeled=true (human gold labels)")
    w = cfg["evaluation"]["weights"]
    if w is not None:
        if not isinstance(w, dict) or not all(w.get(k) for k in ("field", "stratum_field", "population_field",
                                                                   "sample_field")):
            raise ConfigError("evaluation.weights must be null or a mapping with 'field', 'stratum_field', "
                              "'population_field' and 'sample_field' (see docs/METHODOLOGY_FREEZE.md)")
        if not cfg["dataset"]["labeled"]:
            raise ConfigError("evaluation.weights needs a labeled dataset")

    if not isinstance(cfg["dataset"]["labeled"], bool):
        raise ConfigError("dataset.labeled must be true or false")

    limit = cfg["dataset"]["limit"]
    if limit is not None and (not isinstance(limit, int) or limit < 1):
        raise ConfigError("dataset.limit must be a positive integer or null")

    model = cfg["model"]
    if model is not None:
        if model["provider"] not in PROVIDERS:
            raise ConfigError(f"model.provider must be one of {sorted(PROVIDERS)}")
        levels = OPENAI_EFFORT_LEVELS if model["provider"] == "openai" else EFFORT_LEVELS
        if model["effort"] not in levels:
            raise ConfigError(f"model.effort must be one of {sorted(e for e in levels if e)} or null")
        if model["provider"] == "openai" and model["fallbacks"] is not None:
            raise ConfigError("model.fallbacks must be null for provider=openai (server-side fallbacks are an "
                              "Anthropic feature)")
        if model["provider"] == "anthropic" and model["temperature"] is not None:
            raise ConfigError(
                "model.temperature must be null for provider=anthropic: current Claude models "
                "reject sampling parameters. Control behaviour with model.effort instead."
            )

    ev = cfg["evaluation"]
    if not (0 < ev["confidence"] < 1):
        raise ConfigError("evaluation.confidence must be in (0, 1)")
    if not isinstance(ev["bootstrap_samples"], int) or ev["bootstrap_samples"] < 0:
        raise ConfigError("evaluation.bootstrap_samples must be a non-negative integer")

    return cfg


def _require(cfg: dict, *dotted_keys: str) -> None:
    missing = []
    for dotted in dotted_keys:
        node: Any = cfg
        for key in dotted.split("."):
            node = node.get(key) if isinstance(node, dict) else None
        if node in (None, ""):
            missing.append(dotted)
    if missing:
        raise ConfigError(f"Missing required config field(s): {', '.join(missing)}")


def load_config(path: str | Path, overrides: Iterable[str] = ()) -> dict:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text()) or {}
    except FileNotFoundError:
        raise ConfigError(f"Config file not found: {path}") from None
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from None
    return resolve_config(apply_overrides(raw, overrides))


def config_hash(cfg: dict) -> str:
    """Hash of everything that affects results (``output`` is excluded: where results go doesn't change them)."""
    relevant = {k: v for k, v in cfg.items() if k != "output"}
    canonical = json.dumps(relevant, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def dump_config(cfg: dict, path: Path) -> None:
    header = (
        "# Resolved experiment config (all defaults filled in).\n"
        "# Reproduce with: python -m api_sentinel.experiments reproduce <this results dir>\n"
    )
    from .provenance import redact  # local import: provenance does not depend on config

    path.write_text(redact(header + yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True)))
