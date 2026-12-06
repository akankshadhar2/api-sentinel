"""Local server for the API Sentinel demo UI (standard library only).

    python demo_ui/server.py                     # http://127.0.0.1:8765
    python demo_ui/server.py --port 9000

Serves the static UI and three endpoints:

    GET  /api/bundle   the recorded demo bundle (data/bundle.json; rebuilt from sources if missing)
    GET  /api/status   which backend modes are available (never returns secrets)
    POST /api/run      {"mode": "replay" | "live", "pipeline": "ws3" | "ws2" | "agent", "case": <benchmark pair>,
                        "memory": bool, "feedback": bool, "confirm_paid": bool}
                       replay/ws3: re-executes the recorded full-agent run (demo/app.py + cassette), offline
                       replay/ws2: re-executes Workstream 2's recorded tests against the V1/V2 mocks, offline
                       replay/agent: re-executes the final tests of Workstream 3.s gpt-4.1 run (one condition), offline
                       live:       runs the Workstream 3 agent with gpt-4.1 (paid); refused unless confirm_paid is true

The "Memory & feedback" page is served from demo/ws3_dashboard (see its api.py): /mf/* for its assets and data,
/api/mf/* for its status, retrieval queries and streamed agent runs.

Backend execution needs a checkout of main (it contains Workstream 3: `demo/app.py`, `src/api_sentinel/agent`):
    SENTINEL_CHECKOUT   path to that checkout (default: this repository)
    SENTINEL_PYTHON     interpreter with its requirements installed (default: this interpreter)
    SENTINEL_ALLOW_LIVE=1   required for mode "live" (paid gpt-4.1 calls; OPENAI_API_KEY from the checkout's .env)

"replay" re-executes the whole pipeline offline from the recorded cassette: the generated tests are really run
against the V1 and V2 mock services, only the LLM answers come from the recording. Without a Workstream 3
checkout the UI still works in "recorded playback" mode from data/bundle.json.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bundle as B  # noqa: E402

UI = B.UI
STATIC = UI / "static"
RUNS = UI / "runs"  # git-ignored; one fresh directory per backend run
_lock = threading.Lock()
_mf = None


def mf_api():
    """The Memory & feedback page backend (demo/ws3_dashboard/api.py), imported on first use."""
    global _mf
    if _mf is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("mf_api", B.ROOT / "demo" / "ws3_dashboard" / "api.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _mf = mod
    return _mf


def checkout() -> Path:
    return Path(os.environ.get("SENTINEL_CHECKOUT", str(B.ROOT))).expanduser().resolve()


LIVE_DISABLED = "Live GPT-4.1 is disabled. Restart the server with SENTINEL_ALLOW_LIVE=1 to enable paid model execution."


def status() -> dict:
    co = checkout()
    has_ws3 = (co / "demo" / "app.py").is_file() and (co / "src" / "api_sentinel" / "agent").is_dir()
    has_ws2 = (co / "src" / "api_sentinel" / "test_generation" / "pipeline.py").is_file() and \
        (co / "benchmark" / "v0.1" / "cases").is_dir()
    allow_live = os.environ.get("SENTINEL_ALLOW_LIVE") == "1"
    env_file = co / ".env"
    has_key = bool(os.environ.get("OPENAI_API_KEY")) or (
        env_file.is_file() and any(ln.strip().startswith("OPENAI_API_KEY=") and ln.split("=", 1)[1].strip()
                                   for ln in env_file.read_text().splitlines()))
    reasons = {}
    if not has_ws2:
        reasons["replay_ws2"] = (f"{co} has no Workstream 2 code or benchmark. Set SENTINEL_CHECKOUT to a checkout of "
                                 "main.")
    if not has_ws3:
        reasons["replay"] = (f"{co} has no Workstream 3 code (demo/app.py). Set SENTINEL_CHECKOUT to a checkout of "
                             "main (Workstream 3 is merged at 1e73c22).")
    if not allow_live:
        reasons["live"] = LIVE_DISABLED
    elif not has_ws3:
        reasons["live"] = reasons["replay"]
    elif not has_key:
        reasons["live"] = (f"Live mode is enabled but no OPENAI_API_KEY was found in the environment or in {co}/.env. "
                           "Add the key and restart the server.")
    return {"backend": True, "checkout": str(co), "case": B.CASE, "allow_live": allow_live, "has_key": has_key,
            "modes": {"playback": True, "replay": has_ws3, "replay_ws2": has_ws2,
                      "live": has_ws3 and allow_live and has_key},
            "price_usd_per_token": B.PRICE, "reasons": reasons}


def _env(strip_keys: bool) -> dict:
    env = {**os.environ, "PYTHONPATH": "src", "PYTHONUTF8": "1"}
    if strip_keys:  # offline modes must not be able to call a model
        for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
            env.pop(k, None)
    return env


def replay_ws2(case: str, cond: str | None = None) -> dict:
    """Re-execute recorded tests for one pair (no LLM): Workstream 2's run, or with ``cond`` the final test suite of
    one condition of Workstream 3's gpt-4.1 run."""
    if cond is not None and cond not in B.WS3_CONDS:
        raise ValueError(f"unknown condition {cond!r}")
    records = (B.WS3_RECORDING / cond if cond else B.WS2_RECORDING / B.WS2_RUN_ID) / "changes.jsonl"
    rows = B.ws2_rows(records)
    if case not in rows:
        raise ValueError(f"no recording for {case}")
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out = RUNS / f"{stamp}-{case}-replay-{cond or 'ws2'}"
    out.mkdir(parents=True, exist_ok=False)
    cmd = [os.environ.get("SENTINEL_PYTHON", sys.executable), str(UI / "reexecute_ws2.py"), "--records", str(records),
           "--case", case, "--out", str(out)]
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=checkout(), env=_env(True), capture_output=True, text=True, timeout=300)
    elapsed = time.time() - t0
    (out / "stdout.log").write_text(proc.stdout + "\n--- stderr ---\n" + proc.stderr)
    if proc.returncode != 0:
        raise RuntimeError(f"re-execution exited with {proc.returncode}: {proc.stderr.strip()[-800:]}")
    fresh = B._jsonl(out / "changes.jsonl")[0]
    if cond:
        run = B.load_ws3_run(fresh, cond, B._memory(B.WS3_RECORDING / cond / "memory.sqlite", []), source="replay",
                             label="Recorded — WS1 + WS2 + WS3, tests re-executed offline")
    else:
        run = B.load_ws2_run(fresh, source="replay", label="Recorded — WS1 + WS2, tests re-executed offline")
        run["impact_input"] = B.load_ws2_impacts().get(case)
    run["replay_comparison"] = json.loads((out / "comparison.json").read_text())
    run.update({"wall_clock_s": round(elapsed, 1), "command": " ".join(cmd[1:]), "stdout": proc.stdout[-6000:]})
    return run


