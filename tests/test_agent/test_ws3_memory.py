"""Memory store, retrieval and seeding (Workstream 3)."""

import sqlite3

import pytest
from ws3_helpers import BENCHMARK, HANDOFF_ROOT

from api_sentinel.memory import MemoryStore, MemoryStoreError, Retriever, change_features, tokenize
from api_sentinel.memory.evaluation import evaluate_retrieval
from api_sentinel.memory.retrieval import similarity
from api_sentinel.memory.seed import load_handoff, seed_from_benchmark, seed_from_handoff, unlabeled
from api_sentinel.memory.store import MEMORY_SCHEMA_VERSION
from api_sentinel.schemas import ChangeRecord
from api_sentinel.test_generation.benchmark import load_benchmark
from api_sentinel.test_generation.models import TestCase, TestVerdict


@pytest.fixture(scope="module")
def cases():
    return load_benchmark(BENCHMARK)


@pytest.fixture(scope="module")
def seeded(cases):
    store = MemoryStore(":memory:")
    counts = seed_from_benchmark(store, cases)
    yield store, counts
    store.close()


def change(pair="api-a", suffix="c1", **kw) -> ChangeRecord:
    data = {"change_id": f"{pair}#{suffix}", "pair_id": pair, "source": "oasdiff",
            "rule_id": "response-required-property-removed", "change_type": "property_removed",
            "direction": "response", "operation": {"method": "GET", "path": "/users/{id}"},
            "location": {"section": "response", "status": "200"}, "message": "removed the property `email`"}
    data.update(kw)
    return ChangeRecord.model_validate(data)


def test_tokenize_splits_camel_and_snake_case_and_drops_stop_words():
    assert tokenize("removed the userEmail from user_profile") == ["removed", "user", "email", "user", "profile"]


def test_direction_uses_the_agreed_mapping():
    assert change_features(change(direction="parameter"))["direction"] == "request"
    assert change_features(change(direction="security"))["direction"] is None


def test_seed_stores_only_reverified_conclusive_reference_tests(seeded, cases):
    store, counts = seeded
    assert counts["changes"] == sum(len(c.changes) for c in cases)
    # harness-check tests (expected INCONCLUSIVE) are never stored as examples
    assert counts["tests_skipped"] >= 1
    stats = store.stats()
    assert stats["verified_tests"] == counts["tests_stored"] > 0
    assert "INCONCLUSIVE" not in stats["tests"]
    for item in store.changes():
        assert item.label_source == "provisional_gold"
        assert "gold_label" not in item.change.model_dump()


def test_retrieval_never_returns_the_query_pair(seeded, cases):
    store, _ = seeded
    r = Retriever(store, k=5, min_score=0.0)
    for case in cases:
        for bc in case.changes:
            hits = r.retrieve(unlabeled(bc.record), require_tests=False)
            assert hits, bc.record.change_id
            assert all(h.item.pair_id != case.case_id for h in hits)


def test_path_exclusion_also_removes_the_same_operation(seeded, cases):
    store, _ = seeded
    q = unlabeled(next(c for c in cases if c.case_id == "users-email-removed").changes[0].record)
    hits = Retriever(store, k=10, min_score=0.0, exclusion="path").retrieve(q, require_tests=False)
    assert hits and all(h.item.features["path"] != "/users/{user_id}" for h in hits)


def test_retrieval_is_deterministic_and_scored_in_order(seeded, cases):
    store, _ = seeded
    q = unlabeled(cases[0].changes[0].record)
    a = Retriever(store, k=3, min_score=0.0).retrieve(q, require_tests=False)
    b = Retriever(store, k=3, min_score=0.0).retrieve(q, require_tests=False)
    assert [(h.item.memory_id, h.score) for h in a] == [(h.item.memory_id, h.score) for h in b]
    assert [h.score for h in a] == sorted((h.score for h in a), reverse=True)


def test_same_type_scores_higher_and_other_is_not_a_type_match():
    idf = {}
    q = change_features(change())
    same = change_features(change("api-b"))
    other_type = change_features(change("api-c", change_type="enum_value_added"))
    assert similarity(q, same, idf)[0] > similarity(q, other_type, idf)[0]
    o1 = change_features(change("api-d", change_type="other"))
    o2 = change_features(change("api-e", change_type="other"))
    assert similarity(o1, o2, idf)[1]["change_type"] == 0.0


def test_labels_need_provenance_and_predictions_are_not_labels():
    with MemoryStore() as store:
        with pytest.raises(MemoryStoreError):
            store.add_change(change(), "benchmark-reference", label="BREAKING")
        with pytest.raises(MemoryStoreError):
            store.add_change(change(), "benchmark-reference", label="BREAKING", label_source="llm")
        with pytest.raises(MemoryStoreError):
            store.add_change(change(), "somewhere")


def _test_case(test_id="t1") -> TestCase:
    return TestCase.model_validate({
        "test_id": test_id, "change_id": "api-a#c1", "category": "compatibility", "title": "t", "rationale": "r",
        "request": {"method": "GET", "path": "/users/{id}", "path_params": {"id": 1}},
        "assertions": [{"kind": "status_equals", "value": 200}],
        "predicted_v2": {"outcome": "pass", "explanation": "x"}})


def test_invalid_tests_are_not_stored_and_duplicates_are_stored_once():
    with MemoryStore() as store:
        mid = store.add_change(change(), "agent-run", run_id="r1")
        invalid = TestVerdict(test_id="t1", change_id="api-a#c1", outcome="INVALID_TEST")
        assert store.add_test(mid, _test_case(), invalid, "agent") is None
        ok = TestVerdict(test_id="t1", change_id="api-a#c1", outcome="COMPATIBLE")
        store.add_test(mid, _test_case(), ok, "agent")
        ok2 = TestVerdict(test_id="t2", change_id="api-a#c1", outcome="COMPATIBLE")
        store.add_test(mid, _test_case("t2"), ok2, "agent")  # same request + assertions
        assert len(store.tests_for(mid)) == 1
        wrong = TestVerdict(test_id="t1", change_id="api-a#c1", outcome="INCONCLUSIVE")
        other = _test_case()
        other = other.model_copy(update={"assertions": [*other.assertions, *other.assertions]})
        store.add_test(mid, other, wrong, "agent")
        assert len(store.tests_for(mid)) == 1 and len(store.tests_for(mid, verified_only=False)) == 2


def test_store_persists_to_sqlite_and_checks_its_schema_version(tmp_path, seeded):
    store, _ = seeded
    path = store.dump(tmp_path / "m.sqlite")
    with MemoryStore(path) as again:
        assert again.stats() == store.stats()
    con = sqlite3.connect(path)
    con.execute("UPDATE meta SET value = 'memory-0.0' WHERE key = 'schema_version'")
    con.commit()
    con.close()
    with pytest.raises(MemoryStoreError):
        MemoryStore(path)
    assert MEMORY_SCHEMA_VERSION == "memory-0.1"


def test_handoff_changes_are_stored_without_labels():
    with MemoryStore() as store:
        n = seed_from_handoff(store, HANDOFF_ROOT / "users-email-removed")
        h = load_handoff(HANDOFF_ROOT / "users-email-removed")
        assert n == len(h["changes"]) == 1
        (item,) = store.changes()
        assert item.label is None and item.impact is not None and item.source == "ws1-handoff"


def test_retrieval_beats_random_at_family_level(seeded):
    store, _ = seeded
    s = evaluate_retrieval(store, k=3)["summary"]
    assert s["queries_with_results"] == s["queries"]
    assert s["family"]["precision_at_k"] > 2 * s["family"]["random_precision"]
