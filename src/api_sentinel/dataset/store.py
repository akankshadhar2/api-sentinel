"""Idempotent output writing.

A second run must never silently overwrite or duplicate records:
- new file              -> written ("created")
- same content          -> left untouched ("unchanged"); volatile fields (timestamps, runtimes) are ignored
- different content     -> ConflictError, unless force=True ("replaced")
"""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from .models import VOLATILE_KEYS


class ConflictError(RuntimeError):
    """An existing output differs from what this run would write."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dumps(obj: Any) -> str:
    """Deterministic JSON (sorted keys, 2-space indent, trailing newline)."""
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _strip_volatile(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_volatile(v) for k, v in obj.items() if k not in VOLATILE_KEYS}
    if isinstance(obj, list):
        return [_strip_volatile(v) for v in obj]
    return obj


def write_text(path: Path, text: str, *, force: bool = False, json_semantic: bool = False) -> str:
    """Write text idempotently. With json_semantic, compare parsed JSON/JSONL minus volatile keys."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        old = path.read_text()
        if old == text:
            return "unchanged"
        if json_semantic and _semantic(old) == _semantic(text):
            return "unchanged"  # keep the first run's timestamps/runtimes
        if not force:
            raise ConflictError(f"{path} exists with different content; re-run with --force to replace it")
        path.write_text(text)
        return "replaced"
    path.write_text(text)
    return "created"


def _semantic(text: str) -> Any:
    try:
        return _strip_volatile(json.loads(text))
    except json.JSONDecodeError:
        return [_strip_volatile(json.loads(line)) for line in text.splitlines() if line.strip()]


def write_json(path: Path, obj: Any, *, force: bool = False) -> str:
    return write_text(path, dumps(obj), force=force, json_semantic=True)


def write_jsonl(path: Path, rows: Iterable[Any], *, force: bool = False) -> str:
    text = "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows)
    return write_text(path, text, force=force, json_semantic=True)


def gz(data: bytes) -> bytes:
    """Deterministic gzip (mtime=0, level 9): identical input -> identical bytes."""
    return gzip.compress(data, compresslevel=9, mtime=0)


def read_gz_text(path: Path) -> str:
    return gzip.decompress(path.read_bytes()).decode()


def write_gz_bytes(path: Path, data: bytes, *, force: bool = False) -> str:
    """Store `data` gzip-compressed. Idempotency compares the DECOMPRESSED bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if gzip.decompress(path.read_bytes()) == data:
            return "unchanged"
        if not force:
            raise ConflictError(f"{path} exists with different content; re-run with --force to replace it")
        path.write_bytes(gz(data))
        return "replaced"
    path.write_bytes(gz(data))
    return "created"


def write_jsonl_gz(path: Path, rows: Iterable[Any], *, force: bool = False) -> str:
    text = "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows)
    if path.exists() and not force:
        old = read_gz_text(path)
        if old != text and _semantic(old) != _semantic(text):
            raise ConflictError(f"{path} exists with different content; re-run with --force to replace it")
        if old == text or _semantic(old) == _semantic(text):
            return "unchanged"
    return write_gz_bytes(path, text.encode(), force=True)


def read_jsonl_gz(path: Path) -> list[dict]:
    return [json.loads(line) for line in read_gz_text(path).splitlines() if line.strip()]


def write_bytes(path: Path, data: bytes, *, force: bool = False) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() == data:
            return "unchanged"
        if not force:
            raise ConflictError(f"{path} exists with different bytes; re-run with --force to replace it")
        path.write_bytes(data)
        return "replaced"
    path.write_bytes(data)
    return "created"
