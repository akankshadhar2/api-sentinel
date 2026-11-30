"""Initial memory contents ("previously reviewed cases").

``seed_from_benchmark`` stores every benchmark change with its provisional label and the hand-written reference tests
that **re-verify** on the mock services (the reference test is executed now; it is stored only when its actual
outcome equals its expected outcome and is conclusive). Tests written to check the harness itself (expected
INCONCLUSIVE) are not stored. The agent never retrieves a case's own spec pair (``retrieval.Retriever``), so seeding
the whole benchmark is safe for leave-one-pair-out evaluation.

``seed_from_handoff`` stores Workstream 1 hand-off changes and their impact assessments, without labels
(predictions are never stored as labels).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Optional

from api_sentinel.schemas import ChangeRecord
from api_sentinel.test_generation.benchmark import BenchmarkCase
from api_sentinel.test_generation.pipeline import verify_on_case

from .store import CONCLUSIVE, MemoryStore


def unlabeled(record) -> ChangeRecord:
    """A LabeledChangeRecord without its gold label (labels live in the memory's label column)."""
    return ChangeRecord.model_validate(record.model_dump(mode="json", exclude={"gold_label"}))


def seed_from_benchmark(store: MemoryStore, cases: list[BenchmarkCase], *, with_tests: bool = True,
                        log: Callable[[str], None] = lambda _m: None) -> dict[str, int]:
    counts = {"changes": 0, "tests_stored": 0, "tests_skipped": 0}
    for case in cases:
        for bc in case.changes:
            record = bc.record
            label = getattr(record.gold_label, "value", record.gold_label)
            mid = store.add_change(unlabeled(record), "benchmark-reference", label=label,
                                   label_source="provisional_gold")
            counts["changes"] += 1
            if not with_tests:
                continue
            for ref in case.reference_tests():
                if ref.test.change_id != record.change_id:
                    continue
                expected = getattr(ref.expected_outcome, "value", ref.expected_outcome)
                if expected not in CONCLUSIVE:
                    counts["tests_skipped"] += 1
                    continue
                verdict = verify_on_case(ref.test, case)
                actual = getattr(verdict.outcome, "value", verdict.outcome)
                if actual != expected:
                    log(f"reference test {ref.test.test_id}: expected {expected}, got {actual}; not stored")
                    counts["tests_skipped"] += 1
                    continue
                store.add_test(mid, ref.test, verdict, origin="reference")
                counts["tests_stored"] += 1
    return counts


def load_handoff(directory: str | Path) -> dict:
    """Read a Workstream 1 hand-off directory (handoff.json manifest) into plain objects."""
    directory = Path(directory)
    manifest = json.loads((directory / "handoff.json").read_text(encoding="utf-8"))
    changes = [ChangeRecord.model_validate_json(line)
               for line in (directory / manifest["changes"]).read_text(encoding="utf-8").splitlines() if line.strip()]
    impacts: dict[str, Optional[dict]] = {}
    impacts_file = directory / manifest["impacts"] if manifest.get("impacts") else None
    if impacts_file and impacts_file.is_file():
        for line in impacts_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                impacts[row["change_id"]] = row.get("impact")
    return {"manifest": manifest, "pair_id": manifest["pair_id"], "changes": changes, "impacts": impacts,
            "base_spec": directory / manifest["base_spec"], "revision_spec": directory / manifest["revision_spec"]}


def seed_from_handoff(store: MemoryStore, directory: str | Path) -> int:
    h = load_handoff(directory)
    for change in h["changes"]:
        store.add_change(change, "ws1-handoff", impact=h["impacts"].get(change.change_id))
    return len(h["changes"])
