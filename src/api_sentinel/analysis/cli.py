"""python -m api_sentinel.analysis {analyze,build-inputs,rules-doc,build-gold}

    analyze       two OpenAPI specs in -> classified changes, report and Workstream 2 hand-off (analysis/analyze.py)
    build-inputs  data/analysis/pilot_v0.1/{dev,eval_unlabeled}.jsonl + manifest.json (needs the spec cache only
                  for dev records without resolved evidence)
    rules-doc     regenerate docs/CHANGE_ANALYSIS_RULES.md from the rule table
    build-gold    AFTER annotation: labeled eval splits from annotations/pilot_v0.1 (refuses incomplete inputs)

Experiments are run with the existing runner: python -m api_sentinel.experiments run experiments/configs/<cfg>.yaml
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ..dataset.store import ConflictError, write_text

OUT = Path("data/analysis/pilot_v0.1")


def analyze_main(argv: list[str]) -> int:
    from .analyze import IMPACT_PROMPT, AnalyzeError, analyze_pair
    from ..experiments.provenance import project_root, utc_now

    p = argparse.ArgumentParser(prog="python -m api_sentinel.analysis analyze",
                                description="Detect, classify and explain the changes between two OpenAPI 3 specs.")
    p.add_argument("base", type=Path, help="old spec (JSON or YAML)")
    p.add_argument("revision", type=Path, help="new spec (JSON or YAML)")
    p.add_argument("--out", type=Path, help="output directory (must not exist). "
                   "Default: results/_scratch/analyze/<pair-id>-<UTC time>")
    p.add_argument("--pair-id", help="identifier used in change IDs (default: from the file names)")
    p.add_argument("--llm", choices=["none", "impact"], default="none",
                   help="impact = also run the LLM impact reasoner (PAID: one request per contract change)")
    p.add_argument("--provider", choices=["openai", "anthropic", "fake"], default="openai")
    p.add_argument("--model", help="model id, e.g. gpt-4.1-2025-04-14 (required unless --provider fake)")
    p.add_argument("--max-llm-calls", type=int, default=25, help="cost guard (default 25)")
    p.add_argument("--prompt-version", default=IMPACT_PROMPT[1],
                   help=f"impact_reasoning prompt version (default {IMPACT_PROMPT[1]}, the frozen one; see "
                        "docs/METHODOLOGY_FREEZE.md)")
    p.add_argument("--seed", type=int, default=0)
    a = p.parse_args(argv)

    reasoner, model_cfg = None, None
    if a.llm == "impact":
        from ..experiments.config import DEFAULT_LABELS, MODEL_DEFAULTS, deep_merge
        from ..experiments.provenance import load_dotenv
        from .predictors import LLMImpactReasoner

        if a.provider != "fake" and not a.model:
            p.error("--llm impact needs --model (prefer a dated snapshot, e.g. gpt-4.1-2025-04-14)")
        load_dotenv(project_root())
        # Same model settings as the frozen dev configs (experiments/configs/change_analysis_llm_impact_dev_*.yaml).
        overrides = {"provider": a.provider, "name": a.model or "offline-demo"}
        if a.provider == "openai":
            overrides.update(max_tokens=8192, effort=None, temperature=None, fallbacks=None, timeout_s=180)
        model_cfg = deep_merge(MODEL_DEFAULTS, overrides)
        cfg = {"method": {"type": "llm_impact", "labels": DEFAULT_LABELS, "evidence_mode": "full"},
               "prompt": {"template": IMPACT_PROMPT[0], "version": a.prompt_version}, "model": model_cfg}
        reasoner = LLMImpactReasoner(cfg, a.seed)

    from .analyze import default_pair_id
    pair_id = a.pair_id or default_pair_id(a.base, a.revision)
    out = a.out or project_root() / "results/_scratch/analyze" / f"{pair_id}-{utc_now().strftime('%Y%m%dT%H%M%SZ')}"
    try:
        s = analyze_pair(a.base, a.revision, out, pair_id=pair_id, reasoner=reasoner, llm_model=model_cfg,
                         max_llm_calls=a.max_llm_calls)
    except AnalyzeError as exc:
        print(f"analyze: {exc}", file=sys.stderr)
        return 2
    print((out / "report.md").read_text())
    print(json.dumps({"out": str(out), "contract_changes": s["n_contract_changes"], "labels": s["labels"],
                      "handoff": str(out / "handoff.json")}, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["analyze"]:
        return analyze_main(argv[1:])
    p = argparse.ArgumentParser(prog="python -m api_sentinel.analysis")
    p.add_argument("command", choices=["build-inputs", "rules-doc", "build-gold"])
    p.add_argument("--root", type=Path, default=Path("data/real/pilot/v0.1"))
    p.add_argument("--annotations", type=Path, default=Path("annotations/pilot_v0.1"))
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--force", action="store_true")
    p.add_argument("--allow-partial", action="store_true",
                   help="build-gold: with pending records, write clearly marked partial splits to <out>/gold_partial/")
    a = p.parse_args(argv)
    try:
        if a.command == "build-inputs":
            from .inputs import build_inputs
            m = build_inputs(a.root, a.annotations, a.out, force=a.force)
            print(json.dumps({"dev": m["dev"]["n"], "eval_heldout": m["eval_heldout"]["n"]}))
        elif a.command == "rules-doc":
            from .rules import rules_markdown
            print(write_text(Path("docs/CHANGE_ANALYSIS_RULES.md"), rules_markdown(), force=a.force),
                  "docs/CHANGE_ANALYSIS_RULES.md")
        elif a.command == "build-gold":
            from .evaluation import build_gold_splits
            report = build_gold_splits(a.out / "eval_unlabeled.jsonl", a.annotations, a.out / "gold",
                                       allow_partial=a.allow_partial, force=a.force)
            print(json.dumps({k: report[k] for k in ("status", "by_sample_set", "n_adjudicated")}, indent=2))
            if report["status"] != "complete":
                print(report["warning"], file=sys.stderr)
                return 3
    except ConflictError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    return 0
