"""Run the pinned oasdiff binary and keep its JSON output byte-for-byte."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path


class OasdiffError(RuntimeError):
    pass


@dataclass
class OasdiffResult:
    raw: bytes
    findings: list[dict]
    command: list[str]
    exit_code: int
    runtime_s: float


def check_version(expected: str, binary: str = "oasdiff") -> str:
    if shutil.which(binary) is None:
        raise OasdiffError(f"{binary} not found; install with: HOMEBREW_NO_AUTO_UPDATE=1 brew install oasdiff")
    out = subprocess.run([binary, "--version"], capture_output=True, text=True, check=True).stdout.strip()
    if out != f"oasdiff version {expected}":
        raise OasdiffError(f"expected oasdiff {expected}, found {out!r}")
    return out


METADATA_ONLY_RULES = frozenset({"api-version-changed", "api-tag-added", "api-tag-removed"})


def changelog(base_rel: str, revision_rel: str, cwd: Path, binary: str = "oasdiff",
              extra_args: list[str] | None = None) -> OasdiffResult:
    """`oasdiff changelog BASE REVISION --format json --lang en [extra]`, run from `cwd` with relative paths
    so that `baseSource.file` / `revisionSource.file` contain no machine-specific absolute paths."""
    cmd = [binary, "changelog", base_rel, revision_rel, "--format", "json", "--lang", "en", *(extra_args or [])]
    t0 = time.perf_counter()
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=1800)
    runtime = time.perf_counter() - t0
    if res.returncode != 0:
        raise OasdiffError(f"oasdiff exited {res.returncode}: {res.stderr.decode(errors='replace')[-400:]}")
    try:
        findings = json.loads(res.stdout) if res.stdout.strip() else []
    except json.JSONDecodeError as exc:
        raise OasdiffError(f"oasdiff output is not JSON: {exc}") from None
    if not isinstance(findings, list):
        raise OasdiffError("oasdiff output is not a JSON array")
    return OasdiffResult(raw=res.stdout, findings=findings, command=cmd, exit_code=0, runtime_s=round(runtime, 3))


def checks_catalog(binary: str = "oasdiff") -> bytes:
    return subprocess.run([binary, "checks", "changelog", "--format", "json"], capture_output=True, check=True).stdout
