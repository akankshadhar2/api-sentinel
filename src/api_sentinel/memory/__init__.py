"""Workstream 3: retrieval memory of previously reviewed API changes, impact assessments and verified tests.

    MemoryStore(path)                         SQLite store (":memory:" for experiments)
    Retriever(store, k=3).retrieve(change)    top-k similar remembered changes (never the query's own spec pair)
    seed_from_benchmark(store, cases)         reviewed benchmark changes + re-verified reference tests
    seed_from_handoff(store, directory)       Workstream 1 hand-off changes and impact assessments (unlabeled)

See docs/AGENT_MEMORY.md.
"""

from .features import change_features, describe, family, tokenize
from .retrieval import Hit, Retriever, similarity
from .seed import load_handoff, seed_from_benchmark, seed_from_handoff, unlabeled
from .store import CONCLUSIVE, MEMORY_SCHEMA_VERSION, MemoryChange, MemoryStore, MemoryStoreError, MemoryTest

__all__ = [
    "CONCLUSIVE", "MEMORY_SCHEMA_VERSION", "Hit", "MemoryChange", "MemoryStore", "MemoryStoreError", "MemoryTest",
    "Retriever", "change_features", "describe", "family", "load_handoff", "seed_from_benchmark",
    "seed_from_handoff", "similarity", "tokenize", "unlabeled",
]
