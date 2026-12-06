"""Build the data bundle the demo UI renders, from recorded outputs and committed results only.

Nothing here is typed in by hand: every number shown by the UI is read from one of the source files listed in
``bundle["meta"]["sources"]`` (with its SHA-256). The same ``load_run`` function is used by ``server.py`` to turn a
fresh backend run (``demo/app.py``) into the shape the UI expects, so recorded and live runs are rendered identically.

    python demo_ui/bundle.py            # writes demo_ui/data/bundle.json
"""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

UI = Path(__file__).resolve().parent
ROOT = UI.parent
DATA = UI / "data"
CASE = "users-email-removed"
RECORDED = DATA / "recorded" / CASE
WS1_PACKAGE = ROOT / "results" / "final_annotation_free" / "annotation-free-eval-20261128T2000Z"
WS1_HANDOFF = WS1_PACKAGE / "runs" / "synthetic-e2e-analyze-v3-20261128T195708Z"
TABLES = WS1_PACKAGE / "tables"
WS3_COMPARISON = DATA / "sources" / "ws3_ablation_comparison.csv"  # earlier Qwen2.5-14B ablation
WS3_RUN_ID = "agent-gpt41-benchmark-20261204T034905Z-5ae6f4a0"  # Workstream 3 gpt-4.1 run, copied unmodified
WS3_RECORDING = DATA / "recorded_ws3" / WS3_RUN_ID
WS3_CONDS = ("baseline", "memory", "feedback", "memory_feedback")
WS3_RETRIEVAL = ROOT / "results" / "agent" / "retrieval"  # leave-one-pair-out retrieval evaluation (no LLM)
WS2_RECORDING = DATA / "recorded_ws2"  # Sriya's gpt-4.1 "+ impact analysis" run, copied unmodified
WS2_RUN_ID = "testgen-gpt41-spec_impact-20261201T054643Z-4ca56e2d"
REPLAY_CHECK = DATA / "replay_check.json"  # written by verify_replays.py
WS2_RESULTS = DATA / "sources" / "ws2"  # copies of results/test_generation/testgen-*/ from main (see provenance.json)
REPO_URL = "https://github.com/akankshadhar2/api-sentinel"

# Published list price for gpt-4.1 (USD per token), used only to turn recorded token counts into an estimate.
PRICE = {"gpt-4.1": {"input": 2.0e-6, "output": 8.0e-6}}

_sources: dict[str, str] = {}


def _track(path: Path) -> Path:
    if path.is_file():
        try:
            key = str(path.relative_to(ROOT))
        except ValueError:
            key = str(path)
        _sources[key] = hashlib.sha256(path.read_bytes()).hexdigest()
    return path


def _jsonl(path: Path) -> list[dict]:
    _track(path)
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.is_file() else []


def _json(path: Path):
    _track(path)
    return json.loads(path.read_text())


def _csv(path: Path) -> list[dict]:
    _track(path)
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


# --------------------------------------------------------------------------------------------- runs (WS2 + WS3)

def _cassette_calls(path: Path) -> list[dict]:
    calls = []
    for row in _jsonl(path):
        r = row.get("response") or {}
        model = r.get("model") or ""
        price = next((p for k, p in PRICE.items() if model.startswith(k)), None)
        cost = None
        if price and r.get("input_tokens") is not None:
            cost = r["input_tokens"] * price["input"] + (r.get("output_tokens") or 0) * price["output"]
        calls.append({"model": model, "input_tokens": r.get("input_tokens"), "output_tokens": r.get("output_tokens"),
                      "latency_s": r.get("latency_s"), "stop_reason": r.get("stop_reason"), "est_cost_usd": cost})
    return calls


def _memory(db: Path, hit_ids: list[str]) -> dict | None:
    """Memory store contents (as saved after the run) and the records behind each retrieval hit."""
    if not db.is_file():
        return None
    _track(db)
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        changes = [dict(r) for r in con.execute(
            "SELECT c.memory_id, c.change_id, c.pair_id, c.source, c.change_type, c.direction, c.method, c.path, "
            "c.label, c.label_source, (SELECT COUNT(*) FROM tests t WHERE t.memory_id = c.memory_id AND t.verified) "
            "AS verified_tests FROM changes c ORDER BY c.change_id")]
        tests = [dict(r) for r in con.execute(
            "SELECT t.memory_id, t.category, t.outcome, t.verified, t.origin, t.test_json, t.evidence_json "
            "FROM tests t")]
    finally:
        con.close()
    by_mem: dict[str, list] = {}
    for t in tests:
        test = json.loads(t["test_json"])
        by_mem.setdefault(t["memory_id"], []).append({
            "category": t["category"], "outcome": t["outcome"], "verified": bool(t["verified"]), "origin": t["origin"],
            "title": test.get("title"), "rationale": test.get("rationale"), "request": test.get("request"),
            "assertions": test.get("assertions"), "evidence": json.loads(t["evidence_json"] or "null")})
    for c in changes:
        c["tests"] = by_mem.get(c["memory_id"], [])
    return {"changes": changes, "n_changes": len(changes),
            "n_verified_tests": sum(1 for t in tests if t["verified"]),
            "hit_records": {cid: next((c for c in changes if c["change_id"] == cid), None) for cid in hit_ids}}


