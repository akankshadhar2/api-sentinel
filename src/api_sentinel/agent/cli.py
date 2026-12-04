"""Command-line interface for Workstream 3: retrieval memory, execution feedback and their evaluation.

Usage:
    python -m api_sentinel.agent run CONFIG [--set KEY=VALUE ...]         run all memory/feedback conditions
    python -m api_sentinel.agent impact-memory CONFIG [--set KEY=VALUE]   impact classification with and without memory
    python -m api_sentinel.agent retrieval-eval [--k 3] [--exclusion pair|path]   retrieval quality (no LLM)
    python -m api_sentinel.agent memory-build OUT.sqlite [--handoff-root DIR]     build a persistent memory file
    python -m api_sentinel.agent memory-stats FILE.sqlite                 summarize a memory file
    python -m api_sentinel.agent show RUN_DIR                             print a run's comparison table
    python -m api_sentinel.agent report RUN_DIR                           write results.md, per_change.csv, figure.svg

See docs/AGENT_MEMORY.md for the full tutorial.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from api_sentinel.experiments.config import ConfigError
from api_sentinel.experiments.llm import LLMFatalError
from api_sentinel.experiments.provenance import project_root
from api_sentinel.test_generation.benchmark import load_benchmark

from ..memory.evaluation import evaluate_retrieval
from ..memory.seed import seed_from_benchmark, seed_from_handoff
from ..memory.store import MemoryStore


def _run(args) -> int:
    from .experiment import load_config, run_experiment

    run_experiment(load_config(args.config, args.set))
    return 0


def _impact(args) -> int:
    from .experiment import load_config
    from .impact_memory import run_impact_memory

    run_impact_memory(load_config(args.config, args.set))
    return 0


def _retrieval(args) -> int:
    root = project_root()
    store = MemoryStore(":memory:")
    seed_from_benchmark(store, load_benchmark(root / args.benchmark), with_tests=False)
    result = evaluate_retrieval(store, k=args.k, exclusion=args.exclusion)
    print(json.dumps(result["summary"], indent=2))
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {out}")
    return 0


def _build(args) -> int:
    root = project_root()
    out = Path(args.out)
    if out.exists():
        out.unlink()
    with MemoryStore(out) as store:
        counts = seed_from_benchmark(store, load_benchmark(root / args.benchmark))
        print(f"benchmark: {counts}")
        if args.handoff_root:
            n = sum(seed_from_handoff(store, d) for d in sorted(Path(args.handoff_root).iterdir())
                    if (d / "handoff.json").is_file())
            print(f"ws1 hand-offs: {n} changes")
        print(json.dumps(store.stats(), indent=2))
    return 0


def _stats(args) -> int:
    if not Path(args.file).is_file():
        print(f"{args.file}: not found", file=sys.stderr)
        return 2
    with MemoryStore(args.file) as store:
        print(json.dumps(store.stats(), indent=2))
    return 0


def _show(args) -> int:
    print((Path(args.run_dir) / "comparison.md").read_text(encoding="utf-8"))
    return 0


def _report(args) -> int:
    from .report import build_report

    out = build_report(args.run_dir)
    print(f"wrote {out / 'results.md'}, {out / 'per_change.csv'}, {out / 'figure.svg'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m api_sentinel.agent", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True, metavar="COMMAND")
    for name, fn, text in (
            ("run", _run, "run every memory/feedback condition of an experiment configuration"),
            ("impact-memory", _impact, "Workstream 1 impact classification with and without retrieved precedents")):
        s = sub.add_parser(name, help=text, description=text)
        s.add_argument("config", help="experiment configuration (YAML), e.g. experiments/configs/agent/offline.yaml")
        s.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                       help="override a configuration value, e.g. --set agent.k=5 (repeatable)")
        s.set_defaults(fn=fn)
    s = sub.add_parser("retrieval-eval", help="evaluate retrieval quality leave-one-pair-out (no LLM)",
                       description="Evaluate retrieval quality leave-one-pair-out over the benchmark (no LLM).")
    s.add_argument("--benchmark", default="benchmark/v0.1", help="benchmark directory (default: benchmark/v0.1)")
    s.add_argument("--k", type=int, default=3, help="number of retrieved changes (default: 3)")
    s.add_argument("--exclusion", choices=["pair", "path"], default="pair",
                   help="exclude the query's own pair (default) or, more strictly, its operation path as well")
    s.add_argument("--out", help="also write the full result as JSON to this file")
    s.set_defaults(fn=_retrieval)
    s = sub.add_parser("memory-build", help="build a persistent SQLite memory file",
                       description="Build a persistent SQLite memory from the benchmark and, optionally, "
                                   "Workstream 1 hand-offs.")
    s.add_argument("out", help="output SQLite file (overwritten if it exists)")
    s.add_argument("--benchmark", default="benchmark/v0.1", help="benchmark directory (default: benchmark/v0.1)")
    s.add_argument("--handoff-root", help="directory of Workstream 1 hand-offs to add (one subdirectory per pair)")
    s.set_defaults(fn=_build)
    s = sub.add_parser("memory-stats", help="summarize a memory file", description="Summarize a memory file.")
    s.add_argument("file", help="SQLite memory file")
    s.set_defaults(fn=_stats)
    s = sub.add_parser("show", help="print a run's comparison table", description="Print a run's comparison table.")
    s.add_argument("run_dir", help="run directory under results/agent/")
    s.set_defaults(fn=_show)
    s = sub.add_parser("report", help="write the results report of a run",
                       description="Write results.md, per_change.csv and figure.svg into RUN_DIR/report/.")
    s.add_argument("run_dir", help="run directory under results/agent/")
    s.set_defaults(fn=_report)
    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except (ConfigError, LLMFatalError, FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
