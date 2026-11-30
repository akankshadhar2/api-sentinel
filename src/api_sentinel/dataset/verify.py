"""Read-only integrity check of the committed pilot outputs (no network, no spec cache needed).

For every included pair:
- raw oasdiff output: SHA-256 of the gzip bytes == provenance `raw_output_gz_sha256`, and SHA-256 of the
  DECOMPRESSED bytes == provenance `raw_output_sha256` (gzip's own CRC is checked on decompression);
- raw output, index and candidate files decompress and have the row counts recorded in provenance.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path

from .store import sha256_bytes


def verify(root: Path, log=print) -> list[str]:
    problems: list[str] = []
    for p in sorted((root / "provenance").glob("*.json")):
        m = json.loads(p.read_text())
        pid, o, n = m["pair_id"], m["oasdiff"], m["normalization"]
        gz_bytes = (root / o["raw_output_file"]).read_bytes()
        if sha256_bytes(gz_bytes) != o["raw_output_gz_sha256"]:
            problems.append(f"{pid}: raw gzip checksum mismatch")
        raw = gzip.decompress(gz_bytes)
        if sha256_bytes(raw) != o["raw_output_sha256"]:
            problems.append(f"{pid}: raw uncompressed checksum mismatch")
        if len(json.loads(raw)) != o["n_findings"]:
            problems.append(f"{pid}: raw finding count != provenance n_findings")
        idx = gzip.decompress((root / n["raw_index_file"]).read_bytes()).decode().splitlines()
        if len(idx) != o["n_findings"]:
            problems.append(f"{pid}: index rows != n_findings")
        cand = gzip.decompress((root / n["candidate_file"]).read_bytes()).decode().splitlines()
        if len(cand) != n["n_semantic_changes"]:
            problems.append(f"{pid}: candidate rows != n_semantic_changes")
        log(f"{'ok' if not any(x.startswith(pid + ':') for x in problems) else 'FAIL':4s} {pid}")
    return problems
