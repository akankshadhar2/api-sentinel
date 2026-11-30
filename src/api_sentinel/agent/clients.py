"""LLM client wrappers used by the agent. They never change another workstream's code or prompt files.

``ContextClient``  appends the agent's context (retrieved memory, execution feedback) to the user message of the
                   prompt that Workstream 1 / Workstream 2 rendered, and records what was added.
``RecordingClient`` saves every request/response pair to a JSONL "cassette".
``ReplayClient``    answers from a cassette (exact prompt match), so a paid run can be reproduced offline and the
                   demo can run without an API key. A prompt that is not in the cassette is an error, never a guess.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any, Optional

from api_sentinel.experiments.llm import LLMError, LLMFatalError, LLMResponse

CLOSING = "Return only the JSON object required by the output schema."


def load_cassette(path: Path) -> tuple[dict[str, dict], int]:
    """{request key: response} from a cassette, and the number of unreadable lines skipped.

    An interrupted run can leave a half-written line; it is skipped (that one call is simply made again)."""
    responses, skipped = {}, 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            responses[row["key"]] = row["response"]
        except (json.JSONDecodeError, KeyError, TypeError):
            skipped += 1
    return responses, skipped


def request_key(system: str, user: str, output_schema: dict) -> str:
    blob = json.dumps({"system": system, "user": user, "schema": output_schema}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


class ContextClient:
    """Wraps any client with ``complete(system, user, output_schema)``. Set ``extra`` before each task."""

    def __init__(self, inner: Any):
        self.inner = inner
        self.extra: str = ""
        self.calls: list[dict[str, Any]] = []

    @property
    def provider(self) -> str:
        return getattr(self.inner, "provider", "unknown")

    def complete(self, system: str, user: str, output_schema: dict) -> LLMResponse:
        if self.extra.strip():
            user = f"{user}\n\n{self.extra.strip()}\n\n{CLOSING}"
        resp = self.inner.complete(system, user, output_schema)
        self.calls.append({"extra_sha256": hashlib.sha256(self.extra.encode()).hexdigest()[:16] if self.extra else None,
                           "extra_chars": len(self.extra), "input_tokens": resp.input_tokens,
                           "output_tokens": resp.output_tokens, "latency_s": resp.latency_s,
                           "model": resp.model, "stop_reason": resp.stop_reason})
        return resp


class RecordingClient:
    """Records every response. A prompt already in the cassette is answered from it (resume after interruption:
    a re-run of the same config only pays for the calls that are missing)."""

    def __init__(self, inner: Any, cassette: str | Path):
        self.inner = inner
        self.path = Path(cassette)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.cached, self.skipped_lines = load_cassette(self.path) if self.path.is_file() else ({}, 0)
        self.reused = 0

    @property
    def provider(self) -> str:
        return getattr(self.inner, "provider", "unknown")

    def complete(self, system: str, user: str, output_schema: dict) -> LLMResponse:
        key = request_key(system, user, output_schema)
        if key in self.cached:
            self.reused += 1
            return LLMResponse(**self.cached[key])
        resp = self.inner.complete(system, user, output_schema)
        self.cached[key] = asdict(resp)
        row = {"key": key, "response": asdict(resp)}
        # A kill during a previous write can leave a partial last line: start a fresh line so this row stays intact.
        broken_tail = self.path.is_file() and self.path.stat().st_size > 0 and not self.path.read_bytes().endswith(b"\n")
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(("\n" if broken_tail else "") + json.dumps(row, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())   # on disk before the run moves on, so a crash loses at most the call in flight
        return resp


class ReplayClient:
    provider = "replay"

    def __init__(self, cassette: str | Path, misses: str = "fatal"):
        # misses="fatal": a prompt absent from the cassette aborts the run (the default; replay must be exact).
        # misses="error": it fails like a dropped connection (LLMError), which is what the live run saw for a
        # request that timed out: failed calls are never written to the cassette, so they replay as failures.
        if misses not in ("fatal", "error"):
            raise LLMFatalError(f"replay misses must be 'fatal' or 'error', not {misses!r}")
        self.miss_mode = misses
        self.path = Path(cassette)
        if not self.path.is_file():
            raise LLMFatalError(f"Cassette {self.path} not found. Record one with a live run (record_cassette).")
        self.responses, self.skipped_lines = load_cassette(self.path)
        self.misses = 0

    def complete(self, system: str, user: str, output_schema: dict) -> LLMResponse:
        key = request_key(system, user, output_schema)
        found: Optional[dict] = self.responses.get(key)
        if found is None:
            self.misses += 1
            if self.miss_mode == "error":
                raise LLMError(f"replay: prompt {key[:12]} has no recorded answer (the live call failed)",
                               kind="connection_error")
            raise LLMFatalError(
                f"Prompt {key[:12]} is not in cassette {self.path}. Replay reproduces a recorded run exactly; "
                "change nothing in its config, or re-record with a live model.")
        return LLMResponse(**found)
