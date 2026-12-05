"""Tests for the demo UI backend (run: python -m pytest demo_ui/tests -q).

The backend-execution test needs a Workstream 3 checkout:
    SENTINEL_CHECKOUT=<checkout of main> SENTINEL_PYTHON=<its python> python -m pytest demo_ui/tests -q
"""

import csv
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

UI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UI))
import bundle as B  # noqa: E402
import server  # noqa: E402


@pytest.fixture(scope="module")
def built():
    return B.build()


def test_dataset_counts_come_from_tables(built):
    per_pair = list(csv.DictReader((B.TABLES / "pilot_per_pair.csv").open()))
    d = built["results"]["dataset"]
    assert d["pilot_pairs"] == len(per_pair) == 15
    assert d["pilot_contract_changes"] == sum(int(r["n_contract_changes"]) for r in per_pair) == 2318
    assert d["synthetic_cases"] == 23


def test_recorded_runs_match_raw_outputs(built):
    for key in ("full", "ws2only"):
        raw = json.loads((B.RECORDED / key / "changes.jsonl").read_text().splitlines()[0])
        run = built["runs"][key]
        ch = run["changes"][0]
        assert [v["outcome"] for v in ch["verdicts"]] == [v["outcome"] for v in raw["verdicts"]]
        assert run["totals"]["llm_calls"] == len((B.RECORDED / key / "cassette.jsonl").read_text().splitlines())
        assert run["totals"]["input_tokens"] == raw["generation"]["provenance"]["input_tokens"]
        assert run["verdict"].startswith("BREAKING")
    hits = built["runs"]["full"]["changes"][0]["agent"]["memory_hits"]
    assert [h["change_id"].split("#")[0] for h in hits] == [
        "users-nickname-added", "products-price-string", "users-create-nickname-removed"]
    assert all(built["runs"]["full"]["memory"]["hit_records"][h["change_id"]] for h in hits)
    assert built["runs"]["ws2only"]["memory"] is None


def test_ws1_labels(built):
    c = next(x for x in built["ws1"]["changes"] if x["scope"] != "metadata")
    assert (c["rules"]["label"], c["severity_baseline"]["label"], c["llm_impact"]["label"]) == (
        "BREAKING", "BREAKING", "POTENTIALLY_BREAKING")


def test_every_source_is_hashed(built):
    assert len(built["meta"]["sources"]) >= 15
    assert all(len(v) == 64 for v in built["meta"]["sources"].values())


def test_no_secrets_in_recorded_data():
    for p in (UI / "data").rglob("*"):
        if p.is_file() and p.suffix in {".json", ".jsonl", ".md", ".csv"}:
            text = p.read_text(errors="ignore")
            assert "sk-" not in text and "OPENAI_API_KEY=" not in text, p


@pytest.fixture(scope="module")
def http():
    srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(path, body=None):
        req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=900) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    yield call
    srv.shutdown()


def test_server_static_and_bundle(http):
    code, body = http("/")
    assert code == 200 and b"API Sentinel" in body
    code, body = http("/api/bundle")
    assert code == 200 and json.loads(body)["case"] == "users-email-removed"
    code, body = http("/data/bundle.json")
    assert code == 200
    code, body = http("/api/status")
    st = json.loads(body)
    assert st["modes"]["playback"] is True and "OPENAI" not in body.decode().upper().replace("OPENAI_API_KEY IN", "")


def test_server_rejects_bad_requests(http):
    assert http("/api/run", {"mode": "nope"})[0] in (400, 403)
    if not server.status()["modes"]["live"]:
        code, body = http("/api/run", {"mode": "live"})
        assert code == 403 and json.loads(body)["error"]


@pytest.mark.skipif(not server.status()["modes"]["replay"], reason="needs SENTINEL_CHECKOUT with Workstream 3")
def test_backend_replay_reexecutes_pipeline(http):
    code, body = http("/api/run", {"mode": "replay", "memory": True, "feedback": True})
    assert code == 200, body[:500]
    run = json.loads(body)["run"]
    rec = B.build()["runs"]["full"]
    assert run["source"] == "replay"
    got, want = run["changes"][0], rec["changes"][0]
    assert [v["outcome"] for v in got["verdicts"]] == [v["outcome"] for v in want["verdicts"]]
    assert [v["title"] for v in got["verdicts"]] == [v["title"] for v in want["verdicts"]]
    assert got["agent"]["memory_hits"] == want["agent"]["memory_hits"]
    assert run["verdict"].split(":")[0] == rec["verdict"].split(":")[0]  # sentence wording may change in demo/app.py


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_frontend_logic_with_node():
    r = subprocess.run(["node", str(UI / "tests" / "events.test.js")], capture_output=True, text=True,
                       env={**os.environ, "NODE_NO_WARNINGS": "1"})
    assert r.returncode == 0, r.stdout + r.stderr


def test_server_rejects_unknown_or_unsafe_pairs(http):
    for case in ("../etc", "no-such-pair", "UPPER"):
        code, body = http("/api/run", {"mode": "replay", "case": case})
        assert code in (400, 403), case


def test_bundle_has_change_analysis_for_every_pair(built):
    assert len(built["ws1_cases"]) == 23
    assert built["recorded_cases"] == ["users-email-removed"]


