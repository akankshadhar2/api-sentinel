"""Command line for Workstream 2.

    python -m api_sentinel.test_generation export-specs        re-export benchmark specs from the apps
    python -m api_sentinel.test_generation check-benchmark     specs fresh, change records match the specs,
                                                               reference tests validate and give their expected outcomes
    python -m api_sentinel.test_generation export-records [--out data/synthetic/v0.1]
                                                               benchmark as Workstream 1 analysis records (unlabeled)
    python -m api_sentinel.test_generation run CONFIG [--set k=v ...]
    python -m api_sentinel.test_generation show RUN_DIR [RUN_DIR ...]   metrics side by side
    python -m api_sentinel.test_generation demo CASE_ID [--config CONFIG] [--set k=v ...]
    python -m api_sentinel.test_generation import-handoff WS1_RUN_DIR --out FILE.jsonl
                                                               re-key Workstream 1 `analyze` hand-offs to benchmark ids
    python -m api_sentinel.test_generation impacts CONFIG --out FILE.jsonl   Workstream 1 impact reasoner on the
                                                               benchmark (input for the spec+impact condition)
    python -m api_sentinel.test_generation suite [--run RUN_DIR] [--cases a,b] [-- pytest args]
                                                               structured tests as a pytest regression suite
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from api_sentinel.experiments.config import ConfigError
from api_sentinel.experiments.llm import LLMFatalError, make_client
from api_sentinel.experiments.provenance import load_dotenv, project_root

from .benchmark import DEFAULT_BENCHMARK, check_specs, export_specs, load_benchmark, load_case
from .comparator import verdict_summary
from .generator import GenerationConfig, TestGenerator, change_view
from .pipeline import run_change, verify_on_case
from .runner import load_config, run_benchmark
from .validator import validate


def _export(args) -> int:
    for p in export_specs(load_benchmark(args.benchmark)):
        print(p)
    return 0


def _check(args) -> int:
    from .crosscheck import cross_check

    cases = load_benchmark(args.benchmark)
    problems = list(check_specs(cases))
    for case in cases:
        problems.extend(f"record/spec mismatch: {p}" for p in cross_check(case))
    n = 0
    for case in cases:
        spec = case.load_spec("v1")
        for ref in case.reference_tests():
            n += 1
            report = validate(ref.test, spec, case.change(ref.test.change_id).record)
            if report.errors:
                problems.append(f"{ref.test.test_id}: invalid: {report.errors}")
                continue
            verdict = verify_on_case(ref.test, case)
            if verdict.outcome != ref.expected_outcome:
                problems.append(f"{ref.test.test_id}: expected {ref.expected_outcome.value}, "
                                f"got {verdict.outcome.value}\n{verdict_summary(verdict)}")
    n_changes = sum(len(c.changes) for c in cases)
    n_seeded = sum(ch.seeded_regression for c in cases for ch in c.changes)
    print(f"{len(cases)} cases, {n_changes} changes ({n_seeded} seeded regressions), {n} reference tests")
    for p in problems:
        print("PROBLEM:", p)
    print("OK" if not problems else f"{len(problems)} problem(s)")
    return 0 if not problems else 1


def _run(args) -> int:
    cfg = load_config(args.config, args.set)
    run_dir = run_benchmark(cfg)
    metrics = json.loads((run_dir / "metrics.json").read_text())
    print(f"\nResults: {run_dir}")
    _print_metrics({run_dir.name: metrics})
    return 0


def _flatten(d: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flatten(v, key + "."))
        elif not isinstance(v, list):
            out[key] = v
    return out


def _print_metrics(runs: dict[str, dict]) -> None:
    flat = {name: _flatten(m) for name, m in runs.items()}
    keys = list(dict.fromkeys(k for f in flat.values() for k in f))
    width = max(len(k) for k in keys)
    names = list(flat)
    print(" " * width + "  " + "  ".join(n[:28].ljust(28) for n in names))
    for k in keys:
        print(k.ljust(width) + "  " + "  ".join(str(flat[n].get(k, "")).ljust(28) for n in names))
    for name, m in runs.items():
        rd = m.get("regression_detection", {})
        if rd.get("missed_regressions") or rd.get("false_alarms"):
            print(f"\n{name}\n  missed: {rd['missed_regressions']}\n  false alarms: {rd['false_alarms']}")


def _show(args) -> int:
    _print_metrics({Path(d).name: json.loads((Path(d) / "metrics.json").read_text()) for d in args.run_dirs})
    return 0


def _export_records(args) -> int:
    """Export the benchmark as Workstream 1 analysis records (unlabeled) + provisional labels."""
    from .impact_adapter import export_records
    from .runner import benchmark_hash

    root = project_root()
    bench = Path(args.benchmark)
    manifest = export_records(load_benchmark(bench), Path(args.out), root=root,
                              benchmark_sha256=benchmark_hash(bench))
    print(f"{manifest['n_records']} records written to {args.out}")
    if manifest["manual_spec_lookup_required"]:
        print("Workstream 1's resolver could not locate the element for:",
              ", ".join(manifest["manual_spec_lookup_required"]))
    return 0


def _import_handoff(args) -> int:
    """Re-key Workstream 1 `analyze` hand-offs to benchmark change ids (input for the spec_impact condition)."""
    from .handoff import import_handoffs, write_import

    rows, report = import_handoffs(Path(args.source), load_benchmark(args.benchmark))
    report_path = write_import(rows, report, Path(args.out))
    c = report["counts"]
    print(f"{report['handoffs']} hand-off(s): {c['matched_with_impact']} benchmark changes with an impact, "
          f"{c['missing_impact']} matched without impact, {c['unmatched_benchmark']} unmatched, "
          f"{c['extra_findings']} extra findings, {c['ambiguous']} ambiguous, {c['unknown_pairs']} unknown pairs")
    for m in report["missing_impact"]:
        print(f"  no impact: {m['change_id']} ({m['status']}): {str(m['error'])[:120]}")
    for cid in report["unmatched_benchmark"]:
        print(f"  unmatched: {cid}")
    print(f"Impacts: {args.out}\nReport:  {report_path}")
    return 0 if not (report["ambiguous"] or report["unknown_pairs"]) else 1


def _impacts(args) -> int:
    """Run Workstream 1's impact reasoner on the benchmark (input for the spec+impact condition)."""
    from .impact_adapter import generate_impacts

    load_dotenv(project_root())
    cfg = load_config(args.config, args.set)
    rows = generate_impacts(load_benchmark(args.benchmark), cfg["model"], Path(args.out),
                            seed=cfg["experiment"]["seed"], prompt_version=args.prompt_version)
    ok = sum(r["impact"] is not None for r in rows)
    print(f"{ok}/{len(rows)} impact assessments written to {args.out}")
    return 0 if ok == len(rows) else 1