def run_pipeline(mode: str, memory: bool, feedback: bool, case: str = B.CASE, pipeline: str = "ws3",
                 confirm_paid: bool = False) -> dict:
    st = status()
    if mode not in ("replay", "live") or pipeline not in ("ws3", "ws2", "agent"):
        raise ValueError(f"unknown mode {mode!r} / pipeline {pipeline!r}")
    if mode == "live" and pipeline != "ws3":
        raise ValueError("live runs use the full Workstream 3 agent (pipeline ws3)")
    if mode == "live" and pipeline == "agent":
        pipeline = "ws3"
    key = "replay_ws2" if mode == "replay" and pipeline in ("ws2", "agent") else mode
    if not st["modes"][key]:
        raise PermissionError(st["reasons"].get(key, "mode unavailable"))
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,80}", case or "") or \
            not (checkout() / "benchmark" / "v0.1" / "cases" / case / "case.yaml").is_file():
        raise ValueError(f"unknown benchmark pair {case!r}")
    if key == "replay_ws2":
        if pipeline == "agent":  # re-execute the final suite of Workstream 3's recorded gpt-4.1 run
            return replay_ws2(case, "memory_feedback" if memory and feedback else "memory" if memory
                              else "feedback" if feedback else "baseline")
        return replay_ws2(case)
    if mode == "replay" and case != B.CASE:
        raise ValueError(f"no full-agent recording for {case}; only {B.CASE} has one. "
                         "Use the recorded WS1 + WS2 run for this pair.")
    if mode == "live":
        if not confirm_paid:
            raise ValueError("live runs are paid: confirm_paid must be true (the UI asks for confirmation first)")
        results = B.WS1_HANDOFF / case / "results.jsonl"
        if results.is_file() and not any(json.loads(x).get("scope") != "metadata"
                                         for x in results.read_text().splitlines() if x.strip()):
            raise ValueError(f"Workstream 1 found no contract change in {case}: the agent has nothing to test, "
                             "so no paid call was made.")
    variant = "full" if (memory or feedback) else "ws2only"
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out = RUNS / f"{stamp}-{case}-{mode}-{variant}"
    out.mkdir(parents=True, exist_ok=False)
    cmd = [os.environ.get("SENTINEL_PYTHON", sys.executable), "demo/app.py", case, "--out", str(out)]
    cassette = out / "cassette.jsonl"
    if mode == "replay":
        src = B.RECORDED / ("full" if memory and feedback else "ws2only") / "cassette.jsonl"
        if memory != feedback:
            raise ValueError("replay has recordings only for memory+feedback on, or both off")
        cassette = src
        cmd += ["--provider", "replay", "--cassette", str(src)]
    else:
        cmd += ["--provider", "openai", "--record", str(cassette)]
    if not memory:
        cmd.append("--no-memory")
    if not feedback:
        cmd.append("--no-feedback")
    env = _env(mode == "replay")  # prove the replay needs no key
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=checkout(), env=env, capture_output=True, text=True, timeout=900)
    elapsed = time.time() - t0
    (out / "stdout.log").write_text(proc.stdout + "\n--- stderr ---\n" + proc.stderr)
    spent = ""
    if mode == "live" and cassette.is_file():  # report what was actually spent, even if the run failed later
        calls = B._cassette_calls(cassette)
        cost = sum(c["est_cost_usd"] or 0 for c in calls)
        spent = f" ({len(calls)} model call(s) completed before the failure, estimated ${cost:.4f})"
    if proc.returncode != 0:
        err = proc.stderr.strip()
        hint = ""
        if re.search(r"401|invalid_api_key|Incorrect API key|AuthenticationError", err):
            hint = "The OpenAI API rejected the key. "
        elif re.search(r"429|rate limit|insufficient_quota", err, re.I):
            hint = "The OpenAI API refused the request (rate limit or quota). "
        elif re.search(r"timed out|ConnectError|Connection", err):
            hint = "Could not reach the OpenAI API (network). "
        raise RuntimeError(f"{hint}demo/app.py exited with {proc.returncode}{spent}: {err[-600:]}")
    run_dirs = sorted(p for p in out.iterdir() if p.is_dir() and (p / "changes.jsonl").is_file())
    if not run_dirs:
        raise RuntimeError(f"demo/app.py finished but wrote no changes.jsonl{spent}: {proc.stdout.strip()[-400:]}")
    label = ("Memory + feedback" if memory else "WS2 only") + (" — live gpt-4.1" if mode == "live" else
                                                                 " — re-executed from recording")
    run = B.load_run(run_dirs[-1], cassette, label=label, source=mode)
    run.update({"wall_clock_s": round(elapsed, 1), "command": " ".join(cmd[1:]), "stdout": proc.stdout[-6000:]})
    return run


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(STATIC), **kw)

    def log_message(self, fmt, *args):  # quieter console
        sys.stderr.write("  %s\n" % (fmt % args))

    def _json(self, obj, code=HTTPStatus.OK):
        body = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _bytes(self, body: bytes, ctype: str, code=HTTPStatus.OK):
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _mf_get(self):
        path, _, query = self.path.partition("?")
        try:
            mf = mf_api()
            if path.startswith("/mf/"):
                return self._bytes(*mf.asset(path[len("/mf/"):]))
            if path == "/api/mf/status":
                return self._json(mf.status())
            if path == "/api/mf/retrieve":
                return self._json(mf.retrieve(query))
        except KeyError as e:
            return self._json({"error": f"not found: {e}"}, HTTPStatus.NOT_FOUND)
        except ValueError as e:
            return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        except Exception as e:  # report backend failures to the UI instead of dropping the connection
            return self._json({"error": f"{type(e).__name__}: {e}"}, HTTPStatus.INTERNAL_SERVER_ERROR)
        return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

    def _mf_run(self):
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 10_000)) or b"{}")
            mf = mf_api()
            mf.check_run(body)
        except (ValueError, json.JSONDecodeError) as e:
            return self._json({"error": str(e) or "invalid JSON"}, HTTPStatus.BAD_REQUEST)
        except Exception as e:
            return self._json({"error": f"{type(e).__name__}: {e}"}, HTTPStatus.INTERNAL_SERVER_ERROR)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        gone = {"flag": False}

        def emit(event: dict) -> None:
            if gone["flag"]:
                raise mf.live.Cancelled()
            try:
                self.wfile.write((json.dumps(event) + "\n").encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                gone["flag"] = True
                raise mf.live.Cancelled() from None

        mf.run(body, emit, cancelled=lambda: gone["flag"])

    def do_GET(self):
        if self.path.startswith(("/mf/", "/api/mf/")):
            return self._mf_get()
        if self.path == "/api/status":
            return self._json(status())
        if self.path == "/api/bundle":
            path = B.DATA / "bundle.json"
            if not path.is_file():
                B.main()
            return self._json(json.loads(path.read_text()))
        if self.path.startswith("/data/bundle.json"):  # same file for static hosting
            self.path = "/api/bundle"
            return self.do_GET()
        return super().do_GET()

    def do_POST(self):
        if self.path == "/api/mf/run":
            return self._mf_run()
        if self.path != "/api/run":
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except json.JSONDecodeError:
            return self._json({"error": "invalid JSON"}, HTTPStatus.BAD_REQUEST)
        if not _lock.acquire(blocking=False):
            return self._json({"error": "a run is already in progress"}, HTTPStatus.CONFLICT)
        try:
            run = run_pipeline(req.get("mode", "replay"), bool(req.get("memory", True)), bool(req.get("feedback", True)),
                               str(req.get("case") or B.CASE), str(req.get("pipeline") or "ws3"),
                               req.get("confirm_paid") is True)
            return self._json({"ok": True, "run": run})
        except PermissionError as e:
            return self._json({"error": str(e)}, HTTPStatus.FORBIDDEN)
        except ValueError as e:
            return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        except Exception as e:  # report backend failures to the UI instead of dropping the connection
            return self._json({"error": f"{type(e).__name__}: {e}"}, HTTPStatus.INTERNAL_SERVER_ERROR)
        finally:
            _lock.release()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    args = p.parse_args(argv)
    if not (B.DATA / "bundle.json").is_file():
        B.main()
    st = status()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"API Sentinel demo UI: http://{args.host}:{args.port}")
    print(f"  backend checkout: {st['checkout']}")
    for m, ok in st["modes"].items():
        print(f"  mode {m:8} {'available' if ok else 'unavailable: ' + st['reasons'].get(m, '')}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