def _changes(rows: list[dict]) -> tuple[list[dict], list[str]]:
    out_changes = []
    hit_ids: list[str] = []
    for row in rows:
        gen = row.get("generation") or {}
        agent = row.get("agent") or {}
        hits = agent.get("memory_hits") or []
        hit_ids += [h["change_id"] for h in hits]
        candidates = [{
            "attempt": c.get("attempt"), "index": c.get("index"), "valid": c.get("valid"),
            "errors": c.get("errors") or [], "warnings": c.get("warnings") or [],
            "title": (c.get("test") or {}).get("title") or (c.get("raw") or {}).get("title"),
            "category": (c.get("test") or {}).get("category") or (c.get("raw") or {}).get("category"),
            "path": (c.get("raw") or {}).get("path"), "method": (c.get("raw") or {}).get("method"),
        } for c in gen.get("candidates") or []]
        verdicts = []
        for v in row.get("verdicts") or []:
            t = v.get("test") or {}
            verdicts.append({
                "test_id": v.get("test_id"), "outcome": v.get("outcome"), "title": t.get("title"),
                "category": t.get("category"), "rationale": t.get("rationale"), "request": t.get("request"),
                "assertions": t.get("assertions"), "predicted_v2": t.get("predicted_v2"),
                "evidence": v.get("evidence") or [], "validation_errors": v.get("validation_errors") or [],
                "v1": v.get("v1"), "v2": v.get("v2")})
        outcomes = [v["outcome"] for v in verdicts]
        out_changes.append({
            "change_id": row.get("change_id"), "case_id": row.get("case_id"), "change_type": row.get("change_type"),
            "seeded_regression": row.get("seeded_regression"),
            "generation": {"error": gen.get("error"), "provenance": gen.get("provenance"), "candidates": candidates},
            "verdicts": verdicts,
            "counts": {o: outcomes.count(o) for o in sorted(set(outcomes))},
            "agent": {"memory_hits": hits, "feedback_rounds": agent.get("feedback_rounds"),
                      "recovered_by_feedback": agent.get("recovered_by_feedback"), "rounds": agent.get("rounds"),
                      "round_outcomes": agent.get("round_outcomes"), "stored_tests": agent.get("stored_tests"),
                      "context_chars": agent.get("context_chars"), "trace": agent.get("trace") or []},
        })
    return out_changes, hit_ids


def verdict_of(changes: list[dict]) -> str:
    """Same rule as demo/app.py: BREAKING iff some test is a CONFIRMED_REGRESSION."""
    detected = any(v["outcome"] == "CONFIRMED_REGRESSION" for c in changes for v in c["verdicts"])
    return ("BREAKING: a V1 client expectation fails on V2 (confirmed by execution)" if detected
            else "no regression observed by the generated tests")


def load_run(run_dir: Path, cassette: Path | None = None, label: str = "", source: str = "recorded") -> dict:
    """Normalize one ``demo/app.py`` output directory (changes.jsonl, trace.json, report.md, memory.sqlite)."""
    rows = _jsonl(run_dir / "changes.jsonl")
    if not rows:
        raise FileNotFoundError(f"no changes.jsonl in {run_dir}")
    report = (run_dir / "report.md").read_text() if (run_dir / "report.md").is_file() else ""
    _track(run_dir / "report.md")
    out_changes, hit_ids = _changes(rows)
    verdict_line = next((ln.split("**Verdict:**", 1)[1].strip() for ln in report.splitlines()
                         if ln.startswith("**Verdict:**")), None)
    header = next((ln for ln in report.splitlines() if ln.startswith("Model:")), "")
    calls = _cassette_calls(cassette) if cassette and cassette.is_file() else []
    return {
        "pipeline": "ws3", "includes_ws3": True,
        "label": label, "source": source, "run_dir": run_dir.name, "report_md": report, "report_header": header,
        "verdict": verdict_line, "changes": out_changes, "calls": calls,
        "totals": {"llm_calls": len(calls),
                   "input_tokens": sum(c["input_tokens"] or 0 for c in calls),
                   "output_tokens": sum(c["output_tokens"] or 0 for c in calls),
                   "est_cost_usd": round(sum(c["est_cost_usd"] or 0 for c in calls), 4) if calls else None},
        "memory": _memory(run_dir / "memory.sqlite", hit_ids),
    }


