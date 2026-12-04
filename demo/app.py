"""API Sentinel demonstration: one specification pair through the complete pipeline.

Usage:
    python demo/app.py --list                                         list the sample inputs and all pairs
    python demo/app.py users-email-removed                            offline: recorded gpt-4.1 run, no API key
    python demo/app.py users-email-removed --provider openai          live gpt-4.1 (requires OPENAI_API_KEY in .env)
    python demo/app.py users-email-removed --no-memory --no-feedback  Workstream 2 alone, for comparison

Pipeline:
  1. Change analysis (Workstream 1): the changes detected between V1 and V2, their classification and the LLM
     impact assessment, read from the committed final-evaluation hand-off.
  2. Retrieval memory (Workstream 3): execution-verified tests of similar changes from other APIs.
  3. Test generation and execution (Workstreams 2 and 3): generation, validation, execution on the V1 and V2
     services, and one execution-feedback round that returns V1's observed behavior to the model.
  4. Summary: the verdict per pair compared with the benchmark's ground truth, and the output files.

By default the demo replays the recorded gpt-4.1 responses in results/agent/cassettes/demo.jsonl, which cover the six
sample pairs with the default settings. Any other pair or setting falls back to an offline placeholder model that
exercises the workflow but does not produce meaningful tests.
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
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
WIDTH = 100
RULE = "-" * WIDTH


def build_llm(provider: str, args):
    """Return (client, model name, description of the mode) for a provider."""
    if provider == "replay":
        return ReplayClient(args.cassette), OPENAI_MODEL, "recorded gpt-4.1 responses (offline, no API key)"
    if provider == "fake":
        client = make_client({**MODEL_DEFAULTS, "provider": "fake", "name": "fake-demo"}, 13)
        return client, "fake-demo", "offline placeholder model (workflow only; tests are not meaningful)"
    cfg = deep_merge(MODEL_DEFAULTS, {"provider": "openai", "name": args.model, "max_tokens": 8192, "effort": None,
                                      "temperature": 0, "fallbacks": None, "max_retries": 2, "timeout_s": 180})
    client = make_client(cfg, 13)
    if args.record:
        client = RecordingClient(client, args.record)
    return client, args.model, "live OpenAI API"


def heading(step: int, total: int, title: str) -> None:
    print(f"\n[{step}/{total}] {title}\n{RULE}")


def wrap(text: str, indent: int = 4) -> str:
    return textwrap.fill(" ".join(str(text).split()), WIDTH, initial_indent=" " * indent,
                         subsequent_indent=" " * indent)


def clip(text: str, width: int) -> str:
    """Shorten text to width characters at a word boundary, marking the cut with an ellipsis."""
    text = " ".join(str(text).split())
    if len(text) <= width:
        return text
    cut = text[: width - 3].rsplit(" ", 1)[0]
    return (cut if len(cut) > width // 2 else text[: width - 3]) + "..."


def field(name: str, value: str) -> None:
    print(f"  {name:<22}{value}")


def list_inputs(cases: dict) -> None:
    samples = json.loads((ROOT / "demo" / "sample_inputs.json").read_text(encoding="utf-8"))["samples"]
    print("Sample inputs (demo/sample_inputs.json); recorded gpt-4.1 responses are available for each:\n")
    print(f"  {'Pair':<32}{'Change':<50}Ground truth")
    print(f"  {'-' * 31} {'-' * 49} {'-' * 16}")
    for s in samples:
        truth = "regression" if s["expect"].startswith("seeded regression") else "compatible"
        print(f"  {s['pair']:<32}{clip(s['change'], 48):<50}{truth}")
    print(f"\nAll {len(cases)} benchmark pairs:")
    print(textwrap.fill(", ".join(sorted(cases)), WIDTH, initial_indent="  ", subsequent_indent="  ",
                        break_on_hyphens=False))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python demo/app.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("pair", nargs="?", help="benchmark specification pair, e.g. users-email-removed (see --list)")
    p.add_argument("--list", action="store_true", help="list the sample inputs and all available pairs")
    p.add_argument("--provider", choices=["auto", "fake", "openai", "replay"], default="auto",
                   help="auto (default): recorded gpt-4.1 responses when available, otherwise the offline "
                        "placeholder model; openai: live API; replay: recorded responses only; fake: placeholder")
    p.add_argument("--model", default=OPENAI_MODEL, help=f"OpenAI model for --provider openai (default {OPENAI_MODEL})")
    p.add_argument("--cassette", default=str(DEMO_CASSETTE), help="recorded responses used by replay")
    p.add_argument("--record", metavar="FILE", help="with --provider openai, also record the responses to FILE")
    p.add_argument("--source", choices=["handoff", "benchmark"], default="handoff",
                   help="changes from Workstream 1's hand-off (default, end to end) or the benchmark's records")
    p.add_argument("--no-memory", action="store_true", help="disable retrieval memory")
    p.add_argument("--no-feedback", action="store_true", help="disable the execution-feedback round")
    p.add_argument("--out", default=str(ROOT / "results" / "_scratch" / "demo"), help="output directory")
    args = p.parse_args(argv)

    cases = {c.case_id: c for c in load_benchmark(BENCHMARK)}
    if args.list or not args.pair:
        list_inputs(cases)
        return 0 if args.list else 2
    if args.pair not in cases:
        print(f"error: unknown pair {args.pair!r}. Run with --list to see the available pairs.", file=sys.stderr)
        return 2
    case = cases[args.pair]

    load_dotenv(ROOT)
    provider = args.provider
    if provider == "auto":
        provider = "replay" if Path(args.cassette).is_file() else "fake"
    try:
        llm, model_name, mode = build_llm(provider, args)
    except LLMFatalError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(RULE)
    print("API Sentinel: memory-augmented LLM testing for API compatibility".center(WIDTH))
    print(RULE)
    field("Specification pair", args.pair)
    field("Model", f"{model_name}: {mode}")
    field("Retrieval memory", "off" if args.no_memory else "on")
    field("Execution feedback", "off" if args.no_feedback else "on")

    # ---- 1. Change analysis
    heading(1, 4, "Change analysis (Workstream 1)")
    print(wrap(case.spec.description, 2))
    if args.source == "handoff" and (HANDOFF_ROOT / args.pair / "handoff.json").is_file():
        tasks, _ = handoff_tasks(HANDOFF_ROOT, [case])
        if not tasks:
            print("  Workstream 1 detected no contract change in this pair; there is nothing to test.")
            return 0
    else:
        if args.source == "handoff":
            print("  No Workstream 1 hand-off exists for this pair; the benchmark's change records are used.")
        tasks = benchmark_tasks([case])
    for i, t in enumerate(tasks, 1):
        op = t.change.operation
        print(f"\n  Change {i} of {len(tasks)}: {t.change.change_type} on {op.method if op else ''} "
              f"{op.path if op else ''}")
        print(wrap(t.change.message or "", 4))
        cls = (t.change.attributes or {}).get("classification") or {}
        labels = ", ".join(f"{k} = {v.get('label')}" for k, v in cls.items()
                           if isinstance(v, dict) and v.get("label"))
        if labels:
            print(f"    Classification: {labels}")
        if t.impact:
            print(f"    Impact assessment: {t.impact.get('compatibility_assessment')} "
                  f"(confidence {t.impact.get('confidence')})")
            statement = (t.impact.get("what_changed") or {}).get("statement", "")
            if statement:
                print(wrap(statement[:300] + ("..." if len(statement) > 300 else ""), 6))

    # ---- 2. Retrieval memory
    heading(2, 4, "Retrieval memory (Workstream 3)")
    memory = None
    if args.no_memory:
        print("  Disabled for this run.")
    else:
        memory = MemoryStore(":memory:")
        counts = seed_from_benchmark(memory, list(cases.values()))
        print(f"  Seeded with {counts['changes']} reviewed changes and {counts['tests_stored']} execution-verified "
              "tests.")
        print("  Retrieval excludes the query's own specification pair (leave-one-pair-out).")

    cfg = AgentConfig(memory_enabled=memory is not None, feedback_enabled=not args.no_feedback,
                      store_results=memory is not None)
    gen = GenerationConfig(include_spec=True, include_impact=args.source == "handoff", max_attempts=2)
    agent = Agent(llm, gen, model_name, cfg, memory, run_id="demo")

    out_dir = Path(args.out) / f"{args.pair}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    out_dir.mkdir(parents=True, exist_ok=True)
    report = [f"# API Sentinel demonstration: `{args.pair}`", "",
              "| Setting | Value |", "|---|---|", f"| Model | `{model_name}` ({mode}) |",
              f"| Retrieval memory | {'on' if memory else 'off'} |",
              f"| Execution feedback | {'off' if args.no_feedback else 'on'} |", ""]
    rows = []

    # ---- 3. Test generation, execution and feedback
    heading(3, 4, "Test generation, execution and feedback (Workstreams 2 and 3)")
    for i, t in enumerate(tasks, 1):
        print(f"\n  Change {i} of {len(tasks)}: {t.change.change_type}")
        try:
            res = agent.run(t)
        except LLMFatalError as exc:
            if args.provider != "auto" or provider != "replay":
                print(f"error: {exc}", file=sys.stderr)
                return 2
            provider = "fake"
            llm, model_name, mode = build_llm(provider, args)
            agent = Agent(llm, gen, model_name, cfg, memory, run_id="demo")
            print("    No recorded response covers this pair and setting; using the offline placeholder model.")
            res = agent.run(t)
        for h in res.hits:
            print(f"    Memory hit: {h.item.change_id} ({h.item.features['change_type']}), "
                  f"similarity {h.score:.2f}, {len(h.tests)} verified test(s)")
        for rnd in res.rounds:
            label = "Round 1 (initial)" if rnd.index == 0 else f"Round {rnd.index + 1} (execution feedback)"
            err = f"; error: {rnd.generation.error}" if rnd.generation.error else ""
            print(f"    {label:<32}{rnd.generation.provenance.attempts} LLM call(s), "
                  f"{len(rnd.generation.valid_tests)} valid test(s){err}")
        print(f"\n    {'Outcome':<22}{'Category':<15}Test")
        print(f"    {'-' * 21} {'-' * 14} {'-' * 56}")
        report += [f"## Change {i}: {t.change.change_type}", "", "| Test | Category | Outcome | Evidence |",
                   "|---|---|---|---|"]
        for test, v in res.final:
            outcome = v.outcome.value
            evidence = (v.evidence or v.validation_errors or [""])[0]
            title = test.title if test else v.test_id
            category = test.category.value if test else "-"
            print(f"    {outcome:<22}{category:<15}{clip(title, 59)}")
            if evidence and outcome in ("CONFIRMED_REGRESSION", "BEHAVIOR_CHANGED"):
                print(f"    {'':<37}{clip(evidence, 59)}")
            report.append(f"| {title} | {category} | {outcome} | {evidence[:160].replace('|', '/')} |")
        detected = any(v.outcome.value == "CONFIRMED_REGRESSION" for _t, v in res.final)
        verdict = ("BREAKING: a V1 client expectation fails on V2 (confirmed by execution)" if detected
                   else "no regression observed by the generated tests")
        print(f"\n    Verdict: {verdict}")
        report += ["", f"**Verdict:** {verdict}", ""]
        rows.append(result_row(res))

    # ---- 4. Summary
    heading(4, 4, "Summary")
    pair_detected = any(any(v["outcome"] == "CONFIRMED_REGRESSION" for v in r["verdicts"]) for r in rows)
    truth = any(bc.seeded_regression for bc in case.changes)
    if pair_detected == truth:
        assessment = "correct"
    elif pair_detected:
        assessment = "false alarm (a known failure mode; see README_WS3.md, Section 4.4)"
    else:
        assessment = "missed regression"
    field("Verdict", "BREAKING" if pair_detected else "no regression observed")
    field("Ground truth", "seeded regression" if truth else "compatible change")
    field("Assessment", assessment)
    if provider == "fake":
        field("Note", "placeholder model: the verdict is not meaningful (use a recorded or live model)")
    report += ["## Summary", "", f"- Verdict: {'BREAKING' if pair_detected else 'no regression observed'}",
               f"- Ground truth: {'seeded regression' if truth else 'compatible change'}",
               f"- Assessment: {assessment}", ""]

    (out_dir / "report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    (out_dir / "trace.json").write_text(json.dumps([r["agent"]["trace"] for r in rows], indent=2) + "\n",
                                        encoding="utf-8")
    (out_dir / "changes.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows),
                                           encoding="utf-8")
    if memory is not None:
        memory.dump(out_dir / "memory.sqlite")
        memory.close()
    field("Report", str(out_dir / "report.md"))
    field("Tool trace", str(out_dir / "trace.json"))
    print(RULE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
