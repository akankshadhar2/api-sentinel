"""Does retrieval memory improve Workstream 1's LLM impact classification? (memory on vs off)

    python -m api_sentinel.agent impact-memory experiments/configs/agent/<config>.yaml

For each benchmark change, Workstream 1's own ``LLMImpactReasoner`` (frozen prompt, unchanged) classifies the
change twice: without memory, and with the k most similar **other-pair** changes and their reviewed labels appended
as precedents. Leave-one-pair-out: a change never sees its own pair's label.

Labels are the benchmark's provisional labels (not reviewed by Workstream 1), so this is a controlled, secondary
check of the memory mechanism on 23 pairs, not a headline accuracy result. The analysis records are built with
Workstream 2's adapter (``impact_adapter.case_records``), i.e. exactly what Workstream 1's pipeline consumes.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Optional

import yaml

from api_sentinel.analysis.llm_outputs import LABELS
from api_sentinel.experiments.compare import mcnemar_exact
from api_sentinel.experiments.config import config_hash
from api_sentinel.experiments.provenance import git_info, iso, load_dotenv, project_root, redact, utc_now
from api_sentinel.test_generation.benchmark import load_benchmark
from api_sentinel.test_generation.impact_adapter import case_records, impact_config

from ..memory.features import describe
from ..memory.retrieval import Hit, Retriever
from ..memory.seed import seed_from_benchmark, unlabeled
from ..memory.store import MemoryStore
from .clients import ContextClient
from .experiment import build_client

PRECEDENT_HEADER = (
    "## Memory: reviewed precedents from similar past changes (retrieved by the agent)\n"
    "These changes come from OTHER APIs and were labeled earlier under the same guidelines. Use them only to apply "
    "the guidelines consistently. They are NOT evidence about the change above: never cite them as evidence ids, "
    "and decide from the evidence of this change."
)


def precedent_section(hits: list[Hit]) -> str:
    if not hits:
        return ""
    lines = [PRECEDENT_HEADER]
    for i, h in enumerate(hits, 1):
        c = h.item.change
        before = json.dumps(c.before, sort_keys=True) if c.before is not None else "null"
        after = json.dumps(c.after, sort_keys=True) if c.after is not None else "null"
        lines.append(f"- Precedent {i} (similarity {h.score:.2f}): {describe(h.item.features)}. "
                     f"{c.message or ''} Before: {before[:200]}. After: {after[:200]}. "
                     f"Reviewed label: {h.item.label}.")
    return "\n".join(lines)


def label_metrics(gold: list[str], pred: list[Optional[str]]) -> dict[str, Any]:
    n = len(gold)
    correct = sum(g == p for g, p in zip(gold, pred))
    f1s = []
    for lab in LABELS:
        tp = sum(g == lab and p == lab for g, p in zip(gold, pred))
        fp = sum(g != lab and p == lab for g, p in zip(gold, pred))
        fn = sum(g == lab and p != lab for g, p in zip(gold, pred))
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * prec * rec / (prec + rec) if prec + rec else 0.0)
    return {"n": n, "accuracy": round(correct / n, 4) if n else None,
            "macro_f1": round(sum(f1s) / len(f1s), 4), "coverage": round(sum(p is not None for p in pred) / n, 4),
            "confusion": dict(sorted(Counter(f"{g}->{p}" for g, p in zip(gold, pred)).items()))}


def run_impact_memory(cfg: dict, root: Optional[Path] = None, client: Any = None,
                      log: Callable[[str], None] = print) -> Path:
    from api_sentinel.analysis.predictors import LLMImpactReasoner

    root = root or project_root()
    load_dotenv(root)
    cases = load_benchmark(root / cfg["benchmark"]["path"], cfg["benchmark"]["cases"])
    version = cfg.get("impact_prompt_version", "v3")
    base = client or build_client(cfg, root)
    memory = MemoryStore(":memory:")
    seed_from_benchmark(memory, cases, with_tests=False)
    agent_cfg = cfg.get("agent", {})
    retriever = Retriever(memory, k=agent_cfg.get("k", 3), min_score=agent_cfg.get("min_score", 0.35),
                          exclusion=agent_cfg.get("exclusion", "pair"))

    started = utc_now()
    run_dir = (root / cfg["output"]["results_dir"]
               / f"{cfg['experiment']['name']}-impact-{started.strftime('%Y%m%dT%H%M%SZ')}-{config_hash(cfg)[:8]}")
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "config.yaml").write_text(redact(yaml.safe_dump(cfg, sort_keys=False)), encoding="utf-8")

    rows = []
    for use_memory in (False, True):
        reasoner = LLMImpactReasoner(impact_config({**cfg["model"], "provider": "fake"}, version),
                                     cfg["experiment"]["seed"])
        reasoner.client = ContextClient(base)   # the configured (or replayed) model; prompt files unchanged
        for case in cases:
            for bc, record in zip(case.changes, case_records(case)):
                hits = retriever.retrieve(unlabeled(bc.record), require_tests=False, labeled_only=True) \
                    if use_memory else []
                reasoner.client.extra = precedent_section(hits)
                pred = reasoner.predict(record)
                gold = getattr(bc.record.gold_label, "value", bc.record.gold_label)
                rows.append({"condition": "memory" if use_memory else "no_memory", "change_id": record["change_id"],
                             "gold_provisional": gold, "predicted": pred.get("predicted_label"),
                             "error": pred.get("error"), "precedents": [
                                 {"change_id": h.item.change_id, "label": h.item.label, "score": h.score}
                                 for h in hits], "usage": pred.get("usage")})
                log(f"{'memory' if use_memory else 'no_memory':>9} {record['change_id']}: "
                    f"{pred.get('predicted_label') or pred.get('error')} (gold {gold})")
    memory.close()

    by = {c: [r for r in rows if r["condition"] == c] for c in ("no_memory", "memory")}
    metrics = {c: label_metrics([r["gold_provisional"] for r in rs], [r["predicted"] for r in rs])
               for c, rs in by.items()}
    a = {r["change_id"]: r["predicted"] == r["gold_provisional"] for r in by["no_memory"]}
    b = {r["change_id"]: r["predicted"] == r["gold_provisional"] for r in by["memory"]}
    better = sum(b[k] and not a[k] for k in a)
    worse = sum(a[k] and not b[k] for k in a)
    metrics["mcnemar"] = {"memory_right_baseline_wrong": better, "memory_wrong_baseline_right": worse,
                          "p": round(mcnemar_exact(better, worse), 4)}
    metrics["labels"] = "benchmark provisional labels (not reviewed gold)"
    with open(run_dir / "predictions.jsonl", "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(redact(json.dumps(r, sort_keys=True)) + "\n")
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    (run_dir / "metadata.json").write_text(json.dumps({
        "run_id": run_dir.name, "started_at": iso(started), "finished_at": iso(utc_now()),
        "git": git_info(root, cfg["output"]["results_dir"]), "impact_prompt": f"impact_reasoning/{version}",
        "model": {k: cfg["model"].get(k) for k in ("provider", "name", "temperature")},
        "replayed": bool(cfg["llm"]["replay_cassette"])}, indent=2) + "\n", encoding="utf-8")
    log(f"wrote {run_dir}")
    return run_dir
