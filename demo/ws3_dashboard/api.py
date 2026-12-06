"""Backend of the demo UI's "Memory & feedback" page: page assets, results data, live agent runs and retrieval.

The demo UI server (demo_ui/server.py) mounts these handlers under two prefixes:

    GET  /mf/app.js, /mf/style.css   the page module and its styles
    GET  /mf/data.js                 results, rebuilt from results/agent/ on every request
    GET  /api/mf/status              available run modes and the 23 benchmark changes
    GET  /api/mf/retrieve            live retrieval: ?change=<id>&k=3&exclusion=pair&min_score=0.35
    POST /api/mf/run                 runs the agent on one change; streams progress as JSON lines
                                     body: {"change": id, "condition": name, "mode": "recorded" | "live", "confirm": bool}

Recorded runs replay the gpt-4.1 experiment's model answers and execute every test for real; they need no API key.
Live runs call gpt-4.1 and need OPENAI_API_KEY in .env plus "confirm": true. The key is never sent to the page.
"""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import parse_qs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for _p in (str(ROOT / "src"), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import build  # noqa: E402
import live  # noqa: E402

ASSETS = {"app.js": "text/javascript", "style.css": "text/css"}


class BadRequest(ValueError):
    """A request the page should not have sent (answered with HTTP 400)."""


def asset(name: str) -> tuple[bytes, str]:
    """Static page files and the results data (``/mf/<name>``)."""
    if name == "data.js":
        return build.data_js(build.build_data()).encode("utf-8"), "text/javascript"
    if name not in ASSETS:
        raise KeyError(name)
    return (HERE / name).read_bytes(), ASSETS[name]


def status() -> dict:
    return {"server": True, "live_available": live.live_available(), "recorded_models": list(live.MODELS),
            "live_model": live.LIVE_MODEL, "conditions": list(live.CONDITIONS), "changes": live.pairs()}


def retrieve(query: str) -> dict:
    q = {k: v[0] for k, v in parse_qs(query).items()}
    if "change" not in q:
        raise BadRequest("missing change")
    k = max(1, min(10, int(q.get("k", 3))))
    min_score = max(0.0, min(1.0, float(q.get("min_score", 0.35))))
    return live.retrieve(q["change"], k=k, exclusion=q.get("exclusion", "pair"), min_score=min_score)


def check_run(body: dict) -> None:
    if body.get("mode", "recorded") == "live" and not body.get("confirm"):
        raise BadRequest("live runs call the OpenAI API; send confirm: true")


def run(body: dict, emit, cancelled) -> None:
    """Run the agent, passing every progress event to ``emit``; failures are reported as an error event."""
    try:
        live.run_agent(body.get("change", ""), body.get("condition", "memory_feedback"), body.get("mode", "recorded"),
                       body.get("model", "gpt-4.1"), emit, cancelled=cancelled)
    except live.Cancelled:
        return
    except Exception as exc:  # report every failure to the page instead of dropping the stream
        try:
            emit({"type": "error", "error": f"{type(exc).__name__}: {exc}"})
        except live.Cancelled:
            pass