def _suite(args) -> int:
    """Run structured tests as a pytest regression suite (regressions show up as pytest failures)."""
    import os

    import pytest

    # The suite module reads these at import time, so set them first and do not import it here.
    os.environ["SENTINEL_BENCHMARK"] = args.benchmark
    if args.run:
        os.environ["SENTINEL_RUN_DIR"] = args.run
    if args.cases:
        os.environ["SENTINEL_CASES"] = args.cases
    suite = Path(__file__).with_name("regression_suite.py")
    return int(pytest.main([str(suite), "-p", "no:cacheprovider", "-rfs", "-q", *args.pytest_args]))


def _demo(args) -> int:
    """Run one case end to end and print every step (for the demo)."""
    root = project_root()
    load_dotenv(root)
    case = load_case(Path(args.benchmark) / "cases" / args.case_id)
    if args.config:
        cfg = load_config(args.config, args.set)
        gen_cfg, model_cfg, seed = GenerationConfig(**cfg["generation"]), cfg["model"], cfg["experiment"]["seed"]
    else:
        gen_cfg, seed = GenerationConfig(), 0
        model_cfg = {"provider": "fake", "name": "offline-demo"}
    generator = TestGenerator(make_client(model_cfg, seed), gen_cfg, model_cfg["name"])
    for bc in case.changes:
        print(f"== {case.spec.title}  [{bc.record.change_id}]")
        print(json.dumps(change_view(bc.record), indent=2))
        print(f"gold label: {getattr(bc.record.gold_label, 'value', bc.record.gold_label)}   "
              f"seeded regression: {bc.seeded_regression}\n")
        run = run_change(case, bc.record.change_id, generator)
        gen = run.generation
        print(f"-- generation: {gen.provenance.attempts} LLM call(s), {gen.provenance.latency_ms:.0f} ms"
              + (f", error: {gen.error}" if gen.error else ""))
        for c in gen.candidates:
            status = "valid" if c.valid else "INVALID: " + "; ".join(c.errors)[:200]
            title = c.test.title if c.test else "(undecodable)"
            where = f"test {c.index + 1}" if c.index >= 0 else "whole answer"
            print(f"   attempt {c.attempt} {where}: [{c.test.category.value if c.test else '?'}] "
                  f"{title} -> {status}")
        print("\n-- execution against V1 and V2")
        for r in run.results:
            print(verdict_summary(r.verdict))
        print()
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m api_sentinel.test_generation")
    p.add_argument("--benchmark", default=str(DEFAULT_BENCHMARK))
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("export-specs").set_defaults(fn=_export)
    sub.add_parser("check-benchmark").set_defaults(fn=_check)
    r = sub.add_parser("run")
    r.add_argument("config")
    r.add_argument("--set", action="append", default=[])
    r.set_defaults(fn=_run)
    s = sub.add_parser("show")
    s.add_argument("run_dirs", nargs="+")
    s.set_defaults(fn=_show)
    e = sub.add_parser("export-records")
    e.add_argument("--out", default="data/synthetic/v0.1")
    e.set_defaults(fn=_export_records)
    h = sub.add_parser("import-handoff")
    h.add_argument("source", help="a Workstream 1 analyze output dir, or a dir of them (one per case)")
    h.add_argument("--out", required=True, help="impacts JSONL to write (impact.source: file)")
    h.set_defaults(fn=_import_handoff)
    i = sub.add_parser("impacts")
    i.add_argument("config", help="a test_generation config; its model section is used")
    i.add_argument("--out", required=True)
    i.add_argument("--prompt-version", default="v2")
    i.add_argument("--set", action="append", default=[])
    i.set_defaults(fn=_impacts)
    su = sub.add_parser("suite")
    su.add_argument("--run", help="results/<run> directory with generated tests (default: reference tests)")
    su.add_argument("--cases", help="comma-separated case ids")
    su.add_argument("pytest_args", nargs="*")
    su.set_defaults(fn=_suite)
    d = sub.add_parser("demo")
    d.add_argument("case_id")
    d.add_argument("--config")
    d.add_argument("--set", action="append", default=[])
    d.set_defaults(fn=_demo)
    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except (ConfigError, LLMFatalError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