def ws2_rows(path: Path | None = None) -> dict[str, dict]:
    """Recorded Workstream 2 rows (one change per benchmark pair), keyed by case id."""
    path = path or WS2_RECORDING / WS2_RUN_ID / "changes.jsonl"
    return {r["case_id"]: r for r in _jsonl(path)}


def load_ws2_run(row: dict, source: str = "recorded", label: str = "Recorded — WS1 + WS2") -> dict:
    """One recorded Workstream 2 change as a run. No cassette exists for this run, so LLM usage comes from the
    record's own generation provenance (summed over its attempts), never from an estimate."""
    changes, _ = _changes([row])
    pv = (row.get("generation") or {}).get("provenance") or {}
    model = pv.get("model") or ""
    price = next((p for k, p in PRICE.items() if model.startswith(k)), None)
    tin, tout = pv.get("input_tokens"), pv.get("output_tokens")
    cost = round(tin * price["input"] + (tout or 0) * price["output"], 4) if price and tin is not None else None
    calls = [{"model": model, "input_tokens": tin, "output_tokens": tout,
              "latency_s": (pv["latency_ms"] / 1000) if pv.get("latency_ms") is not None else None,
              "est_cost_usd": cost, "aggregate_of_attempts": pv.get("attempts")}] if pv else []
    return {
        "pipeline": "ws2", "includes_ws3": False, "label": label, "source": source, "run_dir": WS2_RUN_ID,
        "report_md": "", "report_header": f"Model: {model} · prompt {pv.get('prompt_template')}/{pv.get('prompt_version')}"
                                           " · memory: not included · feedback: not included",
        "verdict": verdict_of(changes), "changes": changes, "calls": calls,
        "totals": {"llm_calls": pv.get("attempts") or 0, "input_tokens": tin or 0, "output_tokens": tout or 0,
                   "est_cost_usd": cost},
        "memory": None,
    }


def load_ws3_run(row: dict, cond: str, store: dict | None, source: str = "recorded",
                 label: str = "Recorded — WS1 + WS2 + WS3") -> dict:
    """One change from Workstream 3's gpt-4.1 benchmark run (one of four conditions). As for WS2, no per-change
    cassette exists, so usage is the record's own summed generation provenance."""
    run = load_ws2_run(row, source=source, label=label)
    mem, fb = cond in ("memory", "memory_feedback"), cond in ("feedback", "memory_feedback")
    pv = (row.get("generation") or {}).get("provenance") or {}
    hits = [h["change_id"] for h in (row.get("agent") or {}).get("memory_hits") or []]
    by_id = {c["change_id"]: c for c in (store or {}).get("changes", [])}
    run.update({
        "pipeline": "ws3", "includes_ws3": True, "condition": cond, "run_dir": WS3_RUN_ID,
        "report_header": f"Model: {pv.get('model')} · prompt {pv.get('prompt_template')}/{pv.get('prompt_version')}"
                         f" · memory: {'on' if mem else 'off'} · feedback: {'on' if fb else 'off'}",
        "memory": {"store": cond, "n_changes": store["n_changes"], "n_verified_tests": store["n_verified_tests"],
                   "hit_records": {h: by_id.get(h) for h in hits}} if mem and store else None,
    })
    return run


def load_ws3() -> tuple[dict, dict]:
    """Per pair, the four recorded conditions; plus the memory store of each memory condition (stored once)."""
    stores = {c: _memory(WS3_RECORDING / c / "memory.sqlite", []) for c in WS3_CONDS}
    runs: dict[str, dict] = {}
    for cond in WS3_CONDS:
        for row in _jsonl(WS3_RECORDING / cond / "changes.jsonl"):
            runs.setdefault(row["case_id"], {})[cond] = load_ws3_run(row, cond, stores[cond])
    return runs, {c: {k: v for k, v in s.items() if k != "hit_records"} for c, s in stores.items() if s}


