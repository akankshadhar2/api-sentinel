"""Benchmark runs for Workstream 2: generate (or take reference) tests for every benchmark change, verify them,
and write results with full provenance.

    results/<output.results_dir>/<name>-<UTC timestamp>-<config hash>/
        config.yaml        resolved config (all defaults)
        metadata.json      git commit/dirty state, environment, prompt + example hashes, benchmark hash, timing
        changes.jsonl      one row per change: gold info, generation attempts, every test and its verdict
        metrics.json       evaluation.compute_metrics
        error_analysis.csv one line per change

Methods:
    llm        LLM-generated tests (generation.* settings choose the context strategy)
    reference  the benchmark's hand-written reference tests (human baseline / harness check)
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

import yaml

from api_sentinel.experiments.config import (
    MODEL_DEFAULTS,
    ConfigError,
    apply_overrides,
    config_hash,
    deep_merge,
    find_secret_keys,
)
from api_sentinel.experiments.llm import make_client
from api_sentinel.experiments.prompts import PROMPTS_DIR, load_prompt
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

from .benchmark import load_benchmark, check_specs
from .evaluation import compute_metrics, write_error_analysis
from .generator import GenerationConfig, TestGenerator
from .pipeline import ChangeRun, run_change, run_reference

DEFAULTS: dict[str, Any] = {
    "experiment": {"name": None, "description": "", "seed": 0},
    "benchmark": {"path": "benchmark/v0.1", "cases": None},
    "method": {"type": "llm"},
    "model": None,
    "generation": {},
    # impact.source: none | file. A file is JSONL with {"change_id": ..., "impact": {<impact_reasoning/v2 output>}}.
    "impact": {"source": "none", "path": None},
    "output": {"results_dir": "results/test_generation"},
}
METHODS = {"llm", "reference"}


def resolve_config(raw: dict) -> dict:
    if find_secret_keys(raw):
        raise ConfigError(f"Config contains credential-like keys {find_secret_keys(raw)}; use .env instead.")
    cfg = deep_merge(DEFAULTS, raw)
    if not cfg["experiment"]["name"]:
        raise ConfigError("experiment.name is required")
    if cfg["method"]["type"] not in METHODS:
        raise ConfigError(f"method.type must be one of {sorted(METHODS)}")
    if cfg["method"]["type"] == "llm":
        if cfg["model"] is None:
            raise ConfigError("method.type=llm requires a model section")
        cfg["model"] = deep_merge(MODEL_DEFAULTS, cfg["model"])
        cfg["generation"] = GenerationConfig.from_dict(cfg["generation"]).__dict__
    if cfg["impact"]["source"] not in ("none", "file"):
        raise ConfigError("impact.source must be 'none' or 'file'")
    if cfg["impact"]["source"] == "file" and not cfg["impact"]["path"]:
        raise ConfigError("impact.source=file requires impact.path")
    return cfg


def load_config(path: str | Path, overrides: Iterable[str] = ()) -> dict:
    raw = yaml.safe_load(Path(path).read_text()) or {}
    return resolve_config(apply_overrides(raw, overrides))


def benchmark_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted((root / "cases").rglob("*")):
        if p.is_file() and p.suffix in (".py", ".yaml", ".json") and "__pycache__" not in p.parts:
            h.update(p.relative_to(root).as_posix().encode())
            h.update(sha256_file(p).encode())
    return h.hexdigest()


def load_impacts(path: Optional[str]) -> dict[str, Optional[dict]]:
    if not path:
        return {}
    out = {}
    for line in Path(path).read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            if "impact" in row:
                impact = row["impact"]
            else:
                details = row["details"] or {}
                impact = details.get("structured_output")
                if impact is None and not row.get("error"):
                    raise ValueError(f"Missing structured impact for {row['change_id']} in {path}")
            out[row["change_id"]] = impact
    return out


def _row(run: ChangeRun, case) -> dict[str, Any]:
    bc = case.change(run.change.change_id)
    gen = run.generation
    return {
        "case_id": run.case_id,
        "change_id": run.change.change_id,
        "change_type": getattr(run.change.change_type, "value", run.change.change_type),
        "gold_label": getattr(bc.record.gold_label, "value", bc.record.gold_label),
        "seeded_regression": bc.seeded_regression,
        "generation": None if gen is None else {
            "provenance": gen.provenance.model_dump(mode="json"),
            "error": gen.error,
            "rendered_prompt_sha256": gen.rendered_prompt_sha256,
            "candidates": [c.to_dict() for c in gen.candidates],
        },
        "verdicts": [r.to_dict() for r in run.results],
    }


def run_benchmark(cfg: dict, root: Optional[Path] = None, client: Any = None,
                  log: Callable[[str], None] = print) -> Path:
    """Run one configured condition over the benchmark. ``client`` overrides the configured LLM (tests)."""
    root = root or project_root()
    load_dotenv(root)
    bench_root = root / cfg["benchmark"]["path"]
    cases = load_benchmark(bench_root, cfg["benchmark"]["cases"])
    stale = check_specs(cases)
    if stale:
        raise ConfigError("Benchmark specs do not match their apps: " + "; ".join(stale))

    method = cfg["method"]["type"]
    generator = None
    prompt_info: dict[str, Any] = {}
    if method == "llm":
        gcfg = GenerationConfig(**cfg["generation"])
        client = client or make_client(cfg["model"], cfg["experiment"]["seed"])
        generator = TestGenerator(client, gcfg, cfg["model"]["name"])
        prompt = load_prompt(gcfg.prompt_template, gcfg.prompt_version)
        example = PROMPTS_DIR / gcfg.prompt_template / "examples" / f"{gcfg.prompt_version}.json"
        prompt_info = {"template": f"{prompt.name}/{prompt.version}", "sha256": prompt.sha256,
                       "example_sha256": sha256_file(example) if gcfg.few_shot else None}
    impacts = load_impacts(cfg["impact"]["path"]) if cfg["impact"]["source"] == "file" else {}

    started = utc_now()
    digest = config_hash(cfg)
    run_dir = (root / cfg["output"]["results_dir"]
               / f"{cfg['experiment']['name']}-{started.strftime('%Y%m%dT%H%M%SZ')}-{digest[:8]}")
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "config.yaml").write_text(redact(yaml.safe_dump(cfg, sort_keys=False)))

    rows = []
    for case in cases:
        for bc in case.changes:
            cid = bc.record.change_id
            if method == "llm":
                run = run_change(case, cid, generator, impacts.get(cid))
            else:
                run = run_reference(case, cid)
            row = _row(run, case)
            rows.append(row)
            outcomes = ", ".join(v["outcome"] for v in row["verdicts"]) or "no tests"
            log(f"[{len(rows):>3}] {cid}: {outcomes}")

    with open(run_dir / "changes.jsonl", "w") as fh:
        for row in rows:
            fh.write(redact(json.dumps(row, sort_keys=True)) + "\n")
    metrics = compute_metrics(rows)
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
    write_error_analysis(rows, run_dir / "error_analysis.csv")
    env = environment_info()
    env["packages"].update({p: _version(p) for p in ("fastapi", "httpx", "jsonschema", "pydantic")})
    metadata = {
        "run_id": run_dir.name,
        "started_at": iso(started),
        "finished_at": iso(utc_now()),
        "config_sha256": digest,
        "git": git_info(root, cfg["output"]["results_dir"]),
        "environment": env,
        "benchmark": {"path": cfg["benchmark"]["path"], "sha256": benchmark_hash(bench_root),
                      "n_cases": len(cases), "n_changes": len(rows)},
        "prompt": prompt_info,
        "impacts_loaded": len(impacts),
        "impacts_sha256": sha256_file(Path(cfg["impact"]["path"])) if impacts else None,
    }
    (run_dir / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    return run_dir


def _version(name: str) -> Optional[str]:
    from importlib import metadata

    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None
