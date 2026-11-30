"""Version-pinned, documented preprocessing: bundling multi-file specs and Swagger 2.0 -> OpenAPI 3 conversion.

Both tools run through `npx` at an exact version. Originals are always preserved next to the output.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

from .store import sha256_file


class PreprocessError(RuntimeError):
    pass


def _run(cmd: list[str], cwd: Path) -> float:
    if shutil.which(cmd[0]) is None:
        raise PreprocessError(f"{cmd[0]} not found (Node.js/npm required for preprocessing)")
    t0 = time.perf_counter()
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=900)
    if res.returncode != 0:
        raise PreprocessError(f"{' '.join(cmd)} failed: {(res.stderr or res.stdout)[-500:]}")
    return time.perf_counter() - t0


def bundle_redocly(source_dir: Path, entry: str, output: Path, version: str) -> dict:
    """Bundle a multi-file spec into one JSON file with @redocly/cli (the vendor's own bundler)."""
    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["npx", "-y", f"@redocly/cli@{version}", "bundle", entry, "-o", str(output.resolve())]
    runtime = _run(cmd, cwd=source_dir)
    if not output.exists():
        raise PreprocessError(f"bundler produced no output at {output}")
    return {
        "kind": "bundle_redocly", "tool": "@redocly/cli", "tool_version": version,
        "command": ["npx", "-y", f"@redocly/cli@{version}", "bundle", entry, "-o", output.name],
        "input_sha256": sha256_file(source_dir / entry), "output_sha256": sha256_file(output),
        "runtime_s": round(runtime, 3),
    }


def convert_swagger2openapi(source: Path, output: Path, version: str) -> dict:
    """Convert Swagger 2.0 -> OpenAPI 3.0 with swagger2openapi (deterministic for identical input)."""
    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["npx", "-y", f"swagger2openapi@{version}", source.name, "-o", str(output.resolve())]
    runtime = _run(cmd, cwd=source.parent)
    if not output.exists():
        raise PreprocessError(f"converter produced no output at {output}")
    return {
        "kind": "convert_swagger2openapi", "tool": "swagger2openapi", "tool_version": version,
        "command": cmd[:-1] + [output.name],  # recorded without machine-specific absolute paths
        "input_sha256": sha256_file(source), "output_sha256": sha256_file(output),
        "runtime_s": round(runtime, 3),
    }
