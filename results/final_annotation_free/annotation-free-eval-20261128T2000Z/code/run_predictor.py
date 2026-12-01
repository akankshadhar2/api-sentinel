"""Run one frozen predictor (rules / oasdiff severity / LLM impact) over analysis records, with full provenance.

Used for the annotation-free evaluation (../EVALUATION_SCOPE.md). It exists because the experiment runner refuses
held-out records unless experiment.stage=final_evaluation AND dataset.labeled=true (human gold), which by the team's
decision will never exist. It calls the SAME predictor classes as the runner (analysis/predictors.py,
analysis/baselines.py) with the frozen prompt/rules; nothing is tuned. Never overwrites an existing run directory.

    python code/run_predictor.py --config configs/<x>.yaml --records <records.jsonl> --name <run-name> [--limit N]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "src"))

from api_sentinel.experiments.config import DEFAULT_LABELS, MODEL_DEFAULTS, deep_merge  # noqa: E402
from api_sentinel.experiments.provenance import environment_info, git_info, iso, load_dotenv, redact, utc_now  # noqa: E402


def make_predictor(cfg: dict, seed: int):
    t = cfg["method"]["type"]
    cfg["method"].setdefault("labels", DEFAULT_LABELS)
    if t == "llm_impact":
        from api_sentinel.analysis.predictors import LLMImpactReasoner
        cfg["model"] = deep_merge(MODEL_DEFAULTS, cfg["model"])
        return LLMImpactReasoner(cfg, seed)
    if t == "structured_rules":
        from api_sentinel.analysis.predictors import StructuredRuleClassifier
        return StructuredRuleClassifier(cfg, seed)
    if t == "oasdiff_severity_semantic":
        from api_sentinel.analysis.baselines import SemanticSeverityBaseline
        return SemanticSeverityBaseline(cfg, seed)
    raise SystemExit(f"unsupported method {t}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, type=Path)
    ap.add_argument("--records", required=True, type=Path)
    ap.add_argument("--name", required=True)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "runs")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()

    load_dotenv(ROOT)
    raw_cfg = yaml.safe_load(a.config.read_text())
    cfg = json.loads(json.dumps(raw_cfg))
    seed = cfg.get("experiment", {}).get("seed", 13)
    records = [json.loads(x) for x in a.records.read_text().splitlines() if x.strip()]
    if a.limit:
        records = records[: a.limit]
    started = utc_now()
    run_dir = a.out / f"{a.name}-{started.strftime('%Y%m%dT%H%M%SZ')}"
    run_dir.mkdir(parents=True, exist_ok=False)
    pred = make_predictor(cfg, seed)
    (run_dir / "config.yaml").write_text(redact(yaml.safe_dump(cfg, sort_keys=False)))

    rows, t0 = [], time.perf_counter()
    with open(run_dir / "predictions.jsonl", "w") as fh:
        for i, r in enumerate(records, 1):
            out = pred.predict(r)
            row = {"change_id": r["change_id"], "pair_id": r.get("pair_id"), "api_identity": r.get("api_identity"),
                   "sample_set": r.get("sample_set"), "split_role": r.get("split_role"),
                   "design_weight": r.get("design_weight"), **out}
            fh.write(redact(json.dumps(row, sort_keys=True, ensure_ascii=False)) + "\n")
            fh.flush()
            rows.append(row)
            if i % 20 == 0 or i == len(records):
                print(f"  {i}/{len(records)}", flush=True)

    prompt = getattr(pred, "prompt", None)
    usage = [r.get("usage") or {} for r in rows]
    meta = {
        "run_id": run_dir.name, "status": "completed", "started_at": iso(started), "finished_at": iso(utc_now()),
        "elapsed_s": round(time.perf_counter() - t0, 1),
        "records_file": str(a.records), "records_sha256": hashlib.sha256(a.records.read_bytes()).hexdigest(),
        "n_records": len(records), "limit": a.limit, "seed": seed,
        "method": pred.describe(),
        "prompt": None if prompt is None else {"template": prompt.name, "version": prompt.version,
                                               "sha256": prompt.sha256},
        "model_requested": (cfg.get("model") or {}).get("name"),
        "models_answered": sorted({u.get("model") for u in usage if u.get("model")}),
        "tokens": {"input": sum(u.get("input_tokens") or 0 for u in usage),
                   "output": sum(u.get("output_tokens") or 0 for u in usage)},
        "n_predicted": sum(1 for r in rows if r.get("predicted_label")),
        "error_kinds": {k: sum(1 for r in rows if r.get("error_kind") == k)
                        for k in sorted({r.get("error_kind") for r in rows if r.get("error_kind")})},
        "git": git_info(ROOT), "environment": environment_info(),
        "note": "Run by code/run_predictor.py (annotation-free evaluation); no gold labels, no metrics here.",
    }
    (run_dir / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"Done: {run_dir}  predicted={meta['n_predicted']}/{len(records)} errors={meta['error_kinds']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
