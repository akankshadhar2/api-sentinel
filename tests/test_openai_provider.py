"""OpenAI provider, tested against a mocked `openai.OpenAI` client: no network, no real key, no cost."""

import hashlib
import json
from types import SimpleNamespace

import httpx2
import openai
import pytest

from api_sentinel.experiments.config import ConfigError, resolve_config
from api_sentinel.experiments.llm import (
    OPENAI_SCHEMA_NAME, LLMError, LLMFatalError, OpenAIClient, _fake_instance, _make_consistent, make_client,
)
from api_sentinel.experiments.runner import ExperimentError, ExperimentStopped, run_experiment
from conftest import REPO_ROOT, read_jsonl

QUIET = lambda *_: None  # noqa: E731
DEV = REPO_ROOT / "data" / "analysis" / "pilot_v0.1" / "dev.jsonl"
FAKE_KEY = "sk-proj-THISISAFAKEOPENAIKEYFORTESTS0123456789"
MODEL = "gpt-test-2026-01-01"


def model_cfg(**over):
    cfg = {"provider": "openai", "name": "gpt-test", "max_tokens": 1000, "effort": None, "temperature": None,
           "fallbacks": None, "max_retries": 0, "timeout_s": 5}
    cfg.update(over)
    return cfg


def completion(content, finish="stop", refusal=None, model=MODEL):
    return SimpleNamespace(
        choices=[SimpleNamespace(finish_reason=finish, message=SimpleNamespace(content=content, refusal=refusal))],
        model=model,
        usage=SimpleNamespace(prompt_tokens=120, completion_tokens=40,
                              prompt_tokens_details=SimpleNamespace(cached_tokens=20),
                              completion_tokens_details=SimpleNamespace(reasoning_tokens=8)),
        _request_id="req_test_1",
    )


class FakeCompletions:
    """Records every request. `behaviour(kwargs)` returns a completion object or raises."""

    def __init__(self, behaviour):
        self.behaviour, self.calls = behaviour, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.behaviour(kwargs)


def schema_valid(kwargs):
    """A deterministic, schema-conforming answer built from the request's own JSON schema."""
    schema = kwargs["response_format"]["json_schema"]["schema"]
    digest = hashlib.sha256(json.dumps(kwargs["messages"]).encode()).digest()
    if "label" in schema["properties"]:
        payload = {"label": schema["properties"]["label"]["enum"][0], "confidence": 0.5, "rationale": "r"}
    else:
        payload = _make_consistent(_fake_instance(schema, digest))
    return completion(json.dumps(payload))


