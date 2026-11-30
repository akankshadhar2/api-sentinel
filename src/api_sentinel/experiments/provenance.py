"""Provenance helpers: project root, git state, environment, timestamps, secret redaction."""

from __future__ import annotations

import hashlib
import os
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any

# Environment variables whose values must never appear in a results file.
SECRET_ENV_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY")
# Token shapes worth redacting even if they did not come from our env.
_SECRET_PATTERNS = [re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
                    re.compile(r"sk-(?:proj|svcacct|admin)-[A-Za-z0-9_\-]{8,}"),   # OpenAI project/service keys
                    re.compile(r"\bsk-[A-Za-z0-9]{32,}")]                           # OpenAI legacy keys
REDACTED = "[REDACTED]"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(ts: datetime) -> str:
    return ts.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def project_root(start: Path | None = None) -> Path:
    """Nearest ancestor containing pyproject.toml, else the start directory."""
    start = (start or Path.cwd()).resolve()
    for candidate in (start, *start.parents):
        if (candidate / "pyproject.toml").is_file():
            return candidate
    return start


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _git(root: Path, *args: str, strip: bool = True) -> str | None:
    try:
        out = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, timeout=10, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return None
    # Porcelain status lines start with a status column that may be a space (" M file"); stripping the whole output
    # would eat it and corrupt the first file name, so callers parsing columns pass strip=False.
    return out.stdout.strip() if strip else out.stdout


def git_info(root: Path, results_dir: str = "results") -> dict[str, Any]:
    """Commit, branch and dirty state. Files under the results dir don't count as dirty."""
    commit = _git(root, "rev-parse", "HEAD")
    if commit is None:
        return {"commit": None, "branch": None, "dirty": None, "dirty_files": [], "available": False}
    excludes = {f":(exclude){d}" for d in ("results", results_dir)}
    status = _git(root, "status", "--porcelain", "--", ".", *sorted(excludes), strip=False) or ""
    dirty_files = [line[3:] for line in status.splitlines() if line.strip()]
    return {
        "commit": commit,
        "branch": _git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "dirty": bool(dirty_files),
        "dirty_files": dirty_files,
        "available": True,
    }


def _pkg_version(name: str) -> str | None:
    try:
        return importlib_metadata.version(name)
    except importlib_metadata.PackageNotFoundError:
        return None


def environment_info() -> dict[str, Any]:
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "packages": {name: _pkg_version(name) for name in ("api-sentinel", "anthropic", "openai", "pyyaml")},
    }


def load_dotenv(root: Path) -> list[str]:
    """Minimal .env loader (KEY=VALUE lines). Never overrides existing env vars.

    Returns the names of variables it set (never their values).
    """
    env_file = root / ".env"
    loaded: list[str] = []
    if not env_file.is_file():
        return loaded
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip().removeprefix("export ").strip(), value.strip().strip("'\"")
        if key and value and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def redact(text: str) -> str:
    """Remove secret values from text that is about to be written to disk."""
    for var in SECRET_ENV_VARS:
        value = os.environ.get(var)
        if value and len(value) >= 8:
            text = text.replace(value, REDACTED)
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(REDACTED, text)
    return text
