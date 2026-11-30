"""Importing Workstream 1 `analyze` hand-offs (hash-based change ids) onto benchmark change ids."""

import json

from tg_helpers import BENCHMARK

from api_sentinel.test_generation.benchmark import load_benchmark
from api_sentinel.test_generation.handoff import import_handoffs, write_import
from api_sentinel.test_generation.runner import load_impacts

CASES = load_benchmark(BENCHMARK, ["users-email-removed", "sessions-created-status-changed",
                                   "cart-quantity-string"])


def _handoff(root, pair, changes, impacts):
    d = root / pair
    d.mkdir(parents=True)
    (d / "handoff.json").write_text(json.dumps({"handoff_version": "handoff-0.1", "pair_id": pair,
                                                "changes": "changes.jsonl", "impacts": "impacts.jsonl",
                                                "impact_schema": "impact_reasoning/v3 structured output"}))
    (d / "changes.jsonl").write_text("".join(json.dumps(c) + "\n" for c in changes))
    (d / "impacts.jsonl").write_text("".join(json.dumps(i) + "\n" for i in impacts))


def _change(cid, rule, method, path):
    return {"change_id": cid, "rule_id": rule, "operation": {"method": method, "path": path},
            "attributes": {"analysis_change_id": cid}}


def _impact(cid, impact=None, status="accepted", error=None):
    return {"change_id": cid, "analysis_change_id": cid, "impact": impact, "status": status, "error": error}


def test_import_matches_by_rule_and_operation(tmp_path):
    _handoff(tmp_path, "users-email-removed",
             [_change("users-email-removed#c-aaa", "response-required-property-removed", "GET", "/users/{user_id}")],
             [_impact("users-email-removed#c-aaa", {"compatibility_assessment": "BREAKING"})])
    _handoff(tmp_path, "sessions-created-status-changed",
             [_change("s#c-1", "response-success-status-removed", "POST", "/sessions"),
              _change("s#c-2", "response-success-status-added", "POST", "/sessions")],
             [_impact("s#c-1", {"x": 1}), _impact("s#c-2", {"y": 2})])
    _handoff(tmp_path, "cart-quantity-string",
             [_change("c#c-1", "request-property-type-changed", "POST", "/cart/items")],
             [_impact("c#c-1", None, status="rejected", error="invalid output")])
    _handoff(tmp_path, "not-a-case", [], [])

    rows, report = import_handoffs(tmp_path, CASES)
    by_id = {r["change_id"]: r for r in rows}
    assert by_id["users-email-removed#c1"]["impact"] == {"compatibility_assessment": "BREAKING"}
    assert by_id["users-email-removed#c1"]["source_change_id"] == "users-email-removed#c-aaa"
    assert by_id["sessions-created-status-changed#c1"]["impact"] == {"x": 1}
    assert by_id["cart-quantity-string#c1"]["impact"] is None
    assert report["missing_impact"] == [{"change_id": "cart-quantity-string#c1", "status": "rejected",
                                         "error": "invalid output"}]
    assert [e["rule_id"] for e in report["extra_findings"]] == ["response-success-status-added"]
    assert report["unknown_pairs"] == ["not-a-case"]
    assert report["counts"]["matched_with_impact"] == 2

    out = tmp_path / "out" / "impacts.jsonl"
    write_import(rows, report, out)
    loaded = load_impacts(str(out))
    assert loaded["users-email-removed#c1"] == {"compatibility_assessment": "BREAKING"}
    assert loaded["cart-quantity-string#c1"] is None
    assert (tmp_path / "out" / "impacts.report.json").is_file()


def test_unmatched_and_ambiguous(tmp_path):
    _handoff(tmp_path, "users-email-removed",
             [_change("a", "response-required-property-removed", "GET", "/users/{user_id}"),
              _change("b", "response-required-property-removed", "GET", "/users/{user_id}")], [])
    _handoff(tmp_path, "cart-quantity-string",
             [_change("c", "request-property-type-changed", "POST", "/other")], [])
    rows, report = import_handoffs(tmp_path, CASES)
    assert rows == []
    assert report["ambiguous"] == [{"change_id": "users-email-removed#c1", "candidates": ["a", "b"]}]
    assert report["unmatched_benchmark"] == ["cart-quantity-string#c1"]       # wrong operation does not match
    assert report["cases_without_handoff"] == ["sessions-created-status-changed"]


def test_single_handoff_directory(tmp_path):
    _handoff(tmp_path, "users-email-removed",
             [_change("u", "response-required-property-removed", "GET", "/users/{user_id}")],
             [_impact("u", {"ok": True})])
    rows, report = import_handoffs(tmp_path / "users-email-removed", CASES)
    assert report["handoffs"] == 1 and rows[0]["impact"] == {"ok": True}
