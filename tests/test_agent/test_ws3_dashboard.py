"""The demo UI's Memory & feedback page: its data file is current and agrees with the reported results (offline)."""

import importlib.util
import json

from ws3_helpers import REPO_ROOT

DASH = REPO_ROOT / "demo" / "ws3_dashboard"


def load_builder():
    spec = importlib.util.spec_from_file_location("ws3_dashboard_build", DASH / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def committed_data() -> dict:
    text = (DASH / "data.js").read_text(encoding="utf-8")
    return json.loads(text.split("window.WS3_DATA = ", 1)[1].rstrip().rstrip(";"))


def test_committed_data_matches_a_fresh_build(tmp_path, monkeypatch):
    builder = load_builder()
    monkeypatch.setattr(builder, "HERE", tmp_path)
    builder.main()
    assert (tmp_path / "data.js").read_text(encoding="utf-8") == (DASH / "data.js").read_text(encoding="utf-8")


def test_dashboard_figures_agree_with_the_report():
    data = committed_data()
    exps = {e["model"]: e for e in data["experiments"]}
    gpt, qwen = exps["gpt-4.1"]["conditions"], exps["Qwen2.5-14B"]["conditions"]
    assert [gpt[c]["tp"] for c in data["conditions"]] == [12, 12, 13, 14]
    assert [qwen[c]["tp"] for c in data["conditions"]] == [7, 10, 5, 11]
    assert gpt["memory_feedback"]["f1"] == 0.903 and qwen["memory_feedback"]["f1"] == 0.786
    assert gpt["memory"]["recall"] == 0.812
    stats = {(s["condition"], s["outcome"]): s for s in exps["Qwen2.5-14B"]["stats"]}
    assert stats[("memory_feedback", "Covered")]["p"] == 0.062
    rounds = [r for r in exps["Qwen2.5-14B"]["rounds"] if r["condition"] == "memory_feedback"]
    assert [r["conclusive_share"] for r in rounds] == [0.386, 0.628]
    assert len(exps["gpt-4.1"]["changes"]) == 23
    pair_k1 = next(s for s in data["retrieval"]["summary"] if s["exclusion"] == "pair" and s["k"] == 1)
    assert pair_k1["family_precision_at_k"] == 0.895


def test_page_is_part_of_the_demo_ui():
    ui = (REPO_ROOT / "demo_ui" / "static" / "app.js").read_text(encoding="utf-8")
    assert 'path: "memory-feedback"' in ui
    for asset in ("/mf/style.css", "/mf/data.js", "/mf/app.js"):
        assert asset in ui and (DASH / asset.rsplit("/", 1)[1]).is_file()
    assert "window.MemoryFeedback = { mount }" in (DASH / "app.js").read_text(encoding="utf-8")


# ------------------------------------------------------------------ live server (offline: recorded gpt-4.1 answers)

def load_live():
    import sys
    for p in (str(REPO_ROOT / "src"), str(DASH)):
        if p not in sys.path:
            sys.path.insert(0, p)
    import live
    return live


def test_recorded_run_reproduces_the_experiment_exactly():
    live = load_live()
    events = []
    recorded = {c["id"]: c for c in committed_data()["experiments"][0]["changes"]}
    for cond in ("baseline", "memory_feedback"):
        events.clear()
        res = live.run_agent("orders-id-uuid#c1", cond, "recorded", "gpt-4.1", events.append)
        want = [t["outcome"] for t in recorded["orders-id-uuid#c1"]["conditions"][cond]["tests"]]
        assert [t["outcome"] for t in res["tests"]] == want
        assert res["detected"] is (cond == "memory_feedback")   # only memory + feedback finds this regression
        kinds = [e["type"] for e in events]
        assert kinds[0] == "start" and kinds[-1] == "result" and "step" in kinds
    assert any(e["type"] == "warmup" for e in events)            # online memory was restored first


def test_live_retrieval_explains_every_score():
    live = load_live()
    out = live.retrieve("articles-page-size-default#c1", k=3, exclusion="pair")
    assert out["hits"] and out["hits"][0]["id"] == "search-limit-relaxed#c1"
    for h in out["hits"]:
        assert abs(sum(h["contributions"].values()) - h["score"]) < 1e-3
        assert not h["id"].startswith("articles-page-size-default")    # never the query's own pair


def test_demo_ui_server_endpoints(monkeypatch):
    import importlib.util
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer

    spec = importlib.util.spec_from_file_location("demo_ui_server", REPO_ROOT / "demo_ui" / "server.py")
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    monkeypatch.setattr(server.mf_api().live, "live_available", lambda: False)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        status = json.load(urllib.request.urlopen(f"{base}/api/mf/status"))
        assert status["server"] and len(status["changes"]) == 23 and status["live_available"] is False
        assert "WS3_DATA" in urllib.request.urlopen(f"{base}/mf/data.js").read().decode("utf-8")
        assert "MemoryFeedback" in urllib.request.urlopen(f"{base}/mf/app.js").read().decode("utf-8")
        hits = json.load(urllib.request.urlopen(f"{base}/api/mf/retrieve?change=users-email-removed%23c1&k=2"))
        assert len(hits["hits"]) <= 2
        req = urllib.request.Request(f"{base}/api/mf/run", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"change": "users-email-removed#c1", "condition": "baseline",
                                                      "mode": "recorded"}).encode())
        lines = [json.loads(x) for x in urllib.request.urlopen(req).read().decode("utf-8").splitlines() if x]
        assert lines[-1]["type"] == "result" and lines[-1]["result"]["detected"] is True
        live_req = urllib.request.Request(f"{base}/api/mf/run", method="POST", data=b'{"mode": "live"}',
                                          headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(live_req)
            raise AssertionError("an unconfirmed live run must be refused")
        except urllib.error.HTTPError as exc:
            assert exc.code == 400
        try:
            urllib.request.urlopen(f"{base}/mf/server.py")
            raise AssertionError("only the page's own assets are served")
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
    finally:
        httpd.shutdown()
        httpd.server_close()
