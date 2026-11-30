"""AnthropicClient wiring, tested against a stubbed SDK (no network, no real key)."""

from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from api_sentinel.experiments.config import MODEL_DEFAULTS
from api_sentinel.experiments.llm import FALLBACK_BETA, AnthropicClient, LLMError, LLMFatalError

SCHEMA = {"type": "object", "properties": {"label": {"type": "string", "enum": ["A", "B"]}}}


def fake_message(**overrides):
    usage = SimpleNamespace(
        input_tokens=120, output_tokens=30, cache_read_input_tokens=0, cache_creation_input_tokens=0,
        iterations=overrides.pop("iterations", None),
    )
    msg = SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text='{"label": "A"}')],
        model="claude-opus-5-5", stop_reason="end_turn", usage=usage, _request_id="req_123",
    )
    for k, v in overrides.items():
        setattr(msg, k, v)
    return msg


class Recorder:
    def __init__(self, result):
        self.result, self.calls = result, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def make_client(monkeypatch, result, **model_overrides):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    client = AnthropicClient({**MODEL_DEFAULTS, **model_overrides})
    plain, beta = Recorder(result), Recorder(result)
    client._client = SimpleNamespace(messages=plain, beta=SimpleNamespace(messages=beta))
    return client, plain, beta


def test_request_uses_fallbacks_effort_and_schema(monkeypatch):
    client, plain, beta = make_client(monkeypatch, fake_message(), effort="low")
    resp = client.complete("sys", "user", SCHEMA)
    assert not plain.calls
    (call,) = beta.calls
    assert call["betas"] == [FALLBACK_BETA] and call["fallbacks"] == "default"
    assert call["model"] == "claude-opus-5-5"
    assert call["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}}
    assert "temperature" not in call
    assert resp.text == '{"label": "A"}'
    assert (resp.input_tokens, resp.output_tokens, resp.model) == (120, 30, "claude-opus-5-5")
    assert resp.request_id == "req_123" and resp.latency_s >= 0 and not resp.fallback_used


def test_no_fallbacks_uses_plain_endpoint(monkeypatch):
    client, plain, beta = make_client(monkeypatch, fake_message(), fallbacks=None)
    client.complete("sys", "user", SCHEMA)
    assert len(plain.calls) == 1 and not beta.calls
    assert "betas" not in plain.calls[0]


def test_fallback_is_detected(monkeypatch):
    msg = fake_message(iterations=[SimpleNamespace(type="message"), SimpleNamespace(type="fallback_message")],
                       model="claude-opus-4-8")
    client, *_ = make_client(monkeypatch, msg)
    resp = client.complete("sys", "user", SCHEMA)
    assert resp.fallback_used and resp.model == "claude-opus-4-8"


def _status_error(cls, status):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx2.Response(status, request=request), body=None)


@pytest.mark.parametrize("exc_cls,status", [
    (anthropic.AuthenticationError, 401), (anthropic.BadRequestError, 400), (anthropic.NotFoundError, 404),
])
def test_config_level_errors_are_fatal(monkeypatch, exc_cls, status):
    client, *_ = make_client(monkeypatch, _status_error(exc_cls, status))
    with pytest.raises(LLMFatalError):
        client.complete("sys", "user", SCHEMA)


@pytest.mark.parametrize("exc_cls,status", [(anthropic.RateLimitError, 429), (anthropic.InternalServerError, 500)])
def test_transient_errors_are_per_example(monkeypatch, exc_cls, status):
    client, *_ = make_client(monkeypatch, _status_error(exc_cls, status))
    with pytest.raises(LLMError):
        client.complete("sys", "user", SCHEMA)


@pytest.mark.parametrize("stop_reason,text,expected_error", [
    ("refusal", "", "refused"),
    ("max_tokens", '{"label": "A"', "truncated"),
    ("end_turn", "not json", "could not parse"),
    ("end_turn", '{"label": "Z", "confidence": 1, "rationale": "r"}', "not in"),
])
def test_classifier_turns_bad_outputs_into_abstentions(stop_reason, text, expected_error):
    from api_sentinel.experiments.config import resolve_config
    from api_sentinel.experiments.llm import LLMResponse
    from api_sentinel.experiments.predictors import LLMClassifier
    from conftest import fake_llm_config

    clf = LLMClassifier(resolve_config(fake_llm_config()), seed=0)
    clf.client = SimpleNamespace(complete=lambda *a: LLMResponse(
        text=text, model="m", input_tokens=1, output_tokens=1, cache_read_input_tokens=0,
        cache_creation_input_tokens=0, latency_s=0.0, stop_reason=stop_reason, fallback_used=False, request_id=None,
    ))
    out = clf.predict({"change_id": "c", "change_type": "endpoint_removed"})
    assert out["predicted_label"] is None
    assert expected_error in out["error"]
    assert out["usage"]["input_tokens"] == 1  # tokens are still counted for failed outputs


def test_missing_credentials_fail_before_any_request(monkeypatch, tmp_path):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE",
                "ANTHROPIC_IDENTITY_TOKEN", "ANTHROPIC_IDENTITY_TOKEN_FILE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))  # no `ant auth login` profile here
    with pytest.raises(LLMFatalError, match=r"\.env\.example"):
        AnthropicClient(dict(MODEL_DEFAULTS))


def test_ant_profile_counts_as_credentials(monkeypatch, tmp_path):
    from api_sentinel.experiments.llm import has_credentials
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE",
                "ANTHROPIC_IDENTITY_TOKEN", "ANTHROPIC_IDENTITY_TOKEN_FILE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert not has_credentials()
    (tmp_path / "anthropic").mkdir()
    assert has_credentials()
