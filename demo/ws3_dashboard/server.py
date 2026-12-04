"""Workstream 3 dashboard server: the results dashboard plus live agent runs and retrieval queries.

    python demo/ws3_dashboard/server.py            # then open http://127.0.0.1:8765/

Endpoints (local only, bound to 127.0.0.1):

    GET  /                  the dashboard
    GET  /data.js           results, rebuilt from results/agent/ on every request
    GET  /api/status        available run modes and the 23 benchmark changes
    GET  /api/retrieve      live retrieval: ?change=<id>&k=3&exclusion=pair&min_score=0.35
    POST /api/run           runs the agent on one change; streams progress as JSON lines
                            body: {"change": id, "condition": name, "mode": "recorded" | "live", "confirm": bool}

Recorded runs replay the gpt-4.1 experiment's model answers and execute every test for real; they need no API key.
Live runs call gpt-4.1 and need OPENAI_API_KEY in .env plus "confirm": true. The key is never sent to the page.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "src"), str(HERE)]

import build  # noqa: E402
import live  # noqa: E402

STATIC = {"/": ("index.html", "text/html"), "/index.html": ("index.html", "text/html"),
          "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css")}
CONDITIONS = list(live.CONDITIONS)


class Handler(BaseHTTPRequestHandler):
    server_version = "WS3Dashboard/1.0"

    def log_message(self, fmt, *args):  # quieter console: one line per API call
        if self.path.startswith("/api/"):
            sys.stderr.write(f"  {self.command} {self.path}\n")

    # ------------------------------------------------------------------ helpers
    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj) -> None:
        self._send(status, json.dumps(obj).encode("utf-8"), "application/json")

    # ------------------------------------------------------------------ GET
    def do_GET(self):  # noqa: N802
        url = urlparse(self.path)
        try:
            if url.path in STATIC:
                name, ctype = STATIC[url.path]
                return self._send(200, (HERE / name).read_bytes(), ctype)
            if url.path == "/data.js":
                return self._send(200, build.data_js(build.build_data()).encode("utf-8"), "text/javascript")
            if url.path == "/api/status":
                return self._json(200, {"server": True, "live_available": live.live_available(),
                                        "recorded_models": list(live.MODELS), "live_model": live.LIVE_MODEL,
                                        "conditions": CONDITIONS, "changes": live.pairs()})
            if url.path == "/api/retrieve":
                q = {k: v[0] for k, v in parse_qs(url.query).items()}
                k = max(1, min(10, int(q.get("k", 3))))
                exclusion = q.get("exclusion", "pair")
                min_score = max(0.0, min(1.0, float(q.get("min_score", 0.35))))
                return self._json(200, live.retrieve(q["change"], k=k, exclusion=exclusion, min_score=min_score))
        except KeyError as exc:
            return self._json(404, {"error": f"unknown change {exc}"})
        except ValueError as exc:
            return self._json(400, {"error": str(exc)})
        except Exception as exc:  # never drop the connection without an answer
            traceback.print_exc()
            return self._json(500, {"error": f"{type(exc).__name__}: {exc}"})
        self._json(404, {"error": "not found"})

    # ------------------------------------------------------------------ POST
    def do_POST(self):  # noqa: N802
        if urlparse(self.path).path != "/api/run":
            return self._json(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(length, 10_000)) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._json(400, {"error": "invalid JSON body"})
        mode = body.get("mode", "recorded")
        if mode == "live" and not body.get("confirm"):
            return self._json(400, {"error": "live runs call the OpenAI API; send confirm: true"})

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        gone = {"flag": False}

        def emit(event: dict) -> None:
            if gone["flag"]:
                raise live.Cancelled()
            try:
                self.wfile.write((json.dumps(event) + "\n").encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                gone["flag"] = True
                raise live.Cancelled() from None

        try:
            live.run_agent(body.get("change", ""), body.get("condition", "memory_feedback"), mode,
                           body.get("model", "gpt-4.1"), emit, cancelled=lambda: gone["flag"])
        except live.Cancelled:
            return
        except Exception as exc:  # report every failure to the page instead of dropping the stream
            traceback.print_exc()
            try:
                emit({"type": "error", "error": f"{type(exc).__name__}: {exc}"})
            except live.Cancelled:
                pass


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Workstream 3 dashboard server")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--open", action="store_true", help="open the dashboard in the default browser")
    args = p.parse_args(argv)
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Workstream 3 dashboard: {url}  (Ctrl+C to stop)")
    print(f"Live gpt-4.1 runs: {'available' if live.live_available() else 'unavailable (no OPENAI_API_KEY in .env)'}")
    if args.open:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
