"""Live operations behind the Workstream 3 dashboard server: run the agent and query the retrieval memory.

Two ways to run the agent on a benchmark change:

* ``recorded``: re-runs the recorded gpt-4.1 experiment (Experiment B) exactly. Retrieval, validation and execution
  against the V1 and V2 services run for real; only the model's answers come from the recorded responses. For the
  memory configurations, the earlier changes of the run are replayed first so the online memory holds exactly what it
  held during the experiment.
* ``live``: calls gpt-4.1 through the OpenAI API (``OPENAI_API_KEY`` in ``.env``) with the Experiment B settings.
  Responses are recorded under ``results/_scratch/`` (not committed).

Only Workstream 3 code is imported for orchestration; Workstream 1 and 2 components are used through the agent, as in
the experiments.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from api_sentinel.agent import Agent, AgentConfig, benchmark_tasks, result_row
from api_sentinel.agent.clients import RecordingClient, ReplayClient
from api_sentinel.agent.experiment import load_config
from api_sentinel.experiments.llm import LLMFatalError, make_client
from api_sentinel.experiments.provenance import load_dotenv
from api_sentinel.memory import MemoryStore, seed_from_benchmark
from api_sentinel.memory.features import change_features
from api_sentinel.memory.retrieval import TOTAL_WEIGHT, WEIGHTS, Retriever
from api_sentinel.test_generation.benchmark import load_benchmark
from api_sentinel.test_generation.generator import GenerationConfig

ROOT = Path(__file__).resolve().parents[2]
CONDITIONS = {
    "baseline": (False, False),
    "feedback": (False, True),
    "memory": (True, False),
    "memory_feedback": (True, True),
}
# Re-executable recordings. Experiment A (Qwen2.5-14B) was recorded on an earlier benchmark revision, so its prompts
# differ from the current benchmark's and it cannot be replayed; its results are shown from the run files instead.
MODELS = {
    "gpt-4.1": {"config": "experiments/configs/agent/gpt41_benchmark.yaml",
                "cassette": "results/agent/cassettes/gpt41_benchmark.jsonl"},
}
LIVE_MODEL = "gpt-4.1"

_lock = threading.Lock()          # one agent run at a time: the benchmark services and memory are shared
_cache: dict[str, Any] = {}
_local = threading.local()         # SQLite connections cannot cross threads: one retrieval store per server thread


class Cancelled(Exception):
    pass


def _cases():
    if "cases" not in _cache:
        _cache["cases"] = load_benchmark(ROOT / "benchmark" / "v0.1")
    return _cache["cases"]


def _tasks():
    if "tasks" not in _cache:
        _cache["tasks"] = benchmark_tasks(_cases())
    return _cache["tasks"]


def _seeded_memory() -> MemoryStore:
    """A fresh in-memory store seeded with the benchmark's re-verified reference tests (as in the experiments)."""
    store = MemoryStore(":memory:")
    seed_from_benchmark(store, _cases())
    return store


def pairs() -> list[dict]:
    out = []
    for t in _tasks():
        op = t.change.operation
        out.append({"id": t.task_id, "case": t.case_id, "type": t.change.change_type,
                    "regression": bool(t.seeded_regression),
                    "operation": f"{op.method} {op.path}" if op else "",
                    "message": t.change.message or ""})
    return out


def live_available() -> bool:
    load_dotenv(ROOT)
    return bool(os.environ.get("OPENAI_API_KEY"))


# ----------------------------------------------------------------------------------------------- retrieval

def retrieve(change_id: str, k: int = 3, exclusion: str = "pair", min_score: float = 0.35) -> dict:
    task = next((t for t in _tasks() if t.task_id == change_id), None)
    if task is None:
        raise KeyError(change_id)
    store = getattr(_local, "store", None)
    if store is None:
        store = _local.store = _seeded_memory()
    hits = Retriever(store, k=k, min_score=min_score, exclusion=exclusion).retrieve(task.change)
    q = change_features(task.change)
    return {
        "query": {"id": task.task_id, "type": task.change.change_type, "family": q.get("family"),
                  "direction": q.get("direction"), "method": q.get("method"), "path": q.get("path"),
                  "regression": bool(task.seeded_regression)},
        "settings": {"k": k, "exclusion": exclusion, "min_score": min_score},
        "hits": [{
            "id": h.item.change_id, "type": h.item.features.get("change_type"),
            "family": h.item.features.get("family"), "path": h.item.features.get("path"),
            "method": h.item.features.get("method"), "score": round(h.score, 4),
            "parts": {k2: round(v, 4) for k2, v in (h.parts or {}).items()},
            "contributions": {k2: round(WEIGHTS[k2] * v / TOTAL_WEIGHT, 4) for k2, v in (h.parts or {}).items()},
            "tests": [{"title": t.test.get("title"), "category": t.category, "outcome": t.outcome}
                      for t in h.tests][:4],
        } for h in hits],
    }


# ----------------------------------------------------------------------------------------------- agent runs

