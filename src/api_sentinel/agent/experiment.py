"""Memory-enabled vs memory-disabled (and feedback on/off) experiments for Workstream 3.

    python -m api_sentinel.agent run experiments/configs/agent/<config>.yaml [--set key=value ...]

One run executes every configured condition on the same tasks with the same LLM settings:

    baseline         Workstream 2 as is: no memory, no execution feedback
    feedback         + execution feedback (V1 observations only), at most agent.max_feedback_rounds extra rounds
    memory           + retrieved verified tests of similar changes from OTHER spec pairs
    memory_feedback  both

Leave-one-pair-out: the memory is seeded with the whole benchmark, but retrieval never returns the query's own spec
pair (memory.retrieval). With memory.online, tests the agent verifies are added as it goes (deterministic task
order), still never retrievable by their own pair.

    results/agent/<name>-<UTC>-<hash>/
        config.yaml  metadata.json  comparison.md  comparison.csv
        <condition>/changes.jsonl    one row per change (benchmark) or per spec pair (handoff), Workstream 2 format
        <condition>/metrics.json     Workstream 2 metrics + Workstream 3 metrics
        <condition>/error_analysis.csv
        <condition>/memory.sqlite    the memory after the run (memory conditions)
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

import yaml

from api_sentinel.experiments.compare import mcnemar_exact
from api_sentinel.experiments.config import (
    MODEL_DEFAULTS,
    ConfigError,
    apply_overrides,
    config_hash,
    deep_merge,
    find_secret_keys,
)
from api_sentinel.experiments.llm import make_client
from api_sentinel.experiments.prompts import load_prompt
from api_sentinel.experiments.provenance import (
    environment_info,
    git_info,
    iso,
    load_dotenv,
    project_root,
    redact,
    sha256_file,
    utc_now,
)
from api_sentinel.test_generation.benchmark import check_specs, load_benchmark
from api_sentinel.test_generation.evaluation import compute_metrics, write_error_analysis
from api_sentinel.test_generation.generator import GenerationConfig
from api_sentinel.test_generation.runner import benchmark_hash, load_impacts

from ..memory.seed import seed_from_benchmark
from ..memory.store import MemoryStore
from .clients import RecordingClient, ReplayClient
from .tasks import benchmark_tasks, handoff_tasks
from .workflow import AGENT_VERSION, Agent, AgentConfig, result_row

DEFAULT_CONDITIONS = [
    {"name": "baseline", "memory": False, "feedback": False},
    {"name": "feedback", "memory": False, "feedback": True},
    {"name": "memory", "memory": True, "feedback": False},
    {"name": "memory_feedback", "memory": True, "feedback": True},
]

DEFAULTS: dict[str, Any] = {
    "experiment": {"name": None, "description": "", "seed": 0},
    "mode": "benchmark",                      # benchmark | handoff
    "benchmark": {"path": "benchmark/v0.1", "cases": None},
    "handoff": {"root": None, "use_impacts": True},
    "model": None,
    "generation": {},
    "impact": {"source": "none", "path": None},   # benchmark mode only (handoff mode uses the hand-off's impacts)
    "agent": {},
    "memory": {"seed": "benchmark-reference", "online": True},
    "conditions": DEFAULT_CONDITIONS,
    "llm": {"record_cassette": None, "replay_cassette": None, "replay_misses": "fatal"},
    "output": {"results_dir": "results/agent"},
}
MODES = ("benchmark", "handoff")
SEEDS = ("benchmark-reference", "none")


def resolve_config(raw: dict) -> dict:
    if find_secret_keys(raw):
        raise ConfigError(f"Config contains credential-like keys {find_secret_keys(raw)}; use .env instead.")
    cfg = deep_merge(DEFAULTS, raw)
    if not cfg["experiment"]["name"]:
        raise ConfigError("experiment.name is required")
    if cfg["mode"] not in MODES:
        raise ConfigError(f"mode must be one of {MODES}")
    if cfg["mode"] == "handoff" and not cfg["handoff"]["root"]:
        raise ConfigError("mode=handoff requires handoff.root")
    if cfg["model"] is None:
        raise ConfigError("a model section is required (provider: fake for offline runs)")
    cfg["model"] = deep_merge(MODEL_DEFAULTS, cfg["model"])
    cfg["generation"] = GenerationConfig.from_dict(cfg["generation"]).__dict__
    AgentConfig.from_dict(cfg["agent"])
    if cfg["memory"]["seed"] not in SEEDS:
        raise ConfigError(f"memory.seed must be one of {SEEDS}")
    names = [c["name"] for c in cfg["conditions"]]
    if len(names) != len(set(names)) or not names:
        raise ConfigError("conditions need unique names")
    for c in cfg["conditions"]:
        if set(c) - {"name", "memory", "feedback"} or not isinstance(c.get("memory"), bool) \
                or not isinstance(c.get("feedback"), bool):
            raise ConfigError(f"condition {c} must have exactly name, memory (bool), feedback (bool)")
    if cfg["llm"]["record_cassette"] and cfg["llm"]["replay_cassette"]:
        raise ConfigError("record_cassette and replay_cassette are mutually exclusive")
    if cfg["llm"]["replay_misses"] not in ("fatal", "error"):
        raise ConfigError("llm.replay_misses must be 'fatal' or 'error'")
    return cfg


def load_config(path: str | Path, overrides: Iterable[str] = ()) -> dict:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return resolve_config(apply_overrides(raw, overrides))


def build_client(cfg: dict, root: Path) -> Any:
    llm = cfg["llm"]
    if llm["replay_cassette"]:
        return ReplayClient(root / llm["replay_cassette"], misses=llm["replay_misses"])
    client = make_client(cfg["model"], cfg["experiment"]["seed"])
    if llm["record_cassette"]:
        client = RecordingClient(client, root / llm["record_cassette"])
    return client


# =========================================================================== metrics

def ws3_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    agents = [a for r in rows for a in (r["agent"] if isinstance(r["agent"], list) else [r["agent"]])]
    n = len(agents)
    hits = [a["memory_hits"] for a in agents]
    scores = [h[0]["score"] for h in hits if h]
    rate = lambda x: round(x / n, 4) if n else None  # noqa: E731
    return {
        "tasks": n,
        "feedback_triggered_rate": rate(sum(a["feedback_rounds"] > 0 for a in agents)),
        "tests_recovered_by_feedback": sum(a["recovered_by_feedback"] for a in agents),
        "mean_rounds": round(sum(a["rounds"] for a in agents) / n, 4) if n else None,
        "memory_hit_rate": rate(sum(bool(h) for h in hits)),
        "mean_memory_hits": round(sum(len(h) for h in hits) / n, 4) if n else None,
        "mean_top_similarity": round(sum(scores) / len(scores), 4) if scores else None,
        "same_type_top_hit_rate": (round(sum(1 for a in agents if a["memory_hits"] and a["memory_hits"][0][
            "change_type"] == a.get("change_type")) / len(scores), 4) if scores else None),
        "mean_context_chars": round(sum(sum(a["context_chars"]) for a in agents) / n, 1) if n else None,
        "verified_tests_stored": sum(a["stored_tests"] for a in agents),
    }


def _pair_rows(rows: list[dict[str, Any]], pair_seeded: dict[str, bool]) -> list[dict[str, Any]]:
    """Handoff mode: merge the rows of each spec pair into one row (pair-level detection)."""
    out = []
    for pair, seeded in sorted(pair_seeded.items()):
        mine = [r for r in rows if r["case_id"] == pair]
        gens = [r["generation"] for r in mine if r["generation"] is not None]
        generation = None
        if gens:
            p = [g["provenance"] for g in gens]
            generation = {
                "provenance": {**p[0], "attempts": sum(x["attempts"] for x in p),
                               "input_tokens": sum(x.get("input_tokens") or 0 for x in p),
                               "output_tokens": sum(x.get("output_tokens") or 0 for x in p),
                               "latency_ms": sum(x["latency_ms"] for x in p)},
                "error": next((g["error"] for g in gens if g["error"]), None),
                "rendered_prompt_sha256": gens[0]["rendered_prompt_sha256"],
                "candidates": [c for g in gens for c in g["candidates"]],
            }
        out.append({"case_id": pair, "change_id": pair, "change_type": ",".join(r["change_type"] for r in mine),
                    "gold_label": None, "seeded_regression": seeded, "generation": generation,
                    "verdicts": [v for r in mine for v in r["verdicts"]],
                    "agent": [r["agent"] for r in mine],
                    "ws1_changes": len(mine)})
    return out


COMPARE_KEYS = [
    ("recall", "detection recall"), ("precision", "detection precision"), ("f1", "detection F1"),
    ("false_positive_rate", "false-positive rate"), ("first_attempt_valid_rate", "first-answer validity"),
    ("valid_rate", "validity after repair"), ("inconclusive_rate", "inconclusive (wrong about V1)"),
    ("conclusive_rate", "conclusive tests / generated"), ("change_coverage", "coverage (>=1 conclusive test)"),
    ("compatibility_test_coverage", "compatibility-test coverage"),
]


def _get(metrics: dict, key: str) -> Any:
    for group in (metrics, *[v for v in metrics.values() if isinstance(v, dict)]):
        if key in group:
            return group[key]
    return None


def _per_unit(rows: list[dict]) -> dict[str, dict[str, bool]]:
    out = {}
    for r in rows:
        detected = any(v["outcome"] == "CONFIRMED_REGRESSION" for v in r["verdicts"])
        covered = any(v["outcome"] in ("COMPATIBLE", "BEHAVIOR_CHANGED", "CONFIRMED_REGRESSION") for v in r["verdicts"])
        out[r["change_id"]] = {"correct": detected == bool(r["seeded_regression"]), "covered": covered}
    return out


def comparison(results: dict[str, dict], baseline: str) -> tuple[str, list[dict]]:
    names = list(results)
    table = []
    for key, label in COMPARE_KEYS:
        table.append({"metric": label, **{n: _get(results[n]["metrics"], key) for n in names}})
    for key in ("tests_recovered_by_feedback", "memory_hit_rate", "mean_top_similarity", "same_type_top_hit_rate"):
        table.append({"metric": key, **{n: results[n]["metrics"]["agent"].get(key) for n in names}})
    for key in ("llm_calls", "input_tokens", "output_tokens"):
        table.append({"metric": key, **{n: _get(results[n]["metrics"], key) for n in names}})
    fmt = lambda v: "-" if v is None else (f"{v:.3f}" if isinstance(v, float) else str(v))  # noqa: E731
    lines = ["| metric | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    lines += ["| " + row["metric"] + " | " + " | ".join(fmt(row[n]) for n in names) + " |" for row in table]
    tests = ["", f"Paired exact McNemar tests against `{baseline}` (units: "
             f"{'spec pairs' if results[baseline].get('unit') == 'pair' else 'changes'}):", "",
             "| condition | outcome | better | worse | p |", "|---|---|---|---|---|"]
    base_units = _per_unit(results[baseline]["rows"])
    for n in names:
        if n == baseline:
            continue
        units = _per_unit(results[n]["rows"])
        for what in ("correct", "covered"):
            better = sum(1 for u in units if units[u][what] and not base_units.get(u, {}).get(what, False))
            worse = sum(1 for u in units if not units[u][what] and base_units.get(u, {}).get(what, False))
            label = "detection correct" if what == "correct" else "covered"
            tests.append(f"| {n} | {label} | {better} | {worse} | {mcnemar_exact(better, worse):.3f} |")
    return "\n".join(lines + tests) + "\n", table


# =========================================================================== run

def run_experiment(cfg: dict, root: Optional[Path] = None, client: Any = None,
                   log: Callable[[str], None] = print) -> Path:
    root = root or project_root()
    load_dotenv(root)
    bench_root = root / cfg["benchmark"]["path"]
    cases = load_benchmark(bench_root, cfg["benchmark"]["cases"])
    stale = check_specs(cases)
    if stale:
        raise ConfigError("Benchmark specs do not match their apps: " + "; ".join(stale))

    pair_seeded: Optional[dict[str, bool]] = None
    if cfg["mode"] == "handoff":
        tasks, pair_seeded = handoff_tasks(root / cfg["handoff"]["root"], cases,
                                           use_impacts=cfg["handoff"]["use_impacts"])
        impacts_info = {"source": "handoff", "root": cfg["handoff"]["root"], "used": cfg["handoff"]["use_impacts"]}
    else:
        impacts = load_impacts(cfg["impact"]["path"]) if cfg["impact"]["source"] == "file" else {}
        tasks = benchmark_tasks(cases, impacts)
        impacts_info = {"source": cfg["impact"]["source"], "loaded": len(impacts),
                        "sha256": sha256_file(root / cfg["impact"]["path"]) if impacts else None}

    client = client or build_client(cfg, root)
    gcfg = GenerationConfig(**cfg["generation"])
    started = utc_now()
    digest = config_hash(cfg)
    run_dir = (root / cfg["output"]["results_dir"]
               / f"{cfg['experiment']['name']}-{started.strftime('%Y%m%dT%H%M%SZ')}-{digest[:8]}")
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "config.yaml").write_text(redact(yaml.safe_dump(cfg, sort_keys=False)), encoding="utf-8")

    results: dict[str, dict] = {}
    for cond in cfg["conditions"]:
        name = cond["name"]
        log(f"== condition {name} (memory={cond['memory']}, feedback={cond['feedback']})")
        acfg = AgentConfig.from_dict({**cfg["agent"], "memory_enabled": cond["memory"],
                                      "feedback_enabled": cond["feedback"],
                                      "store_results": cond["memory"] and cfg["memory"]["online"]})
        memory = None
        seed_counts = None
        if cond["memory"]:
            memory = MemoryStore(":memory:")
            if cfg["memory"]["seed"] == "benchmark-reference":
                # Always the whole benchmark, even when benchmark.cases selects a subset to run: memory holds every
                # reviewed case, and retrieval excludes the query's own pair (leave-one-pair-out).
                seed_counts = seed_from_benchmark(memory, load_benchmark(bench_root), log=log)
        agent = Agent(client, gcfg, cfg["model"]["name"], acfg, memory, run_id=f"{run_dir.name}/{name}", log=log)
        rows = []
        for i, task in enumerate(tasks, 1):
            res = agent.run(task)
            row = result_row(res)
            rows.append(row)
            log(f"[{i:>3}/{len(tasks)}] {task.task_id}: {', '.join(res.outcomes()) or 'no tests'}"
                f" (rounds={len(res.rounds)}, hits={len(res.hits)})")
        unit = "change"
        if pair_seeded is not None:
            rows = _pair_rows(rows, pair_seeded)
            unit = "pair"
        cdir = run_dir / name
        cdir.mkdir()
        with open(cdir / "changes.jsonl", "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(redact(json.dumps(row, sort_keys=True)) + "\n")
        metrics = compute_metrics(rows)
        metrics["agent"] = ws3_metrics(rows)
        metrics["unit"] = unit
        (cdir / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
        write_error_analysis(rows, cdir / "error_analysis.csv")
        mem_info = None
        if memory is not None:
            memory.dump(cdir / "memory.sqlite")
            mem_info = {"seed": seed_counts, "final": memory.stats()}
            memory.close()
        results[name] = {"rows": rows, "metrics": metrics, "memory": mem_info, "unit": unit,
                         "condition": cond}

    baseline = cfg["conditions"][0]["name"]
    md, table = comparison(results, baseline)
    header = (f"# {cfg['experiment']['name']}\n\n{cfg['experiment'].get('description', '')}\n\n"
              f"Mode: `{cfg['mode']}`; model `{cfg['model']['provider']}/{cfg['model']['name']}`; "
              f"{len(tasks)} tasks; unit of evaluation: {results[baseline]['unit']}.\n\n")
    if cfg["model"]["provider"] == "fake" and not cfg["llm"]["replay_cassette"]:
        header += "> **Offline plumbing run with the fake LLM: these numbers are NOT results.**\n\n"
    (run_dir / "comparison.md").write_text(header + md, encoding="utf-8")
    with open(run_dir / "comparison.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["metric", *results])
        w.writeheader()
        w.writerows(table)

    prompt = load_prompt(gcfg.prompt_template, gcfg.prompt_version)
    metadata = {
        "run_id": run_dir.name, "agent_version": AGENT_VERSION,
        "started_at": iso(started), "finished_at": iso(utc_now()), "config_sha256": digest,
        "git": git_info(root, cfg["output"]["results_dir"]), "environment": environment_info(),
        "benchmark": {"path": cfg["benchmark"]["path"], "sha256": benchmark_hash(bench_root),
                      "n_cases": len(cases), "n_tasks": len(tasks)},
        "prompt": {"template": f"{prompt.name}/{prompt.version}", "sha256": prompt.sha256},
        "model": {k: cfg["model"][k] for k in ("provider", "name", "temperature", "max_tokens")},
        "impacts": impacts_info,
        "llm": {"replayed": bool(cfg["llm"]["replay_cassette"]), "recorded_to": cfg["llm"]["record_cassette"],
                "replay_misses": getattr(client, "misses", None)},
        "conditions": {n: {"condition": r["condition"], "memory": r["memory"]} for n, r in results.items()},
    }
    (run_dir / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    log(f"wrote {run_dir}")
    return run_dir
