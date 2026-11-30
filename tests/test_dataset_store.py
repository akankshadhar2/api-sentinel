"""Idempotent output writing: repeated runs never silently overwrite or duplicate."""

import gzip
import json

import pytest

from api_sentinel.dataset.store import (
    ConflictError, gz, read_jsonl_gz, write_bytes, write_gz_bytes, write_json, write_jsonl_gz,
)


def test_json_rewrite_identical_is_unchanged(tmp_path):
    p = tmp_path / "m.json"
    assert write_json(p, {"a": 1}) == "created"
    assert write_json(p, {"a": 1}) == "unchanged"


def test_volatile_fields_do_not_cause_rewrites(tmp_path):
    p = tmp_path / "m.json"
    write_json(p, {"a": 1, "retrieved_at": "2026-01-01", "runtime_s": 1.0})
    assert write_json(p, {"a": 1, "retrieved_at": "2026-02-02", "runtime_s": 9.9}) == "unchanged"
    assert json.loads(p.read_text())["retrieved_at"] == "2026-01-01"  # first run's timestamp kept


def test_different_content_requires_force(tmp_path):
    p = tmp_path / "m.json"
    write_json(p, {"a": 1})
    with pytest.raises(ConflictError):
        write_json(p, {"a": 2})
    assert write_json(p, {"a": 2}, force=True) == "replaced"


def test_gzip_is_deterministic_and_lossless(tmp_path):
    data = b'[{"id": "x", "text": "\\u00e9"}]' * 1000
    assert gz(data) == gz(data)
    p = tmp_path / "raw.json.gz"
    assert write_gz_bytes(p, data) == "created"
    assert write_gz_bytes(p, data) == "unchanged"
    assert gzip.decompress(p.read_bytes()) == data
    with pytest.raises(ConflictError):
        write_gz_bytes(p, data + b" ")


def test_jsonl_gz_roundtrip_and_idempotency(tmp_path):
    p = tmp_path / "c.jsonl.gz"
    rows = [{"id": 1}, {"id": 2}]
    assert write_jsonl_gz(p, rows) == "created"
    assert write_jsonl_gz(p, rows) == "unchanged"
    assert read_jsonl_gz(p) == rows
    with pytest.raises(ConflictError):
        write_jsonl_gz(p, rows + [{"id": 3}])


def test_bytes_conflict(tmp_path):
    p = tmp_path / "b.bin"
    write_bytes(p, b"x")
    assert write_bytes(p, b"x") == "unchanged"
    with pytest.raises(ConflictError):
        write_bytes(p, b"y")