def _row_view(row: dict) -> dict:
    """The parts of a result row the page shows (same shape as build.py's test view)."""
    import build  # same directory

    agent = row.get("agent") or {}
    return {
        "id": row["change_id"], "type": row["change_type"], "regression": bool(row["seeded_regression"]),
        "detected": any(v["outcome"] == "CONFIRMED_REGRESSION" for v in row.get("verdicts") or []),
        "rounds": agent.get("rounds", 1), "recovered": agent.get("recovered_by_feedback", 0),
        "round_outcomes": agent.get("round_outcomes") or [],
        "hits": [{"id": h["change_id"], "type": h.get("change_type"), "score": h["score"]}
                 for h in agent.get("memory_hits") or []],
        "trace": agent.get("trace") or [],
        "tests": [build.test_view(v) for v in row.get("verdicts") or []],
        "error": (row.get("generation") or {}).get("error"),
    }


class StreamingAgent(Agent):
    """The Workstream 3 agent, reporting each completed tool step as it happens (behavior is unchanged)."""

    def __init__(self, *args, emit: Callable[[dict], None], **kwargs):
        super().__init__(*args, **kwargs)
        self._emit, self._sent = emit, 0

    def run(self, task):
        self._sent = 0
        return super().run(task)

    def _tool(self, trace, name, fn, summary):
        out = super()._tool(trace, name, fn, summary)
        for entry in trace[self._sent:]:   # includes execution_feedback steps recorded between tool calls
            self._emit({"type": "step", **entry})
        self._sent = len(trace)
        return out


def run_agent(change_id: str, condition: str, mode: str, model: str, emit: Callable[[dict], None],
              cancelled: Callable[[], bool] = lambda: False) -> dict:
    if condition not in CONDITIONS:
        raise ValueError(f"unknown configuration {condition!r}")
    tasks = _tasks()
    index = next((i for i, t in enumerate(tasks) if t.task_id == change_id), None)
    if index is None:
        raise KeyError(change_id)
    use_memory, use_feedback = CONDITIONS[condition]
    if mode == "live":
        model = LIVE_MODEL
    if model not in MODELS:
        raise ValueError(f"unknown model {model!r}")
    cfg = load_config(ROOT / MODELS[model]["config"])

    if mode == "recorded":
        client = ReplayClient(ROOT / MODELS[model]["cassette"], misses="error")
        source = f"recorded {model} responses (offline; tests are executed for real)"
    elif mode == "live":
        if not live_available():
            raise LLMFatalError("OPENAI_API_KEY is not set in .env; live runs are unavailable.")
        cassette = ROOT / "results" / "_scratch" / "dashboard" / f"live-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.jsonl"
        cassette.parent.mkdir(parents=True, exist_ok=True)
        client = RecordingClient(make_client(cfg["model"], cfg["experiment"]["seed"]), cassette)
        source = f"live {cfg['model']['name']} via the OpenAI API"
    else:
        raise ValueError(f"unknown mode {mode!r}")

    acquired = _lock.acquire(timeout=1)
    if not acquired:
        raise RuntimeError("Another agent run is in progress; wait for it to finish.")
    try:
        emit({"type": "start", "change": change_id, "condition": condition, "mode": mode, "model": model,
              "source": source, "memory": use_memory, "feedback": use_feedback})
        memory = None
        if use_memory:
            emit({"type": "phase", "text": "Seeding memory with re-verified reference tests"})
            memory = _seeded_memory()
            stats = memory.stats()
            emit({"type": "phase", "text": f"Memory holds {sum(stats['changes'].values())} changes and "
                                           f"{stats['verified_tests']} verified tests"})
        acfg = AgentConfig.from_dict({**cfg["agent"], "memory_enabled": use_memory, "feedback_enabled": use_feedback,
                                      "store_results": use_memory and cfg["memory"]["online"]})
        gcfg = GenerationConfig(**cfg["generation"])
        warm = Agent(client, gcfg, cfg["model"]["name"], acfg, memory, run_id="dashboard")
        if use_memory and mode == "recorded" and index > 0:
            # Online memory: reproduce what the experiment had stored before this change.
            emit({"type": "phase", "text": f"Restoring online memory: replaying the {index} earlier change(s) of the run"})
            for i, earlier in enumerate(tasks[:index], 1):
                if cancelled():
                    raise Cancelled()
                res = warm.run(earlier)
                emit({"type": "warmup", "done": i, "total": index, "change": earlier.task_id,
                      "stored": res.stored_tests})
        agent = StreamingAgent(client, gcfg, cfg["model"]["name"], acfg, memory, run_id="dashboard", emit=emit)
        emit({"type": "phase", "text": f"Running the agent on {change_id}"})
        res = agent.run(tasks[index])
        view = _row_view(result_row(res))
        view["source"] = source
        misses = getattr(client, "misses", 0)
        if misses:
            view["note"] = (f"{misses} model call(s) had no recorded answer (the live call failed during the "
                            "experiment); they are reproduced as failed calls.")
        emit({"type": "result", "result": view})
        if memory is not None:
            memory.close()
        return view
    finally:
        _lock.release()
