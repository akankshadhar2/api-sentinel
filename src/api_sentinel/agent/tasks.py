"""Build agent tasks from the controlled benchmark or from Workstream 1 hand-offs.

benchmark mode   one task per benchmark change (change records from case.yaml, gold fields kept for evaluation only)
handoff mode     the end-to-end system: Workstream 1's committed hand-off (its own detected ChangeRecords and its
                 impact assessments) -> Workstream 2 test generation -> execution against the benchmark's V1/V2
                 services of the same spec pair. Evaluation is per spec pair (Workstream 1 may split or merge
                 changes differently from the benchmark's hand-written records).
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from api_sentinel.test_generation.benchmark import BenchmarkCase
from api_sentinel.test_generation.spec_context import Spec

from ..memory.seed import load_handoff, unlabeled
from .workflow import Task


def benchmark_tasks(cases: list[BenchmarkCase], impacts: Optional[dict[str, Optional[dict]]] = None) -> list[Task]:
    impacts = impacts or {}
    tasks = []
    for case in cases:
        v1, v2 = case.load_spec("v1"), case.load_spec("v2")
        for bc in case.changes:
            rec = bc.record
            tasks.append(Task(task_id=rec.change_id, change=unlabeled(rec), v1_spec=v1, v2_spec=v2,
                              v1_target=case.app_factory("v1"), v2_target=case.app_factory("v2"),
                              impact=impacts.get(rec.change_id), seeded_regression=bc.seeded_regression,
                              gold_label=getattr(rec.gold_label, "value", rec.gold_label), case_id=case.case_id))
    return tasks


def handoff_tasks(handoff_root: Path, cases: list[BenchmarkCase], *, use_impacts: bool = True
                  ) -> tuple[list[Task], dict[str, bool]]:
    """Tasks from ``<handoff_root>/<pair_id>/handoff.json`` for every benchmark case that has a hand-off.

    Returns (tasks, pair_seeded) where pair_seeded[pair_id] is True when any benchmark change of the pair is a seeded
    regression (the pair-level ground truth). Pairs whose hand-off has no changes still appear in pair_seeded.
    """
    tasks, pair_seeded = [], {}
    for case in cases:
        directory = handoff_root / case.case_id
        if not (directory / "handoff.json").is_file():
            continue
        h = load_handoff(directory)
        if h["pair_id"] != case.case_id:
            raise ValueError(f"{directory}: hand-off pair_id {h['pair_id']!r} != case {case.case_id!r}")
        pair_seeded[case.case_id] = any(bc.seeded_regression for bc in case.changes)
        v1, v2 = Spec.load(h["base_spec"]), Spec.load(h["revision_spec"])
        for change in h["changes"]:
            tasks.append(Task(task_id=change.change_id, change=change, v1_spec=v1, v2_spec=v2,
                              v1_target=case.app_factory("v1"), v2_target=case.app_factory("v2"),
                              impact=h["impacts"].get(change.change_id) if use_impacts else None,
                              seeded_regression=pair_seeded[case.case_id], case_id=case.case_id))
    return tasks, pair_seeded
