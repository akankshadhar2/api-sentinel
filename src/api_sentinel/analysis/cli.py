"""python -m api_sentinel.analysis {build-inputs,rules-doc,build-gold}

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


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m api_sentinel.analysis")
    p.add_argument("command", choices=["build-inputs", "rules-doc", "build-gold"])
    p.add_argument("--root", type=Path, default=Path("data/real/pilot/v0.1"))
    p.add_argument("--annotations", type=Path, default=Path("annotations/pilot_v0.1"))
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--force", action="store_true")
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
            print(json.dumps(build_gold_splits(a.out / "eval_unlabeled.jsonl", a.annotations, a.out / "gold",
                                               force=a.force), indent=2))
    except ConflictError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    return 0
