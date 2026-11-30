"""Command-line interface.

    python -m api_sentinel.experiments run experiments/configs/oasdiff_severity_baseline.yaml
    python -m api_sentinel.experiments run CONFIG --set model.effort=low --set experiment.seed=7
    python -m api_sentinel.experiments reproduce results/<experiment_id>
    python -m api_sentinel.experiments rescore results/<experiment_id>
    python -m api_sentinel.experiments compare results/<run_a> results/<run_b> [--out cmp.md]
    python -m api_sentinel.experiments inspect results/<run> [--usd-per-mtok-input X --usd-per-mtok-output Y]

Exit codes: 0 success, 1 error, 2 reproduction or re-score did not match (with --strict),
3 run stopped early by experiment.max_consecutive_errors (partial predictions kept, no metrics).
"""

from __future__ import annotations

import argparse
import json
import sys

from .config import ConfigError, load_config
from .runner import ExperimentError, ExperimentStopped, reproduce, rescore, run_experiment


def _fmt(metrics: dict) -> str:
    return ", ".join(f"{k}={v:.3f}" if isinstance(v, float) else f"{k}={v}" for k, v in metrics.items())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sentinel-exp", description="Run and reproduce API Sentinel experiments.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="run an experiment from a YAML config")
    p_run.add_argument("config")
    p_run.add_argument("--set", dest="overrides", action="append", default=[], metavar="KEY=VALUE",
                       help="override a config value, e.g. --set model.effort=low (repeatable)")
    p_run.add_argument("--require-clean", action="store_true",
                       help="refuse to run if the git working tree has uncommitted changes")

    p_rep = sub.add_parser("reproduce", help="re-run a saved experiment from its results directory")
    p_rep.add_argument("results_dir")
    p_rep.add_argument("--allow-mismatch", action="store_true",
                       help="run even if the dataset or prompt changed since the original run")
    p_rep.add_argument("--strict", action="store_true",
                       help="exit with code 2 unless predictions and metrics are identical")

    p_res = sub.add_parser("rescore", help="recompute metrics from saved predictions (no model calls)")
    p_res.add_argument("results_dir")

    p_ins = sub.add_parser("inspect", help="human-readable summary of one run (validity, evidence, tokens, cost)")
    p_ins.add_argument("results_dir")
    p_ins.add_argument("--usd-per-mtok-input", type=float, help="current input price per million tokens")
    p_ins.add_argument("--usd-per-mtok-output", type=float, help="current output price per million tokens")
    p_ins.add_argument("--usd-per-mtok-cached", type=float, help="current cached-input price per million tokens")
    p_ins.add_argument("--json", action="store_true", help="print JSON instead of text")

    p_cmp = sub.add_parser("compare", help="compare completed runs on identical records (no model calls)")
    p_cmp.add_argument("results_dirs", nargs="+")
    p_cmp.add_argument("--out", help="also write a Markdown table (and .json next to it)")
    p_cmp.add_argument("--primary", help="pre-declared primary comparisons (default experiments/primary_comparisons.yaml)")

    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            cfg = load_config(args.config, args.overrides)
            out = run_experiment(cfg, require_clean=args.require_clean)
            meta = json.loads((out / "metadata.json").read_text())
            print(f"Done: {out}\n  {_fmt(meta['metrics'])}")
            return 0

        if args.command == "reproduce":
            out, cmp = reproduce(args.results_dir, allow_mismatch=args.allow_mismatch)
            print(f"Reproduced into: {out}")
            print(f"  original:   {_fmt(cmp['original_metrics'])}")
            print(f"  reproduced: {_fmt(cmp['reproduced_metrics'])}")
            agreement = cmp["prediction_agreement"]
            print(f"  prediction agreement: {agreement:.1%} of {cmp['n_compared']}" if agreement is not None
                  else "  prediction agreement: n/a")
            print("  IDENTICAL" if cmp["identical"] else "  NOT identical (see metadata.json -> reproduction)")
            return 2 if args.strict and not cmp["identical"] else 0

        if args.command == "inspect":
            from .inspect_run import inspect_run, to_text
            prices = None
            if args.usd_per_mtok_input is not None or args.usd_per_mtok_output is not None:
                prices = {"input": args.usd_per_mtok_input or 0.0, "output": args.usd_per_mtok_output or 0.0}
                if args.usd_per_mtok_cached is not None:
                    prices["cached"] = args.usd_per_mtok_cached
            res = inspect_run(args.results_dir, prices)
            print(json.dumps(res, indent=2, default=str) if args.json else to_text(res))
            return 0

        if args.command == "compare":
            from .compare import compare, to_markdown
            from pathlib import Path as _P
            res = compare(args.results_dirs, _P(args.primary) if args.primary else None)
            md = to_markdown(res)
            print(md)
            if args.out:
                from pathlib import Path
                out = Path(args.out)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(md)
                out.with_suffix(".json").write_text(json.dumps(res, indent=2, default=str) + "\n")
            return 0

        if args.command == "rescore":
            res = rescore(args.results_dir)
            print(f"  saved:      {_fmt(res['saved'])}")
            print(f"  recomputed: {_fmt(res['recomputed'])}")
            print("  MATCH" if res["match"] else "  MISMATCH: metrics.json does not match predictions.jsonl")
            return 0 if res["match"] else 2
    except ExperimentStopped as exc:
        print(f"stopped: {exc}", file=sys.stderr)
        return 3
    except (ConfigError, ExperimentError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
