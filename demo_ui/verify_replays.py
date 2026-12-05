"""Check that every recorded run in the demo can be replayed offline, and that replays match the recordings.

    SENTINEL_CHECKOUT=<checkout of main> SENTINEL_PYTHON=<its python> python demo_ui/verify_replays.py

For each of the 23 benchmark pairs it re-executes the recorded Workstream 2 tests and the final tests of all four
conditions of Workstream 3's gpt-4.1 run (no LLM), and for
users-email-removed it re-runs the full Workstream 3 agent from its cassette (memory + feedback on, and off). API keys
are removed from the subprocess environment, so no model can be called. Writes demo_ui/data/replay_check.json, which
the UI shows; nothing else is modified.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bundle as B  # noqa: E402
import server  # noqa: E402

# Fields compared between a replay and its recording (timings such as duration_ms and latency are excluded).
VERDICT_KEYS = ("outcome", "title", "category", "request", "assertions", "predicted_v2", "evidence", "validation_errors")


def _exec(r):
    return None if r is None else {"status_code": r.get("status_code"), "body": r.get("body"),
                                   "assertion_results": r.get("assertion_results"), "error": r.get("error")}


def _norm_change(c: dict) -> dict:
    return {
        "verdicts": [{**{k: v.get(k) for k in VERDICT_KEYS}, "v1": _exec(v.get("v1")), "v2": _exec(v.get("v2"))}
                     for v in c["verdicts"]],
        "candidates": c["generation"]["candidates"],
        "agent": {k: c["agent"].get(k) for k in ("memory_hits", "feedback_rounds", "recovered_by_feedback", "rounds",
                                                 "round_outcomes", "stored_tests")},
    }


def diff(a, b, path="") -> list[str]:
    if type(a) is not type(b):
        return [f"{path}: {a!r} != {b!r}"]
    if isinstance(a, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            out += diff(a.get(k), b.get(k), f"{path}/{k}")
        return out
    if isinstance(a, list):
        if len(a) != len(b):
            return [f"{path}: length {len(a)} != {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in diff(x, y, f"{path}/{i}")]
    return [] if a == b else [f"{path}: {a!r} != {b!r}"]


def main() -> int:
    st = server.status()
    if not (st["modes"]["replay_ws2"] and st["modes"]["replay"]):
        print("needs SENTINEL_CHECKOUT with Workstream 2 and 3 (a checkout of main):", st["reasons"])
        return 2
    co = server.checkout()
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=co, capture_output=True, text=True).stdout.strip()
    except OSError:
        commit = ""
    commit = commit or os.environ.get("SENTINEL_CHECKOUT_COMMIT", "") or f"unknown (no .git in {co.name})"
    rows = B.ws2_rows()
    ws1 = {d.name for d in B.WS1_HANDOFF.iterdir() if (d / "handoff.json").is_file()}
    cases = {}
    for case in sorted(ws1 | set(rows)):
        entry = {"ws2_recording": case in rows, "ws3_recording": case in [B.CASE], "ws2_replay": None}
        if case in rows:
            run = server.replay_ws2(case)
            cmp = run["replay_comparison"]
            rec = B.load_ws2_run(rows[case])
            d = diff(_norm_change(rec["changes"][0]), _norm_change(run["changes"][0]))
            entry["ws2_replay"] = {"ok": cmp["all_outcomes_match"] and cmp["all_status_match"] and not d,
                                   "tests": cmp["tests"], "outcomes_match": cmp["all_outcomes_match"],
                                   "status_match": cmp["all_status_match"], "verdict_match": rec["verdict"] == run["verdict"],
                                   "field_differences": d[:10], "wall_clock_s": run["wall_clock_s"]}
            print(f"{case:34} WS2 replay {'OK ' if entry['ws2_replay']['ok'] else 'DIFF'} "
                  f"{cmp['tests']} tests {len(d)} differences")
        if case in B.ws2_rows(B.WS3_RECORDING / "baseline" / "changes.jsonl"):
            entry["ws3_experiment_replay"] = {}
            for cond in B.WS3_CONDS:
                run = server.replay_ws2(case, cond)
                cmp = run["replay_comparison"]
                rec = B.load_ws3_run(B.ws2_rows(B.WS3_RECORDING / cond / "changes.jsonl")[case], cond, None)
                d = diff(_norm_change(rec["changes"][0]), _norm_change(run["changes"][0]))
                ok = cmp["all_outcomes_match"] and cmp["all_status_match"] and not d
                entry["ws3_experiment_replay"][cond] = {"ok": ok, "tests": cmp["tests"], "field_differences": d[:10]}
                print(f"{case:34} WS3 {cond:16} {'OK ' if ok else 'DIFF'} {cmp['tests']} tests {len(d)} differences")
        cases[case] = entry
    ws3 = {}
    for key, mem in (("full", True), ("ws2only", False)):
        rec = B.load_run(B.RECORDED / key, B.RECORDED / key / "cassette.jsonl")
        run = server.run_pipeline("replay", mem, mem, B.CASE, "ws3")
        d = diff([_norm_change(c) for c in rec["changes"]], [_norm_change(c) for c in run["changes"]])
        d += diff({k: rec["totals"][k] for k in ("llm_calls", "input_tokens", "output_tokens")},
                  {k: run["totals"][k] for k in ("llm_calls", "input_tokens", "output_tokens")}, "/totals")
        d += [] if rec["verdict"].split(":")[0] == run["verdict"].split(":")[0] else [f"/verdict: {rec['verdict']!r} != {run['verdict']!r}"]
        ws3[key] = {"ok": not d, "identical_fields_checked": list(VERDICT_KEYS) + ["v1", "v2", "candidates", "agent",
                                                                                     "totals", "verdict"],
                    "field_differences": d[:10], "wall_clock_s": run["wall_clock_s"]}
        print(f"{B.CASE:34} WS3 replay ({key}) {'IDENTICAL' if not d else 'DIFF'} {d[:3]}")
    cases[B.CASE]["ws3_replay"] = ws3
    out = {"checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "checkout_commit": commit,
           "api_keys_removed": True, "cases": cases}
    (B.DATA / "replay_check.json").write_text(json.dumps(out, indent=1) + "\n")
    ok = all((c["ws2_replay"] or {}).get("ok", True) for c in cases.values()) and \
        all(v["ok"] for c in cases.values() for v in (c.get("ws3_experiment_replay") or {}).values()) and all(v["ok"] for v in ws3.values())
    print(("ALL REPLAYS MATCH" if ok else "SOME REPLAYS DIFFER") + f"; wrote {B.DATA / 'replay_check.json'}")
    return 0 if ok else 1


if __name__ == "__main__":
    os.environ.pop("OPENAI_API_KEY", None)
    raise SystemExit(main())
