"""LLM clients that record token usage, latency, and the model version that actually answered.

- ``AnthropicClient`` calls the Claude Messages API with structured JSON output.
- ``OpenAIClient`` calls the OpenAI Chat Completions API with strict JSON-schema structured output.
- ``FakeClient`` is a deterministic, offline stand-in used by tests and dry runs.
  It never makes a network call and its labels are NOT meaningful results.

API keys are read by the SDKs from the environment (``ANTHROPIC_API_KEY`` / ``OPENAI_API_KEY``, loaded from
``.env`` if present). They are never passed through configs or written to results.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

FALLBACK_BETA = "server-side-fallback-2026-07-01"

# Any of these lets the SDK authenticate (API key, auth token, named profile, workload identity).
_CREDENTIAL_ENV_VARS = (
    "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE",
    "ANTHROPIC_IDENTITY_TOKEN", "ANTHROPIC_IDENTITY_TOKEN_FILE",
)


def has_credentials() -> bool:
    """True if any credential source the SDK resolves is present (env vars or an `ant auth login` profile)."""
    if any(os.environ.get(v) for v in _CREDENTIAL_ENV_VARS):
        return True
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return (config_home / "anthropic").is_dir()


class LLMError(Exception):
    """A single request failed. The runner records it and continues with the next example.

    ``kind`` is one of ``rate_limit``, ``api_error`` or ``connection_error``. It feeds the runner's
    consecutive-error stop (``experiment.max_consecutive_errors``).
    """

    def __init__(self, message: str, kind: str = "api_error"):
        super().__init__(message)
        self.kind = kind


class LLMFatalError(Exception):
    """A failure that would hit every request (auth, bad request, unknown model). The runner aborts."""


@dataclass
class LLMResponse:
    text: str
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    cache_read_input_tokens: int | None
    cache_creation_input_tokens: int | None
    latency_s: float
    stop_reason: str | None
    fallback_used: bool
    request_id: str | None
    # OpenAI reports hidden reasoning tokens separately (they are included in output_tokens and billed as output).
    reasoning_tokens: int | None = None

    def usage_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("text")
        return d


class AnthropicClient:
    provider = "anthropic"

    def __init__(self, model_cfg: dict):
        try:
            import anthropic
        except ImportError:
            raise LLMFatalError(
                "The 'anthropic' package is not installed. Run: pip install -e '.[llm]'"
            ) from None
        self._anthropic = anthropic
        self.cfg = model_cfg
        # The SDK only notices missing credentials on the first request. Check up front so the
        # run fails before creating a results directory, with an actionable message.
        if not has_credentials():
            raise LLMFatalError(
                "No Anthropic credentials found. Copy .env.example to .env and set ANTHROPIC_API_KEY, "
                "or log in with `ant auth login`. Use a provider: fake config to test offline."
            )
        try:
            self._client = anthropic.Anthropic(
                max_retries=model_cfg["max_retries"], timeout=float(model_cfg["timeout_s"])
            )
        except anthropic.AnthropicError as exc:
            raise LLMFatalError(
                f"Could not create the Anthropic client ({exc.__class__.__name__}). "
                "Set ANTHROPIC_API_KEY in .env (see .env.example)."
            ) from None

    def complete(self, system: str, user: str, output_schema: dict) -> LLMResponse:
        a = self._anthropic
        output_config: dict[str, Any] = {"format": {"type": "json_schema", "schema": output_schema}}
        if self.cfg.get("effort"):
            output_config["effort"] = self.cfg["effort"]
        kwargs: dict[str, Any] = {
            "model": self.cfg["name"],
            "max_tokens": self.cfg["max_tokens"],
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": output_config,
        }
        start = time.perf_counter()
        try:
            if self.cfg.get("fallbacks"):
                response = self._client.beta.messages.create(
                    betas=[FALLBACK_BETA], fallbacks=self.cfg["fallbacks"], **kwargs
                )
            else:
                response = self._client.messages.create(**kwargs)
        except (a.AuthenticationError, a.PermissionDeniedError, a.NotFoundError, a.BadRequestError) as exc:
            # Non-retryable, and it would fail the same way for every example.
            raise LLMFatalError(f"{exc.__class__.__name__}: {getattr(exc, 'message', exc)}") from None
        except a.RateLimitError as exc:
            raise LLMError(
                f"RateLimitError after {self.cfg['max_retries']} retries: {exc.message}", kind="rate_limit"
            ) from None
        except a.APIStatusError as exc:
            raise LLMError(f"APIStatusError {exc.status_code}: {exc.message}", kind="api_error") from None
        except a.APIConnectionError as exc:
            raise LLMError(f"{exc.__class__.__name__}: {exc}", kind="connection_error") from None
        latency = time.perf_counter() - start

        usage = response.usage
        iterations = getattr(usage, "iterations", None) or []
        text = next((b.text for b in response.content if getattr(b, "type", None) == "text"), "")
        return LLMResponse(
            text=text,
            model=response.model,
            input_tokens=getattr(usage, "input_tokens", None),
            output_tokens=getattr(usage, "output_tokens", None),
            cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", None),
            cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", None),
            latency_s=latency,
            stop_reason=response.stop_reason,
            fallback_used=any(getattr(e, "type", None) == "fallback_message" for e in iterations),
            request_id=getattr(response, "_request_id", None),
        )


def _fake_instance(schema: dict, digest: bytes, path: str = "$", counter: list | None = None) -> Any:
    """Deterministic schema-conforming value (offline tests only; the content is NOT meaningful)."""
    counter = counter if counter is not None else [0]
    counter[0] += 1
    byte = digest[counter[0] % len(digest)]
    t = schema.get("type")
    if t == "object":
        return {k: _fake_instance(sub, digest, f"{path}.{k}", counter) for k, sub in schema["properties"].items()}
    if t == "array":
        items = schema["items"]
        if items.get("type") == "string" and "enum" in items:
            # Evidence references: prefer specification items, so the fake output passes grounding checks.
            opts = [x for x in items["enum"] if not x.startswith(("change.", "operations."))] or items["enum"]
            return sorted({opts[byte % len(opts)], opts[(byte // 7) % len(opts)]})
        return [_fake_instance(items, digest, f"{path}[0]", counter)]
    if t == "string" and "enum" in schema:
        return schema["enum"][byte % len(schema["enum"])]
    if t == "string":
        return f"Deterministic fake text ({path})."
    if t == "number":
        return round(byte / 255, 3)
    return None


def _make_consistent(payload: dict) -> dict:
    """Impact-reasoner outputs must be internally consistent; the fake makes its likelihoods agree."""
    if "compatibility_assessment" in payload and "failing_behaviors" in payload:
        likelihood = {"BREAKING": "affects_all_clients_using_it", "POTENTIALLY_BREAKING": "depends_on_client_behavior",
                      "NON_BREAKING": "unlikely"}[payload["compatibility_assessment"]]
        for b in payload["failing_behaviors"]:
            b["likelihood"] = likelihood
            if likelihood == "affects_all_clients_using_it":
                b["evidence_basis"] = "direct_specification_evidence"
    return payload


class FakeClient:
    """Deterministic offline client: the output depends only on (seed, prompt text).

    For the original label schema it returns {label, confidence, rationale} exactly as before. For any other schema
    it returns a deterministic schema-conforming instance (used by the change-analysis components).
    """

    provider = "fake"

    def __init__(self, model_cfg: dict, seed: int):
        self.cfg = model_cfg
        self.seed = seed

    def complete(self, system: str, user: str, output_schema: dict) -> LLMResponse:
        start = time.perf_counter()
        digest = hashlib.sha256(f"{self.seed}\n{system}\n{user}".encode()).digest()
        if "label" not in output_schema.get("properties", {}):
            payload = _make_consistent(_fake_instance(output_schema, digest))
            text = json.dumps(payload)
            return LLMResponse(
                text=text, model=f"fake/{self.cfg['name']}", input_tokens=(len(system) + len(user)) // 4,
                output_tokens=len(text) // 4, cache_read_input_tokens=0, cache_creation_input_tokens=0,
                latency_s=time.perf_counter() - start, stop_reason="end_turn", fallback_used=False,
                request_id=None,
            )
        labels = output_schema["properties"]["label"]["enum"]
        payload = {
            "label": labels[digest[0] % len(labels)],
            "confidence": round(digest[1] / 255, 3),
            "rationale": "Deterministic fake response (offline test client).",
        }
        return LLMResponse(
            text=json.dumps(payload),
            model=f"fake/{self.cfg['name']}",
            input_tokens=(len(system) + len(user)) // 4,
            output_tokens=len(payload["rationale"]) // 4 + 8,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
            latency_s=time.perf_counter() - start,
            stop_reason="end_turn",
            fallback_used=False,
            request_id=None,
        )


# Placeholder model names shipped in configs: the user must choose a model explicitly (--set model.name=...).
PLACEHOLDER_MODEL_NAMES = frozenset({"CHOOSE-AN-OPENAI-MODEL"})
OPENAI_SCHEMA_NAME = "api_sentinel_output"


def has_openai_credentials() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY"))


class OpenAIClient:
    """OpenAI Chat Completions with strict structured output (``response_format`` json_schema, ``strict: true``).

    Mapping to the shared LLMResponse:
      text            choices[0].message.content
      stop_reason     "refusal" if message.refusal or finish_reason == content_filter; "max_tokens" if finish_reason
                      == length; otherwise "end_turn" (the predictors treat these exactly like the Anthropic values)
      input_tokens    usage.prompt_tokens;  cache_read_input_tokens: usage.prompt_tokens_details.cached_tokens
      output_tokens   usage.completion_tokens (includes reasoning tokens); reasoning_tokens reported separately
      model           response.model (the snapshot that actually answered); request_id: response._request_id
    model.effort maps to ``reasoning_effort`` (omitted when null: set null for models without reasoning).
    """

    provider = "openai"

    def __init__(self, model_cfg: dict):
        try:
            import openai
        except ImportError:
            raise LLMFatalError("The 'openai' package is not installed. Run: pip install -e '.[openai]'") from None
        self._openai = openai
        self.cfg = model_cfg
        if model_cfg["name"] in PLACEHOLDER_MODEL_NAMES:
            raise LLMFatalError(
                "No OpenAI model selected. Pass one explicitly, e.g. --set model.name=<model-id> (use a dated snapshot "
                "ID for reproducibility)."
            )
        if not has_openai_credentials():
            raise LLMFatalError(
                "No OpenAI credentials found. Copy .env.example to .env and set OPENAI_API_KEY. "
                "Use a provider: fake config to test offline."
            )
        try:
            self._client = openai.OpenAI(max_retries=model_cfg["max_retries"], timeout=float(model_cfg["timeout_s"]))
        except openai.OpenAIError as exc:
            raise LLMFatalError(f"Could not create the OpenAI client ({exc.__class__.__name__}).") from None

    def complete(self, system: str, user: str, output_schema: dict) -> LLMResponse:
        o = self._openai
        kwargs: dict[str, Any] = {
            "model": self.cfg["name"],
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": OPENAI_SCHEMA_NAME, "schema": output_schema, "strict": True}},
            "max_completion_tokens": self.cfg["max_tokens"],
        }
        if self.cfg.get("effort"):
            kwargs["reasoning_effort"] = self.cfg["effort"]
        if self.cfg.get("temperature") is not None:
            kwargs["temperature"] = self.cfg["temperature"]
        start = time.perf_counter()
        try:
            response = self._client.chat.completions.create(**kwargs)
        except o.RateLimitError as exc:
            if getattr(exc, "code", None) == "insufficient_quota":  # billing problem: every request would fail
                raise LLMFatalError(f"RateLimitError insufficient_quota: {exc.message}") from None
            raise LLMError(f"RateLimitError after {self.cfg['max_retries']} retries: {exc.message}",
                           kind="rate_limit") from None
        except o.BadRequestError as exc:
            if getattr(exc, "code", None) == "context_length_exceeded":  # this record only
                raise LLMError(f"BadRequestError context_length_exceeded: {exc.message}", kind="api_error") from None
            raise LLMFatalError(f"BadRequestError: {exc.message}") from None
        except (o.AuthenticationError, o.PermissionDeniedError, o.NotFoundError) as exc:
            raise LLMFatalError(f"{exc.__class__.__name__}: {exc.message}") from None
        except o.APIStatusError as exc:
            raise LLMError(f"APIStatusError {exc.status_code}: {exc.message}", kind="api_error") from None
        except o.APIConnectionError as exc:  # includes APITimeoutError
            raise LLMError(f"{exc.__class__.__name__}: {exc}", kind="connection_error") from None
        latency = time.perf_counter() - start

        choice = response.choices[0] if response.choices else None
        message = getattr(choice, "message", None)
        refusal = getattr(message, "refusal", None)
        finish = getattr(choice, "finish_reason", None)
        if refusal or finish == "content_filter":
            stop = "refusal"
        elif finish == "length":
            stop = "max_tokens"
        else:
            stop = "end_turn"
        usage = getattr(response, "usage", None)
        pdet = getattr(usage, "prompt_tokens_details", None)
        cdet = getattr(usage, "completion_tokens_details", None)
        return LLMResponse(
            text=(getattr(message, "content", None) or ""),
            model=getattr(response, "model", None),
            input_tokens=getattr(usage, "prompt_tokens", None),
            output_tokens=getattr(usage, "completion_tokens", None),
            cache_read_input_tokens=getattr(pdet, "cached_tokens", None),
            cache_creation_input_tokens=None,
            latency_s=latency,
            stop_reason=stop,
            fallback_used=False,
            request_id=getattr(response, "_request_id", None),
            reasoning_tokens=getattr(cdet, "reasoning_tokens", None),
        )


def make_client(model_cfg: dict, seed: int):
    if model_cfg["provider"] == "anthropic":
        return AnthropicClient(model_cfg)
    if model_cfg["provider"] == "openai":
        return OpenAIClient(model_cfg)
    if model_cfg["provider"] == "fake":
        return FakeClient(model_cfg, seed)
    raise LLMFatalError(f"Unknown provider {model_cfg['provider']!r}")