def load_ws2_impacts() -> dict[str, dict]:
    rows = _jsonl(WS2_RECORDING / WS2_RUN_ID / "ws1-analyze-impact_reasoning-v3.jsonl")
    return {r["change_id"].split("#")[0]: {"status": r.get("status"), "error": r.get("error"),
                                          "source_change_id": r.get("source_change_id")} for r in rows}


# --------------------------------------------------------------------------------------------- WS1 + specs

def _endpoints(spec: dict) -> list[dict]:
    ops = []
    for path, item in (spec.get("paths") or {}).items():
        for method, op in item.items():
            if method.lower() in {"get", "put", "post", "delete", "patch", "head", "options", "trace"}:
                ops.append({"method": method.upper(), "path": path, "summary": (op or {}).get("summary"),
                            "operationId": (op or {}).get("operationId")})
    return ops


def load_ws1(case: str = CASE) -> dict:
    h = WS1_HANDOFF / case
    base, rev = _json(h / "specs" / "base.json"), _json(h / "specs" / "revision.json")
    results = _jsonl(h / "results.jsonl")
    records = {r["change_id"]: r for r in _jsonl(h / "analysis_records.jsonl")}
    summary = _json(h / "summary.json")
    changes = []
    for r in results:
        rec = records.get(r["change_id"]) or {}
        changes.append({**r, "evidence": rec.get("evidence"), "tool_severity": rec.get("tool_severity"),
                        "operation": rec.get("operation"), "affected_operations": rec.get("affected_operations")})
    return {
        "case": case, "run": WS1_HANDOFF.name, "summary": summary, "changes": changes,
        "report_md": (h / "report.md").read_text(),
        "specs": {"v1": base, "v2": rev, "v1_endpoints": _endpoints(base), "v2_endpoints": _endpoints(rev),
                  "v1_schemas": sorted((base.get("components") or {}).get("schemas") or {}),
                  "v2_schemas": sorted((rev.get("components") or {}).get("schemas") or {})},
    }


# --------------------------------------------------------------------------------------------- results

def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return x


def load_results() -> dict:
    per_pair = _csv(TABLES / "pilot_per_pair.csv")
    per_case = _csv(TABLES / "synthetic_primary_per_case.csv")
    ws3 = _csv(WS3_COMPARISON)
    return {
        "dataset": {
            "pilot_pairs": len(per_pair),
            "pilot_apis": len({p["pair_id"].split("--")[0] for p in per_pair}),
            "pilot_contract_changes": sum(int(p["n_contract_changes"]) for p in per_pair),
            "synthetic_cases": len(per_case),
            "workstreams": 3,
        },
        "synthetic_primary": [{k: _num(v) for k, v in r.items()} for r in _csv(TABLES / "synthetic_primary_main.csv")],
        "synthetic_secondary": [{k: _num(v) for k, v in r.items()}
                                for r in _csv(TABLES / "synthetic_secondary_02b4beb_main.csv")],
        "synthetic_mcnemar": _csv(TABLES / "synthetic_primary_mcnemar.csv"),
        "synthetic_per_case": _csv(TABLES / "synthetic_primary_per_case.csv"),
        "synthetic_confusion": _csv(TABLES / "synthetic_primary_confusion.csv"),
        "synthetic_per_class": [{k: _num(v) for k, v in r.items()} for r in _csv(TABLES / "synthetic_primary_per_class.csv")],
        "pilot_change_types": [{k: _num(v) for k, v in r.items()} for r in _csv(TABLES / "pilot_change_types.csv")],
        "pilot_agreement": [{k: _num(v) for k, v in r.items()} for r in _csv(TABLES / "pilot_method_agreement.csv")],
        "pilot_rules_vs_severity": _csv(TABLES / "pilot_population_rules_vs_severity.csv"),
        "pilot_per_pair": [{k: _num(v) for k, v in r.items()} for r in per_pair],
        "llm_reliability": _csv(TABLES / "llm_reliability.csv"),
        "ws3_ablation_qwen": [{k: _num(v) for k, v in r.items()} for r in ws3],
        "ws3_provenance_qwen": _json(WS3_COMPARISON.with_suffix(".provenance.json")),
        "ws3_ablation": [{k: _num(v) for k, v in r.items()} for r in _csv(WS3_RECORDING / "comparison.csv")],
        "ws3_provenance": {"source_path": f"results/agent/{WS3_RUN_ID}", "model": "gpt-4.1-2025-04-14",
                           "source_commit": "38d1efd", "merged_in": "726b31a"},
        "ws3_metrics": {c: _json(WS3_RECORDING / c / "metrics.json") for c in WS3_CONDS},
        "ws3_retrieval": {f"pair_k{k}": _json(WS3_RETRIEVAL / f"retrieval_pair_k{k}.json")["summary"] for k in (1, 3)},
        "ws2_experiment": load_ws2(),
    }