def test_ws2_experiment_matches_committed_results(built):
    ws2 = built["results"]["ws2_experiment"]
    ids = [c["id"] for c in ws2["conditions"]]
    assert ids == ["reference", "gpt41-minimal", "gpt41-spec", "gpt41-spec_fewshot", "gpt41-spec_impact",
                   "gpt41-spec_norepair"]
    for c in ws2["conditions"]:
        raw = json.loads((B.WS2_RESULTS / c["run_id"] / "metrics.json").read_text())
        assert c["metrics"] == raw
        rd = raw["regression_detection"]
        seeded = [x for x in c["per_change"] if x["seeded"]]
        assert len(c["per_change"]) == 23 and len(seeded) == raw["n_seeded_regressions"] == 16
        assert sum(x["detected"] for x in seeded) == rd["tp"]
        assert sorted(x["case_id"] for x in seeded if not x["detected"]) == sorted(
            m.split("#")[0] for m in rd["missed_regressions"])
    flags = {c["id"]: (c["include_spec"], c["include_impact"], c["few_shot"], c["max_attempts"]) for c in ws2["conditions"]}
    assert flags["gpt41-minimal"] == (False, False, False, 2.0)
    assert flags["gpt41-spec_impact"] == (True, True, False, 2.0)
    assert flags["gpt41-spec_norepair"] == (True, False, False, 1.0)
    assert ws2["provenance"]["source_commit"] == "9ecb407"


def test_every_pair_has_a_ws2_recording_labelled_without_ws3(built):
    rows = B.ws2_rows()
    assert set(built["ws2_runs"]) == set(rows) == set(built["ws1_cases"]) and len(rows) == 23
    for case, run in built["ws2_runs"].items():
        assert run["pipeline"] == "ws2" and run["includes_ws3"] is False and run["memory"] is None
        ch = run["changes"][0]
        assert ch["agent"]["memory_hits"] == [] and not ch["agent"]["feedback_rounds"] and ch["agent"]["trace"] == []
        assert [v["outcome"] for v in ch["verdicts"]] == [v["outcome"] for v in rows[case]["verdicts"]]
        assert run["totals"]["input_tokens"] == rows[case]["generation"]["provenance"]["input_tokens"]
        assert run["verdict"].startswith("BREAKING") == any(
            v["outcome"] == "CONFIRMED_REGRESSION" for v in rows[case]["verdicts"])
    # the full-agent recording is untouched and still the only WS3 one
    assert built["recorded_cases"] == ["users-email-removed"] and built["runs"]["full"]["pipeline"] == "ws3"


def test_ws2_recording_is_a_byte_copy_with_provenance():
    import hashlib
    src = B.ROOT / "results" / "test_generation" / B.WS2_RUN_ID / "changes.jsonl"
    copy = B.WS2_RECORDING / B.WS2_RUN_ID / "changes.jsonl"
    if src.is_file():
        assert hashlib.sha256(src.read_bytes()).digest() == hashlib.sha256(copy.read_bytes()).digest()
    prov = json.loads((B.WS2_RECORDING / "provenance.json").read_text())
    assert prov["includes_ws3"] is False and prov["run_id"] == B.WS2_RUN_ID


def test_live_requires_explicit_confirmation(monkeypatch, http):
    monkeypatch.setattr(server, "status", lambda: {"modes": {"live": True, "replay": True, "replay_ws2": True},
                                                   "reasons": {}})
    code, body = http("/api/run", {"mode": "live", "case": "users-email-removed"})
    assert code == 400 and b"confirm_paid" in body
    code, body = http("/api/run", {"mode": "live", "case": "users-email-removed", "confirm_paid": "yes"})
    assert code == 400  # only the JSON boolean true counts


def test_live_disabled_message():
    import os as _os
    if _os.environ.get("SENTINEL_ALLOW_LIVE") != "1":
        assert server.status()["reasons"]["live"] == (
            "Live GPT-4.1 is disabled. Restart the server with SENTINEL_ALLOW_LIVE=1 to enable paid model execution.")


@pytest.mark.skipif(not server.status()["modes"].get("replay_ws2"), reason="needs SENTINEL_CHECKOUT with Workstream 2")
def test_ws2_replay_reexecutes_recorded_tests(http):
    for case in ("tickets-status-enum-added", "users-email-removed"):
        code, body = http("/api/run", {"mode": "replay", "pipeline": "ws2", "case": case})
        assert code == 200, body[:400]
        run = json.loads(body)["run"]
        assert run["source"] == "replay" and run["pipeline"] == "ws2"
        assert run["replay_comparison"]["all_outcomes_match"] and run["replay_comparison"]["all_status_match"]


def test_every_pair_has_four_ws3_conditions(built):
    assert set(built["ws3_runs"]) == set(built["ws1_cases"])
    for case, conds in built["ws3_runs"].items():
        assert list(conds) == list(B.WS3_CONDS)
        for cond, run in conds.items():
            raw = next(r for r in B._jsonl(B.WS3_RECORDING / cond / "changes.jsonl") if r["case_id"] == case)
            ch = run["changes"][0]
            assert [v["outcome"] for v in ch["verdicts"]] == [v["outcome"] for v in raw["verdicts"]]
            assert run["includes_ws3"] and (run["memory"] is not None) == cond.startswith("memory")
            assert ch["agent"]["memory_hits"] == raw["agent"]["memory_hits"]
    prov = json.loads((B.WS3_RECORDING.parent / "provenance.json").read_text())
    import hashlib
    for rel, h in prov["sha256"].items():
        assert hashlib.sha256((B.WS3_RECORDING / rel).read_bytes()).hexdigest() == h, rel


@pytest.mark.skipif(not server.status()["modes"].get("replay_ws2"), reason="needs SENTINEL_CHECKOUT")
def test_ws3_experiment_replay_reexecutes_tests(http):
    code, body = http("/api/run", {"mode": "replay", "pipeline": "agent", "case": "orders-id-uuid",
                                   "memory": True, "feedback": True})
    assert code == 200, body[:400]
    run = json.loads(body)["run"]
    assert run["condition"] == "memory_feedback" and run["replay_comparison"]["all_outcomes_match"]
