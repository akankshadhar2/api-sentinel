"""API Sentinel demo: one spec pair through the whole system, step by step.

    python demo/app.py --list
    python demo/app.py users-email-removed                          # offline (recorded run if present, else fake LLM)
    python demo/app.py users-email-removed --provider openai        # live gpt-4.1 (PAID, needs OPENAI_API_KEY in .env)
    python demo/app.py users-email-removed --no-memory --no-feedback   # Workstream 2 alone, for comparison

What happens:
  1. Workstream 1 hand-off: the changes Workstream 1 detected between V1 and V2, its rules/LLM labels and the LLM
     impact assessment (committed final-evaluation run, so this step costs nothing).
  2. Memory: the agent retrieves verified tests of similar changes from OTHER APIs (SQLite).
  3. Workstream 2 generation + validation, then execution of each test on the V1 and V2 mock services.
  4. Execution feedback: tests that were wrong about V1 are sent back to the LLM with V1's actual response.
  5. Verdict per change, a Markdown report, the tool trace and the memory file in results/_scratch/demo/.

The demo uses the shared implementation in src/ (api_sentinel.agent, .memory, .test_generation, .analysis).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from api_sentinel.agent import Agent, AgentConfig, benchmark_tasks, handoff_tasks, result_row  # noqa: E402
from api_sentinel.agent.clients import RecordingClient, ReplayClient  # noqa: E402
from api_sentinel.experiments.config import MODEL_DEFAULTS, deep_merge  # noqa: E402
from api_sentinel.experiments.llm import LLMFatalError, make_client  # noqa: E402
from api_sentinel.experiments.provenance import load_dotenv  # noqa: E402
from api_sentinel.memory import MemoryStore, seed_from_benchmark  # noqa: E402
from api_sentinel.test_generation.benchmark import load_benchmark  # noqa: E402
from api_sentinel.test_generation.generator import GenerationConfig  # noqa: E402

BENCHMARK = ROOT / "benchmark" / "v0.1"
HANDOFF_ROOT = (ROOT / "results" / "final_annotation_free" / "annotation-free-eval-20261128T2000Z" / "runs"
                / "synthetic-e2e-analyze-v3-20261128T195708Z")
DEMO_CASSETTE = ROOT / "results" / "agent" / "cassettes" / "demo.jsonl"
OPENAI_MODEL = "gpt-4.1-2025-04-14"
SYMBOL = {"CONFIRMED_REGRESSION": "REGRESSION", "COMPATIBLE": "ok", "BEHAVIOR_CHANGED": "changed (non-contract)",
          "INCONCLUSIVE": "wrong about V1", "INVALID_TEST": "invalid", "EXECUTION_ERROR": "error"}


def build_llm(args):
    if args.provider == "replay":
        return ReplayClient(args.cassette), "replay"
    if args.provider == "fake":
        return make_client({**MODEL_DEFAULTS, "provider": "fake", "name": "fake-demo"}, 13), "fake"
    cfg = deep_merge(MODEL_DEFAULTS, {"provider": "openai", "name": args.model, "max_tokens": 8192, "effort": None,
                                      "temperature": 0, "fallbacks": None, "max_retries": 2, "timeout_s": 180})
    client = make_client(cfg, 13)
    return (RecordingClient(client, args.record) if args.record else client), args.model


def section(title: str) -> None:
    print(f"\n=== {title} " + "=" * max(0, 70 - len(title)))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("pair", nargs="?", help="benchmark spec pair, e.g. users-email-removed (see --list)")
    p.add_argument("--list", action="store_true", help="list the sample inputs and all available pairs")
    p.add_argument("--provider", choices=["auto", "fake", "openai", "replay"], default="auto",
                   help="auto = replay the recorded demo run if it covers this pair, else the offline fake LLM")
    p.add_argument("--model", default=OPENAI_MODEL)
    p.add_argument("--cassette", default=str(DEMO_CASSETTE), help="recorded LLM responses for --provider replay")
    p.add_argument("--record", help="with --provider openai: also record responses to this cassette")
    p.add_argument("--source", choices=["handoff", "benchmark"], default="handoff",
                   help="changes from Workstream 1's hand-off (end to end) or the benchmark's hand-written records")
    p.add_argument("--no-memory", action="store_true")
    p.add_argument("--no-feedback", action="store_true")
    p.add_argument("--out", default=str(ROOT / "results" / "_scratch" / "demo"))
    args = p.parse_args(argv)

    cases = {c.case_id: c for c in load_benchmark(BENCHMARK)}
    if args.list or not args.pair:
        samples = json.loads((ROOT / "demo" / "sample_inputs.json").read_text(encoding="utf-8"))["samples"]
        print("Sample inputs (demo/sample_inputs.json):")
        for s in samples:
            print(f"  {s['pair']:<34} {s['change']}\n  {'':<34} expected: {s['expect']}")
        print("\nAll pairs: " + ", ".join(sorted(cases)))
        return 0 if args.list else 2
    if args.pair not in cases:
        print(f"error: unknown pair {args.pair!r}. Run with --list to see the available pairs.", file=sys.stderr)
        return 2
    case = cases[args.pair]

    load_dotenv(ROOT)
    if args.provider == "auto":
        args.provider = "replay" if Path(args.cassette).is_file() else "fake"
    try:
        llm, model_name = build_llm(args)
    except LLMFatalError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.provider == "fake":
        print("NOTE: offline fake LLM. Its tests are schema-valid noise, so expect INVALID tests; this shows the\n"
              "      workflow, not quality. Use --provider openai (paid) or a recorded cassette for real output.")

    # ---- 1. Workstream 1
    section(f"1. Workstream 1: changes detected in {args.pair}")
    print(f"   {case.spec.description}")
    if args.source == "handoff" and (HANDOFF_ROOT / args.pair / "handoff.json").is_file():
        tasks, _ = handoff_tasks(HANDOFF_ROOT, [case])
        if not tasks:
            print("   Workstream 1 detected no contract change in this pair: nothing to test.")
            return 0
    else:
        if args.source == "handoff":
            print("   (no Workstream 1 hand-off for this pair; using the benchmark's change records)")
        tasks = benchmark_tasks([case])
    for t in tasks:
        cls = (t.change.attributes or {}).get("classification") or {}
        labels = ", ".join(f"{k}={v.get('label')}" for k, v in cls.items() if isinstance(v, dict) and v.get("label"))
        op = t.change.operation
        print(f" - {t.change.change_id}: {t.change.change_type} on {op.method if op else ''} {op.path if op else ''}")
        print(f"   {t.change.message or ''}")
        if labels:
            print(f"   classification: {labels}")
        if t.impact:
            print(f"   impact: {t.impact.get('compatibility_assessment')} ({t.impact.get('confidence')}): "
                  f"{(t.impact.get('what_changed') or {}).get('statement', '')[:160]}")

    memory = None
    if not args.no_memory:
        memory = MemoryStore(":memory:")
        counts = seed_from_benchmark(memory, list(cases.values()))
        print(f"\n   memory: {counts['changes']} reviewed changes, {counts['tests_stored']} verified tests "
              "(this pair is never retrieved)")
    cfg = AgentConfig(memory_enabled=memory is not None, feedback_enabled=not args.no_feedback,
                      store_results=memory is not None)
    gen = GenerationConfig(include_spec=True, include_impact=args.source == "handoff", max_attempts=2)
    agent = Agent(llm, gen, model_name, cfg, memory, run_id="demo")

    out_dir = Path(args.out) / f"{args.pair}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    out_dir.mkdir(parents=True, exist_ok=True)
    report = [f"# API Sentinel demo: {args.pair}", "", f"Model: `{args.provider}/{model_name}`; memory: "
              f"{'on' if memory else 'off'}; feedback: {'off' if args.no_feedback else 'on'}.", ""]
    rows = []
    for t in tasks:
        section(f"2-4. Agent on {t.change.change_id}")
        try:
            res = agent.run(t)
        except LLMFatalError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        for h in res.hits:
            print(f"   memory hit: {h.item.change_id} ({h.item.features['change_type']}), similarity {h.score:.2f}, "
                  f"{len(h.tests)} verified tests")
        for rnd in res.rounds:
            label = "first round" if rnd.index == 0 else f"feedback round {rnd.index}"
            print(f"   {label}: {rnd.generation.provenance.attempts} LLM call(s), "
                  f"{len(rnd.generation.valid_tests)} valid tests" + (f", error: {rnd.generation.error}"
                                                                      if rnd.generation.error else ""))
        print("   final tests:")
        report += [f"## {t.change.change_id}: {t.change.change_type}", "", "| test | category | outcome | evidence |",
                   "|---|---|---|---|"]
        for test, v in res.final:
            outcome = v.outcome.value
            ev = (v.evidence or v.validation_errors or [""])[0]
            title = test.title if test else v.test_id
            cat = test.category.value if test else "-"
            print(f"     [{SYMBOL.get(outcome, outcome):<22}] {cat:<13} {title[:50]}")
            if ev:
                print(f"       {ev[:110]}")
            report.append(f"| {title} | {cat} | {outcome} | {ev[:160].replace('|', '/')} |")
        detected = any(v.outcome.value == "CONFIRMED_REGRESSION" for _t, v in res.final)
        verdict = ("BREAKING: a V1 client expectation fails on V2 (confirmed by execution)" if detected
                   else "no regression observed by the generated tests")
        print(f"   => {verdict}")
        report += ["", f"**Verdict:** {verdict}", ""]
        rows.append(result_row(res))

    section("5. Output")
    (out_dir / "report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    (out_dir / "trace.json").write_text(json.dumps([r["agent"]["trace"] for r in rows], indent=2) + "\n",
                                        encoding="utf-8")
    (out_dir / "changes.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows),
                                           encoding="utf-8")
    if memory is not None:
        memory.dump(out_dir / "memory.sqlite")
        memory.close()
    print(f"   report: {out_dir / 'report.md'}")
    print(f"   trace:  {out_dir / 'trace.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
