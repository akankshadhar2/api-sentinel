"""Retrieval quality, measured without any LLM (free and deterministic).

Leave-one-pair-out over the remembered changes: each change is a query, and retrieval may only return changes of
other spec pairs. Relevance is judged at two levels:

    type     the retrieved change has the same change_type      (strict)
    family   same family (endpoint, parameter, property, enum, constraint, response, security)

Metrics per level: precision@k, hit@k (>= 1 relevant in the top k), MRR, and the precision a random retriever would
get from the same candidate pool (the baseline the similarity must beat). Queries whose pool has no relevant item
("unanswerable") are counted separately, because no retriever can hit them.
"""

from __future__ import annotations

from typing import Any, Optional

from .features import family
from .retrieval import Retriever
from .store import MemoryStore


def _mean(xs: list[float]) -> Optional[float]:
    return round(sum(xs) / len(xs), 4) if xs else None


def evaluate_retrieval(store: MemoryStore, *, k: int = 3, exclusion: str = "pair", min_score: float = 0.0,
                       require_tests: bool = False) -> dict[str, Any]:
    items = store.changes()
    retriever = Retriever(store, k=k, min_score=min_score, exclusion=exclusion)
    per_query = []
    levels = {"type": lambda a, b: a == b and a != "other", "family": lambda a, b: family(a) == family(b) != "other"}
    for q in items:
        hits = retriever.retrieve(q.change, require_tests=require_tests)
        pool = [m for m in items if m.pair_id != q.pair_id
                and not (exclusion == "path" and m.features.get("path") == q.features.get("path"))]
        row = {"change_id": q.change_id, "change_type": q.features["change_type"],
               "retrieved": [(h.item.change_id, h.item.features["change_type"], h.score) for h in hits]}
        for level, rel in levels.items():
            relevant = [rel(q.features["change_type"], h.item.features["change_type"]) for h in hits]
            n_rel_pool = sum(rel(q.features["change_type"], m.features["change_type"]) for m in pool)
            first = next((i + 1 for i, r in enumerate(relevant) if r), None)
            row[level] = {
                "answerable": n_rel_pool > 0,
                "precision": sum(relevant) / k,
                "hit": bool(first),
                "rr": 1.0 / first if first else 0.0,
                "random_precision": n_rel_pool / len(pool) if pool else 0.0,
            }
        per_query.append(row)

    summary: dict[str, Any] = {"queries": len(per_query), "k": k, "exclusion": exclusion,
                               "queries_with_results": sum(bool(r["retrieved"]) for r in per_query)}
    for level in levels:
        ans = [r[level] for r in per_query if r[level]["answerable"]]
        summary[level] = {
            "answerable_queries": len(ans),
            "precision_at_k": _mean([x["precision"] for x in ans]),
            "hit_at_k": _mean([float(x["hit"]) for x in ans]),
            "mrr": _mean([x["rr"] for x in ans]),
            "random_precision": _mean([x["random_precision"] for x in ans]),
        }
    return {"summary": summary, "queries": per_query}