@pytest.fixture
def mock_openai(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", FAKE_KEY)
    holder = {}

    def install(behaviour=schema_valid):
        comps = FakeCompletions(behaviour)

        class FakeOpenAI:
            def __init__(self, **kwargs):
                holder["init"] = kwargs
                self.chat = SimpleNamespace(completions=comps)
        monkeypatch.setattr(openai, "OpenAI", FakeOpenAI)
        holder["completions"] = comps
        return comps
    install()
    return install


def status_error(cls, status, code=None, message="boom"):
    req = httpx2.Request("POST", "https://api.openai.com/v1/chat/completions")
    return cls(message, response=httpx2.Response(status, request=req), body={"code": code} if code else None)


# ----------------------------------------------------------------------------- request shape and response mapping

def test_request_uses_strict_json_schema_roles_and_token_limit(mock_openai):
    comps = mock_openai(lambda kw: completion('{"label": "A"}'))
    client = OpenAIClient(model_cfg(effort="low", temperature=0.0))
    schema = {"type": "object", "properties": {"label": {"type": "string", "enum": ["A"]}}, "required": ["label"],
              "additionalProperties": False}
    client.complete("SYS", "USER", schema)
    kw = comps.calls[0]
    assert kw["model"] == "gpt-test"
    assert kw["messages"] == [{"role": "system", "content": "SYS"}, {"role": "user", "content": "USER"}]
    assert kw["response_format"] == {"type": "json_schema",
                                     "json_schema": {"name": OPENAI_SCHEMA_NAME, "schema": schema, "strict": True}}
    assert kw["max_completion_tokens"] == 1000 and kw["reasoning_effort"] == "low" and kw["temperature"] == 0.0


def test_null_effort_and_temperature_are_omitted(mock_openai):
    comps = mock_openai(lambda kw: completion("{}"))
    OpenAIClient(model_cfg()).complete("s", "u", {"type": "object", "properties": {}})
    assert "reasoning_effort" not in comps.calls[0] and "temperature" not in comps.calls[0]


def test_response_mapping_records_model_tokens_latency_request_id(mock_openai):
    mock_openai(lambda kw: completion('{"x": 1}'))
    r = OpenAIClient(model_cfg()).complete("s", "u", {"type": "object", "properties": {}})
    assert r.text == '{"x": 1}' and r.model == MODEL and r.stop_reason == "end_turn"
    assert (r.input_tokens, r.output_tokens, r.cache_read_input_tokens, r.reasoning_tokens) == (120, 40, 20, 8)
    assert r.request_id == "req_test_1" and r.latency_s >= 0 and r.fallback_used is False
    assert r.usage_dict()["reasoning_tokens"] == 8 and "text" not in r.usage_dict()


@pytest.mark.parametrize("finish,refusal,expected", [
    ("length", None, "max_tokens"),
    ("content_filter", None, "refusal"),
    ("stop", "I can't help with that", "refusal"),
])
def test_stop_reason_mapping(mock_openai, finish, refusal, expected):
    mock_openai(lambda kw: completion(None, finish=finish, refusal=refusal))
    r = OpenAIClient(model_cfg()).complete("s", "u", {"type": "object", "properties": {}})
    assert r.stop_reason == expected and r.text == ""


# ----------------------------------------------------------------------------- error mapping

@pytest.mark.parametrize("exc,fatal,kind", [
    (lambda: status_error(openai.AuthenticationError, 401), True, None),
    (lambda: status_error(openai.PermissionDeniedError, 403), True, None),
    (lambda: status_error(openai.NotFoundError, 404, "model_not_found"), True, None),
    (lambda: status_error(openai.BadRequestError, 400, "unsupported_parameter"), True, None),
    (lambda: status_error(openai.RateLimitError, 429, "insufficient_quota"), True, None),
    (lambda: status_error(openai.BadRequestError, 400, "context_length_exceeded"), False, "api_error"),
    (lambda: status_error(openai.RateLimitError, 429, "rate_limit_exceeded"), False, "rate_limit"),
    (lambda: status_error(openai.InternalServerError, 500), False, "api_error"),
    (lambda: openai.APIConnectionError(request=httpx2.Request("POST", "https://x")), False, "connection_error"),
    (lambda: openai.APITimeoutError(request=httpx2.Request("POST", "https://x")), False, "connection_error"),
])
def test_error_mapping(mock_openai, exc, fatal, kind):
    def raise_(kw):
        raise exc()
    mock_openai(raise_)
    client = OpenAIClient(model_cfg())
    if fatal:
        with pytest.raises(LLMFatalError):
            client.complete("s", "u", {})
    else:
        with pytest.raises(LLMError) as e:
            client.complete("s", "u", {})
        assert e.value.kind == kind


def test_missing_key_and_placeholder_model_fail_before_any_request(monkeypatch, mock_openai):
    comps = mock_openai()
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(LLMFatalError, match="OPENAI_API_KEY"):
        OpenAIClient(model_cfg())
    monkeypatch.setenv("OPENAI_API_KEY", FAKE_KEY)
    with pytest.raises(LLMFatalError, match="No OpenAI model selected"):
        OpenAIClient(model_cfg(name="CHOOSE-AN-OPENAI-MODEL"))
    assert comps.calls == []


def test_make_client_dispatches_all_providers(mock_openai):
    assert make_client(model_cfg(), 0).provider == "openai"
    assert make_client({**model_cfg(), "provider": "fake", "name": "offline"}, 0).provider == "fake"


# ----------------------------------------------------------------------------- config validation

BASE = {"experiment": {"name": "x"}, "dataset": {"name": "d", "version": "v", "split": "s"},
        "method": {"type": "llm_compatibility"}, "prompt": {"template": "compatibility_classification", "version": "v1"}}


def test_openai_config_validation():
    ok = resolve_config({**BASE, "model": {"provider": "openai", "name": "m", "fallbacks": None, "effort": "minimal",
                                           "temperature": 0.2}})
    assert ok["model"]["provider"] == "openai"
    with pytest.raises(ConfigError, match="fallbacks must be null"):
        resolve_config({**BASE, "model": {"provider": "openai", "name": "m"}})  # default fallbacks: "default"
    with pytest.raises(ConfigError, match="effort"):
        resolve_config({**BASE, "model": {"provider": "openai", "name": "m", "fallbacks": None, "effort": "extreme"}})
    with pytest.raises(ConfigError, match="temperature"):  # Anthropic rule unchanged
        resolve_config({**BASE, "model": {"provider": "anthropic", "temperature": 0.2}})


# ----------------------------------------------------------------------------- runner integration (all four methods)

def openai_run_cfg(method, template="compatibility_classification", limit=4, **method_extra):
    return resolve_config({
        "experiment": {"name": f"oa-{method}", "seed": 13, "max_consecutive_errors": 3},
        "dataset": {"name": "real-pilot", "version": "v0.1", "split": "dev", "path": str(DEV), "labeled": False,
                    "limit": limit},
        "method": {"type": method, **method_extra},
        "model": {"provider": "openai", "name": "gpt-test", "fallbacks": None, "effort": None, "max_retries": 0},
        "prompt": {"template": template, "version": "v1"},
        "output": {"results_dir": "results"},
    })


@pytest.mark.parametrize("method,template,extra", [
    ("llm_compatibility", "compatibility_classification", {}),
    ("llm_impact", "impact_reasoning", {}),
    ("hybrid_rules_llm", "compatibility_classification", {"hybrid_min_rule_confidence": "high"}),
    ("llm_compatibility", "compatibility_classification", {"evidence_mode": "description_only"}),
])
def test_runner_with_mocked_openai(project, mock_openai, method, template, extra):
    comps = mock_openai()
    out = run_experiment(openai_run_cfg(method, template, **extra), project, log=QUIET)
    meta = json.loads((out / "metadata.json").read_text())
    preds = read_jsonl(out / "predictions.jsonl")
    assert meta["status"] == "completed" and len(preds) == 4
    assert meta["model"]["provider"] == "openai" and meta["model"]["requested_model"] == "gpt-test"
    assert json.loads((out / "metrics.json").read_text())["evaluated"] is False
    llm_rows = [p for p in preds if p["usage"]]
    assert len(llm_rows) == len(comps.calls)
    if method == "hybrid_rules_llm":
        assert all(p["details"]["path"] in ("rules", "llm") for p in preds)
    else:
        assert len(comps.calls) == 4
    if llm_rows:
        assert meta["model"]["response_models"] == [MODEL]
        assert meta["usage"]["tokens"]["input"] == 120 * len(llm_rows)
        assert all(p["usage"]["reasoning_tokens"] == 8 and p["usage"]["request_id"] == "req_test_1" for p in llm_rows)
        assert all(p["predicted_label"] is not None and p["details"]["evidence_references"] for p in llm_rows)
        for kw in comps.calls:
            ids = kw["response_format"]["json_schema"]["schema"]["properties"]
            key = "evidence_references" if "evidence_references" in ids else "what_changed"
            assert key in ids and kw["response_format"]["json_schema"]["strict"] is True
            assert '"tool_severity"' not in kw["messages"][1]["content"]
    if extra.get("evidence_mode") == "description_only":
        assert all('"base.element"' not in kw["messages"][1]["content"] for kw in comps.calls)
    assert FAKE_KEY not in "".join(p.read_text() for p in out.iterdir())


def test_invalid_model_output_is_recorded_and_stops_the_run(project, mock_openai):
    mock_openai(lambda kw: completion('{"prediction": "BREAKING"}'))  # schema-invalid: missing keys
    with pytest.raises(ExperimentStopped) as e:
        run_experiment(openai_run_cfg("llm_compatibility"), project, log=QUIET)
    preds = read_jsonl(e.value.out_dir / "predictions.jsonl")
    assert len(preds) == 3 and all(p["error_kind"] == "invalid_response" for p in preds)
    assert all(p["details"]["validation_errors"] and p["raw_output"] for p in preds)


def test_refusal_is_an_abstention(project, mock_openai):
    mock_openai(lambda kw: completion(None, refusal="no"))
    with pytest.raises(ExperimentStopped):
        run_experiment(openai_run_cfg("llm_impact", "impact_reasoning"), project, log=QUIET)


def test_fatal_error_aborts_before_creating_results(project, mock_openai, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(ExperimentError, match="OPENAI_API_KEY"):
        run_experiment(openai_run_cfg("llm_compatibility"), project, log=QUIET)
    assert not (project / "results").exists()


def test_api_key_is_redacted_from_error_messages(project, mock_openai):
    def leak(kw):
        raise status_error(openai.InternalServerError, 500, message=f"upstream echoed {FAKE_KEY}")
    mock_openai(leak)
    with pytest.raises(ExperimentStopped) as e:
        run_experiment(openai_run_cfg("llm_compatibility"), project, log=QUIET)
    text = "".join(p.read_text() for p in e.value.out_dir.iterdir())
    assert FAKE_KEY not in text and "[REDACTED]" in text


# ----------------------------------------------------------------------------- inspection command

def test_inspect_summarizes_a_mocked_run(project, mock_openai, capsys):
    from api_sentinel.experiments.cli import main
    from api_sentinel.experiments.inspect_run import inspect_run
    out = run_experiment(openai_run_cfg("llm_impact", "impact_reasoning"), project, log=QUIET)
    res = inspect_run(out, {"input": 2.0, "output": 8.0, "cached": 0.5})
    s = res["summary"]
    assert s["n_records"] == 4 and s["n_valid"] == 4 and s["evidence_refs_all_valid"] is True
    assert s["tokens"] == {"input": 480, "cached_input": 80, "output": 160, "reasoning_included_in_output": 32}
    assert s["approx_cost_usd"] == pytest.approx((400 * 2.0 + 80 * 0.5 + 160 * 8.0) / 1e6)
    assert all("impact" in r and r["rule_baseline"] for r in res["records"])
    assert main(["inspect", str(out)]) == 0
    assert "evidence refs all valid: True" in capsys.readouterr().out
