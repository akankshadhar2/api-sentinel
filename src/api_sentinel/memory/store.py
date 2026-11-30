"""SQLite memory of previously reviewed API changes, impact assessments and verified test outcomes.

One row in ``changes`` per remembered change; any number of rows in ``tests`` per change. Every row keeps its
provenance (``source``, ``run_id``, ``label_source``) so that reviewed and machine-produced knowledge are never
confused:

    source            where the knowledge came from
      benchmark-reference   hand-written reference tests of the controlled benchmark (human-written, re-verified)
      agent-run             tests the agent generated and verified by execution in an earlier task
      ws1-handoff           a change and its impact assessment from a Workstream 1 hand-off
    label_source      provenance of ``label``: provisional_gold (benchmark, not reviewed by Workstream 1),
                      human (reviewed), or null (no label: predictions are never stored as labels)

Only **verified** tests (a conclusive outcome from executing them on V1 and V2) are retrieved by default; tests that
failed on V1 are kept (``verified = 0``) for error analysis but never shown to the model as examples.

The store is a plain SQLite file (or ``:memory:``). It has no network access and no dependency beyond the
standard library.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from api_sentinel.schemas import ChangeRecord
from api_sentinel.test_generation.models import TestCase, TestOutcome, TestVerdict

from .features import change_features

MEMORY_SCHEMA_VERSION = "memory-0.1"
CONCLUSIVE = frozenset({TestOutcome.COMPATIBLE.value, TestOutcome.BEHAVIOR_CHANGED.value,
                        TestOutcome.CONFIRMED_REGRESSION.value})
SOURCES = frozenset({"benchmark-reference", "agent-run", "ws1-handoff"})
LABEL_SOURCES = frozenset({"provisional_gold", "human"})

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS changes (
    memory_id     TEXT PRIMARY KEY,
    change_id     TEXT NOT NULL,
    pair_id       TEXT NOT NULL,
    source        TEXT NOT NULL,
    run_id        TEXT,
    change_type   TEXT NOT NULL,
    direction     TEXT,
    method        TEXT,
    path          TEXT,
    change_json   TEXT NOT NULL,
    features_json TEXT NOT NULL,
    label         TEXT,
    label_source  TEXT,
    impact_json   TEXT,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS changes_type ON changes (change_type);
CREATE INDEX IF NOT EXISTS changes_pair ON changes (pair_id);
CREATE TABLE IF NOT EXISTS tests (
    test_key      TEXT PRIMARY KEY,
    memory_id     TEXT NOT NULL REFERENCES changes (memory_id) ON DELETE CASCADE,
    category      TEXT NOT NULL,
    outcome       TEXT NOT NULL,
    verified      INTEGER NOT NULL,
    origin        TEXT NOT NULL,
    test_json     TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tests_memory ON tests (memory_id);
"""


