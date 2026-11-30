"""Similarity retrieval over the memory store.

Score of a remembered change ``m`` for a query change ``q`` (all parts in [0, 1], weighted, then divided by the
total weight so the score is in [0, 1]):

    3.0  same change_type                (1.5 instead when only the family matches, e.g. two constraint changes)
    1.0  same direction (request/response after the shared mapping)
    0.5  same location section           (request body / response / parameters ...)
    0.5  same parameter location         (path / query / header)
    0.25 same HTTP method
    2.0  TF-IDF cosine of the token bags (message, path, field names, before/after values)

Leakage control: ``exclude_pairs`` removes every memory item of the query's own spec pair (the default exclusion
in the agent), and ``exclude_paths`` can additionally remove items on the same operation path (stricter ablation).
A query never retrieves its own change.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Optional

from api_sentinel.schemas import ChangeRecord

from .features import change_features
from .store import MemoryChange, MemoryStore, MemoryTest

WEIGHTS = {"change_type": 3.0, "direction": 1.0, "section": 0.5, "parameter_in": 0.5, "method": 0.25,
           "lexical": 2.0}
TOTAL_WEIGHT = sum(WEIGHTS.values())
EXCLUSIONS = ("pair", "path")


@dataclass(frozen=True)
class Hit:
    item: MemoryChange
    score: float
    parts: dict[str, float]
    tests: list[MemoryTest] = field(default_factory=list)


def _cosine(a: Counter, b: Counter, idf: dict[str, float]) -> float:
    wa = {t: c * idf.get(t, 0.0) for t, c in a.items()}
    wb = {t: c * idf.get(t, 0.0) for t, c in b.items()}
    dot = sum(v * wb.get(t, 0.0) for t, v in wa.items())
    na = math.sqrt(sum(v * v for v in wa.values()))
    nb = math.sqrt(sum(v * v for v in wb.values()))
    return dot / (na * nb) if na and nb else 0.0


def _idf(docs: list[Counter]) -> dict[str, float]:
    n = len(docs)
    df: Counter = Counter()
    for d in docs:
        df.update(d.keys())
    return {t: math.log((1 + n) / (1 + c)) + 1.0 for t, c in df.items()}


def similarity(q: dict, m: dict, idf: dict[str, float]) -> tuple[float, dict[str, float]]:
    """Weighted similarity of two feature dicts (see module docstring). Returns (score, per-part values)."""
    if q["change_type"] == m["change_type"] and q["change_type"] != "other":
        type_part = 1.0  # two unclassified ("other") changes are not evidence of similarity
    elif q["family"] == m["family"] and q["family"] != "other":
        type_part = 0.5
    else:
        type_part = 0.0
    same = lambda key: float(q.get(key) is not None and q.get(key) == m.get(key))  # noqa: E731
    parts = {
        "change_type": type_part,
        "direction": same("direction"),
        "section": same("section"),
        "parameter_in": same("parameter_in"),
        "method": same("method"),
        "lexical": _cosine(Counter(q["tokens"]), Counter(m["tokens"]), idf),
    }
    score = sum(WEIGHTS[k] * v for k, v in parts.items()) / TOTAL_WEIGHT
    return round(score, 4), {k: round(v, 4) for k, v in parts.items()}


class Retriever:
    """Top-k similar remembered changes, optionally only those that have verified tests."""

    def __init__(self, store: MemoryStore, *, k: int = 3, min_score: float = 0.35, exclusion: str = "pair",
                 sources: Optional[Iterable[str]] = None):
        if exclusion not in EXCLUSIONS:
            raise ValueError(f"exclusion must be one of {EXCLUSIONS}")
        if k < 1:
            raise ValueError("k must be >= 1")
        self.store, self.k, self.min_score, self.exclusion = store, k, min_score, exclusion
        self.sources = list(sources) if sources is not None else None

    def retrieve(self, query: ChangeRecord, *, require_tests: bool = True,
                 labeled_only: bool = False) -> list[Hit]:
        q = change_features(query)
        q_path = query.operation.path if query.operation else None
        pool = []
        for item in self.store.changes(self.sources):
            if item.pair_id == query.pair_id or item.change_id == query.change_id:
                continue  # leakage control: never the query's own spec pair
            if self.exclusion == "path" and q_path is not None and item.features.get("path") == q_path:
                continue
            if labeled_only and item.label is None:
                continue
            pool.append(item)
        if not pool:
            return []
        idf = _idf([Counter(i.features["tokens"]) for i in pool] + [Counter(q["tokens"])])
        scored = []
        for item in pool:
            score, parts = similarity(q, item.features, idf)
            if score < self.min_score:
                continue
            tests = self.store.tests_for(item.memory_id) if require_tests else []
            if require_tests and not tests:
                continue
            scored.append(Hit(item=item, score=score, parts=parts, tests=tests))
        # Deterministic order: score, then a stable id.
        scored.sort(key=lambda h: (-h.score, h.item.memory_id))
        # One hit per remembered change_id (the same change can be remembered by several runs).
        out, seen = [], set()
        for h in scored:
            if h.item.change_id in seen:
                continue
            seen.add(h.item.change_id)
            out.append(h)
            if len(out) == self.k:
                break
        return out