def _yaml_scalars(path: Path) -> dict:
    """Flat `key: value` pairs from a run's config.yaml (enough for the condition flags; no PyYAML needed)."""
    _track(path)
    out = {}
    for ln in path.read_text().splitlines():
        if ":" in ln and not ln.lstrip().startswith("#"):
            k, v = ln.strip().split(":", 1)
            if v.strip():
                out.setdefault(k.strip(), v.strip())
    return out


def load_ws2() -> dict:
    """Workstream 2 experiment: one row per condition, plus which seeded regressions each condition detected."""
    conditions = []
    for d in sorted(WS2_RESULTS.glob("testgen-*")):
        m, cfg = _json(d / "metrics.json"), _yaml_scalars(d / "config.yaml")
        meta = _json(d / "metadata.json")
        per_change = _csv(d / "error_analysis.csv")
        name = d.name.split("-2026")[0].removeprefix("testgen-")
        conditions.append({
            "id": name, "run_id": d.name, "is_reference": cfg.get("type") != "llm",
            "include_spec": cfg.get("include_spec") == "true", "include_impact": cfg.get("include_impact") == "true",
            "few_shot": cfg.get("few_shot") == "true", "max_attempts": _num(cfg.get("max_attempts")),
            "prompt": (meta.get("prompt") or {}).get("template"), "model": cfg.get("name") if cfg.get("type") == "llm" else None,
            "metrics": m,
            "per_change": [{"case_id": r["case_id"], "seeded": r["seeded_regression"] == "True",
                            "detected": r["detected"] == "True", "n_tests": int(r["n_tests"] or 0),
                            "outcomes": r["outcomes"], "gold": r["gold_label"]} for r in per_change],
        })
    order = ["reference", "gpt41-minimal", "gpt41-spec", "gpt41-spec_fewshot", "gpt41-spec_impact", "gpt41-spec_norepair"]
    conditions.sort(key=lambda c: order.index(c["id"]) if c["id"] in order else 99)
    return {"conditions": conditions, "provenance": _json(WS2_RESULTS / "provenance.json")}


def build() -> dict:
    _sources.clear()
    runs = {
        "full": load_run(RECORDED / "full", RECORDED / "full" / "cassette.jsonl", "Memory + feedback (WS1→WS2→WS3)"),
        "ws2only": load_run(RECORDED / "ws2only", RECORDED / "ws2only" / "cassette.jsonl",
                            "WS2 only (memory and feedback off)"),
    }
    cases = {}
    for d in sorted(WS1_HANDOFF.iterdir()):
        if (d / "handoff.json").is_file() and (d / "specs" / "base.json").is_file():
            c = load_ws1(d.name)
            c.pop("report_md", None)
            cases[d.name] = c
    rows = ws2_rows()
    impacts = load_ws2_impacts()
    ws2_runs = {}
    for case_id, row in sorted(rows.items()):
        run = load_ws2_run(row)
        run["impact_input"] = impacts.get(case_id) or {"status": "missing", "error": "no Workstream 1 finding"}
        ws2_runs[case_id] = run
    ws3_runs, ws3_memory = load_ws3()
    bundle = {"case": CASE, "ws1": load_ws1(), "ws1_cases": cases, "recorded_cases": [CASE], "runs": runs,
              "ws2_runs": ws2_runs, "ws3_runs": ws3_runs, "ws3_memory": ws3_memory,
              "ws3_recording": _json(WS3_RECORDING.parent / "provenance.json"), "ws2_recording": _json(WS2_RECORDING / "provenance.json"),
              "replay_check": _json(REPLAY_CHECK) if REPLAY_CHECK.is_file() else None,
              "results": load_results()}
    bundle["meta"] = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "repo_url": REPO_URL, "price_assumption_usd_per_token": PRICE,
                      "sources": dict(sorted(_sources.items()))}
    return bundle


def main() -> int:
    bundle = build()
    out = DATA / "bundle.json"
    out.write_text(json.dumps(bundle, indent=1, default=str) + "\n")
    print(f"wrote {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB, {len(bundle['meta']['sources'])} sources)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