class MemoryStoreError(ValueError):
    """Invalid input to the memory store (unknown source, label without provenance, ...)."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _value(x: Any) -> Any:
    return getattr(x, "value", x)


def test_signature(test: TestCase) -> str:
    """Identity of a test's behavior (request + assertions), independent of ids, titles and rationale."""
    req = test.request.model_dump(mode="json")
    asserts = [a.model_dump(mode="json") for a in test.assertions]
    return hashlib.sha256(json.dumps({"r": req, "a": asserts}, sort_keys=True).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class MemoryChange:
    memory_id: str
    change_id: str
    pair_id: str
    source: str
    run_id: Optional[str]
    change: ChangeRecord
    features: dict[str, Any]
    label: Optional[str]
    label_source: Optional[str]
    impact: Optional[dict]


@dataclass(frozen=True)
class MemoryTest:
    test_key: str
    memory_id: str
    category: str
    outcome: str
    verified: bool
    origin: str
    test: dict[str, Any]
    evidence: list[str]


class MemoryStore:
    """A small SQLite knowledge base. Use ``MemoryStore(":memory:")`` for experiments and tests."""

    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(_SCHEMA)
        found = self.conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if found is None:
            self.conn.execute("INSERT INTO meta VALUES ('schema_version', ?)", (MEMORY_SCHEMA_VERSION,))
            self.conn.commit()
        elif found["value"] != MEMORY_SCHEMA_VERSION:
            raise MemoryStoreError(f"{self.path}: memory schema {found['value']}, expected {MEMORY_SCHEMA_VERSION}")

    # ------------------------------------------------------------------ writing

    def add_change(self, change: ChangeRecord, source: str, *, label: Optional[str] = None,
                   label_source: Optional[str] = None, impact: Optional[dict] = None,
                   run_id: Optional[str] = None) -> str:
        """Remember a change (idempotent per source + run + change id). Returns its ``memory_id``."""
        if source not in SOURCES:
            raise MemoryStoreError(f"unknown memory source {source!r}; expected one of {sorted(SOURCES)}")
        if (label is None) != (label_source is None):
            raise MemoryStoreError("label and label_source must be given together")
        if label_source is not None and label_source not in LABEL_SOURCES:
            raise MemoryStoreError(f"label_source must be one of {sorted(LABEL_SOURCES)} (predictions are not labels)")
        memory_id = f"{source}:{run_id or '-'}:{change.change_id}"
        feats = change_features(change)
        self.conn.execute(
            "INSERT OR REPLACE INTO changes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (memory_id, change.change_id, change.pair_id, source, run_id, feats["change_type"], feats["direction"],
             feats["method"], feats["path"], change.model_dump_json(), json.dumps(feats, sort_keys=True),
             label, label_source, json.dumps(impact, sort_keys=True) if impact is not None else None, _now()))
        self.conn.commit()
        return memory_id

    def add_test(self, memory_id: str, test: TestCase, verdict: TestVerdict, origin: str) -> Optional[str]:
        """Remember one executed test. Duplicate behaviors for the same change are stored once."""
        if verdict.test_id != test.test_id:
            raise MemoryStoreError(f"verdict {verdict.test_id} does not belong to test {test.test_id}")
        outcome = _value(verdict.outcome)
        if outcome == TestOutcome.INVALID_TEST.value:
            return None  # never executed: nothing was learned about the API
        key = f"{memory_id}|{test_signature(test)}"
        self.conn.execute(
            "INSERT OR IGNORE INTO tests VALUES (?,?,?,?,?,?,?,?,?)",
            (key, memory_id, _value(test.category), outcome, int(outcome in CONCLUSIVE), origin,
             test.model_dump_json(), json.dumps(verdict.evidence), _now()))
        self.conn.commit()
        return key

    # ------------------------------------------------------------------ reading

    @staticmethod
    def _change(row: sqlite3.Row) -> MemoryChange:
        return MemoryChange(
            memory_id=row["memory_id"], change_id=row["change_id"], pair_id=row["pair_id"], source=row["source"],
            run_id=row["run_id"], change=ChangeRecord.model_validate_json(row["change_json"]),
            features=json.loads(row["features_json"]), label=row["label"], label_source=row["label_source"],
            impact=json.loads(row["impact_json"]) if row["impact_json"] else None)

    @staticmethod
    def _test(row: sqlite3.Row) -> MemoryTest:
        return MemoryTest(test_key=row["test_key"], memory_id=row["memory_id"], category=row["category"],
                          outcome=row["outcome"], verified=bool(row["verified"]), origin=row["origin"],
                          test=json.loads(row["test_json"]), evidence=json.loads(row["evidence_json"]))

    def changes(self, sources: Optional[Iterable[str]] = None) -> list[MemoryChange]:
        rows = self.conn.execute("SELECT * FROM changes ORDER BY memory_id").fetchall()
        wanted = set(sources) if sources is not None else None
        return [self._change(r) for r in rows if wanted is None or r["source"] in wanted]

    def tests_for(self, memory_id: str, *, verified_only: bool = True) -> list[MemoryTest]:
        sql = "SELECT * FROM tests WHERE memory_id = ?" + (" AND verified = 1" if verified_only else "")
        return [self._test(r) for r in self.conn.execute(sql + " ORDER BY test_key", (memory_id,)).fetchall()]

    def stats(self) -> dict[str, Any]:
        q = lambda sql: self.conn.execute(sql).fetchall()  # noqa: E731
        return {
            "schema_version": MEMORY_SCHEMA_VERSION,
            "changes": {r[0]: r[1] for r in q("SELECT source, COUNT(*) FROM changes GROUP BY source")},
            "tests": {r[0]: r[1] for r in q("SELECT outcome, COUNT(*) FROM tests GROUP BY outcome")},
            "verified_tests": q("SELECT COUNT(*) FROM tests WHERE verified = 1")[0][0],
        }

    def dump(self, path: str | Path) -> Path:
        """Write a copy of this store to a SQLite file (for run directories)."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.unlink()
        target = sqlite3.connect(str(path))
        with target:
            self.conn.backup(target)
        target.close()
        return path

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "MemoryStore":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
