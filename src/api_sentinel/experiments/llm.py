"""LLM clients that record token usage, latency, and the model version that actually answered.

- ``AnthropicClient`` calls the Claude Messages API with structured JSON output.
- ``FakeClient`` is a deterministic, offline stand-in used by tests and dry runs.
  It never makes a network call and its labels are NOT meaningful results.

The API key is read by the SDK from the environment (``ANTHROPIC_API_KEY``, loaded from
``.env`` if present). It is never passed through configs or written to results.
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


class FakeClient:
    """Deterministic offline client: the label depends only on (seed, prompt text)."""

    provider = "fake"

    def __init__(self, model_cfg: dict, seed: int):
        self.cfg = model_cfg
        self.seed = seed

    def complete(self, system: str, user: str, output_schema: dict) -> LLMResponse:
        start = time.perf_counter()
        labels = output_schema["properties"]["label"]["enum"]
        digest = hashlib.sha256(f"{self.seed}\n{system}\n{user}".encode()).digest()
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


def make_client(model_cfg: dict, seed: int):
    if model_cfg["provider"] == "anthropic":
        return AnthropicClient(model_cfg)
    if model_cfg["provider"] == "fake":
        return FakeClient(model_cfg, seed)
    raise LLMFatalError(f"Unknown provider {model_cfg['provider']!r}")
