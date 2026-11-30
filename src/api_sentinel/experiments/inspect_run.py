"""Human inspection of one run (any status: completed, stopped or failed). Read-only; no model calls.

    python -m api_sentinel.experiments inspect results/<run> [--usd-per-mtok-input X --usd-per-mtok-output Y
                                                              --usd-per-mtok-cached Z] [--json]

Per record: validity (or error kind and validation errors), prediction and model confidence, the structured rule
baseline's prediction for the same record (offline reference, not ground truth), evidence references cited vs
supplied, and for the impact reasoner: what changed, failing behaviors, client profiles, whether the explanation
mentions any affected operation (string heuristic), assumptions and missing context. Tokens and latency per record.

Summary: validity rate, evidence-reference validity, label distribution and agreement with the rule baseline
(descriptive only: NOT accuracy), token totals, latency, and an APPROXIMATE cost when prices are supplied. Prices are
never hard-coded: pass the provider's current per-million-token prices.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Optional

import yaml

from .provenance import project_root


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.is_file() else []


def _dataset_records(cfg: dict) -> dict[str, dict]:
    ds = cfg.get("dataset") or {}
    p = Path(ds.get("path") or "")
    if ds.get("path") and not p.is_absolute():
        p = project_root() / p
    return {r["change_id"]: r for r in _jsonl(p)} if ds.get("path") else {}


def _mentions_operation(text: str, ops: list[dict]) -> bool:
    return any(o.get("path") and o["path"] in text for o in ops)


def inspect_run(results_dir: str | Path, prices: Optional[dict[str, float]] = None) -> dict[str, Any]:
    d = Path(results_dir)
    meta = json.loads((d / "metadata.json").read_text())
    cfg = yaml.safe_load((d / "config.yaml").read_text())
    preds = _jsonl(d / "predictions.jsonl")
    records = _dataset_records(cfg)
    try:
        from ..analysis.rules import classify
    except ImportError:  # pragma: no cover
        classify = None
    rows = []
    for p in preds:
        rec = records.get(p["change_id"], {})
        det = p.get("details") or {}
        out = det.get("structured_output") or {}
        supplied = det.get("supplied_evidence_ids") or []
        cited = det.get("evidence_references") or []
        usage = p.get("usage") or {}
        rule = classify(rec) if (classify and rec) else None
        row: dict[str, Any] = {
            "change_id": p["change_id"],
            "api_identity": p.get("api_identity") or rec.get("api_identity"),
            "change_type": p.get("change_type"), "direction": p.get("direction"),
            "n_affected_operations": rec.get("n_affected_operations"),
            "affected_operations_sample": [f"{o['method']} {o['path']}" for o in (rec.get("affected_operations") or [])[:3]],
            "valid": p.get("predicted_label") is not None,
            "error_kind": p.get("error_kind"), "error": p.get("error"),
            "validation_errors": det.get("validation_errors"),
            "prediction": p.get("predicted_label"), "confidence": p.get("confidence"),
            "rationale": p.get("rationale"),
            "path": det.get("path"),  # hybrid: rules | llm
            "rule_baseline": None if rule is None else {"prediction": rule["prediction"], "rule": rule["rule"]},
            "evidence_cited": cited, "evidence_supplied": supplied,
            "evidence_refs_valid": (set(cited) <= set(supplied)) if supplied else None,
            "tokens": {k: usage.get(k) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                                 "reasoning_tokens")},
            "latency_s": p.get("latency_s"),
            "response_model": usage.get("model"),
        }
        if "failing_behaviors" in out:  # impact reasoner
            text = json.dumps(out)
            row["impact"] = {
                "what_changed": out["what_changed"]["statement"],
                "affected_clients": [c["client_profile"] for c in out["affected_clients"]],
                "failing_behaviors": [{k: b[k] for k in ("previously_valid_behavior", "failure_mode", "likelihood",
                                                        "evidence_basis")} for b in out["failing_behaviors"]],
                "n_direct_evidence": len(out["direct_evidence"]), "n_inferred_impact": len(out["inferred_impact"]),
                "assumptions": out["assumptions"], "missing_context": out["missing_context"],
                "mentions_an_affected_operation": _mentions_operation(text, rec.get("affected_operations") or []),
            }
        elif out:
            row["classifier"] = {k: out.get(k) for k in ("affected_client_behavior", "potential_failure_mode",
                                                         "assumptions", "uncertainty")}
        rows.append(row)

    def tot(key):
        vals = [r["tokens"][key] for r in rows if r["tokens"].get(key) is not None]
        return sum(vals) if vals else 0
    llm_rows = [r for r in rows if r["tokens"]["input_tokens"] is not None]
    lat = sorted(r["latency_s"] for r in rows if r["latency_s"] is not None)
    tokens = {"input": tot("input_tokens"), "cached_input": tot("cache_read_input_tokens"),
              "output": tot("output_tokens"), "reasoning_included_in_output": tot("reasoning_tokens")}
    cost = None
    if prices:
        cost = ((tokens["input"] - tokens["cached_input"]) * prices.get("input", 0)
                + tokens["cached_input"] * prices.get("cached", prices.get("input", 0))
                + tokens["output"] * prices.get("output", 0)) / 1e6
    with_rule = [r for r in rows if r["valid"] and r["rule_baseline"] and r["rule_baseline"]["prediction"]]
    summary = {
        "run": d.name, "status": meta.get("status"), "method": (meta.get("method") or {}).get("type"),
        "provider": (meta.get("model") or {}).get("provider"),
        "requested_model": (meta.get("model") or {}).get("requested_model"),
        "response_models": sorted({r["response_model"] for r in rows if r["response_model"]}),
        "prompt": f"{meta['prompt']['template']}/{meta['prompt']['version']}" if meta.get("prompt") else None,
        "n_records": len(rows), "n_model_calls": len(llm_rows),
        "n_valid": sum(r["valid"] for r in rows),
        "errors_by_kind": dict(Counter(r["error_kind"] for r in rows if r["error_kind"])),
        "evidence_refs_all_valid": all(r["evidence_refs_valid"] is not False for r in rows),
        "prediction_distribution": dict(Counter(r["prediction"] or "ABSTAIN" for r in rows)),
        "agreement_with_rule_baseline": (sum(r["prediction"] == r["rule_baseline"]["prediction"] for r in with_rule)
                                         / len(with_rule)) if with_rule else None,
        "agreement_note": "descriptive only: the rule baseline is not ground truth",
        "tokens": tokens,
        "latency_s": {"mean": sum(lat) / len(lat) if lat else None, "max": lat[-1] if lat else None},
        "approx_cost_usd": cost,
        "cost_note": None if prices else "pass --usd-per-mtok-input/--usd-per-mtok-output (current provider prices)",
    }
    return {"summary": summary, "records": rows}


def to_text(res: dict[str, Any]) -> str:
    s = res["summary"]
    lines = [f"Run {s['run']}  status={s['status']}  method={s['method']}  provider={s['provider']}",
             f"  requested model: {s['requested_model']}  answered by: {s['response_models']}  prompt: {s['prompt']}",
             f"  valid {s['n_valid']}/{s['n_records']}  errors {s['errors_by_kind'] or '{}'}  "
             f"evidence refs all valid: {s['evidence_refs_all_valid']}",
             f"  predictions {s['prediction_distribution']}  agreement with rule baseline: "
             f"{s['agreement_with_rule_baseline']} ({s['agreement_note']})",
             f"  tokens {s['tokens']}  latency mean {s['latency_s']['mean']}s max {s['latency_s']['max']}s",
             f"  approx cost USD: {s['approx_cost_usd'] if s['approx_cost_usd'] is not None else s['cost_note']}", ""]
    for r in res["records"]:
        lines.append(f"- {r['change_id']}  [{r['api_identity']}] {r['change_type']} / {r['direction']}  "
                     f"ops={r['n_affected_operations']} {r['affected_operations_sample']}")
        if not r["valid"]:
            lines.append(f"    INVALID {r['error_kind']}: {r['error']}")
            for e in (r["validation_errors"] or [])[:5]:
                lines.append(f"      - {e}")
            continue
        rb = r["rule_baseline"] or {}
        lines.append(f"    prediction {r['prediction']} (confidence {r['confidence']})"
                     f"{'  path=' + r['path'] if r.get('path') else ''}   rule baseline: {rb.get('prediction')} "
                     f"[{rb.get('rule')}]")
        lines.append(f"    evidence cited {r['evidence_cited']}  valid={r['evidence_refs_valid']}")
        lines.append(f"    rationale: {r['rationale']}")
        if "impact" in r:
            im = r["impact"]
            lines.append(f"    what changed: {im['what_changed']}")
            lines.append(f"    clients: {im['affected_clients']}")
            for b in im["failing_behaviors"]:
                lines.append(f"    failing [{b['likelihood']}, {b['evidence_basis']}]: {b['previously_valid_behavior']}"
                             f" -> {b['failure_mode']}")
            lines.append(f"    mentions an affected operation: {im['mentions_an_affected_operation']}  "
                         f"missing context: {im['missing_context']}")
        elif "classifier" in r:
            c = r["classifier"]
            lines.append(f"    client behavior: {c['affected_client_behavior']}  failure: {c['potential_failure_mode']}")
            lines.append(f"    uncertainty: {c['uncertainty']}")
        lines.append(f"    tokens {r['tokens']}  latency {r['latency_s']:.2f}s" if r["latency_s"] is not None else "")
    return "\n".join(lines) + "\n"
