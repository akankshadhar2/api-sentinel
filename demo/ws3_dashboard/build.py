"""Build the data file of the Workstream 3 results dashboard.

Reads only committed Workstream 3 results (``results/agent/``) and writes ``demo/ws3_dashboard/data.js``, which
``index.html`` loads. No model calls, no network and no files outside this directory are written.

    python demo/ws3_dashboard/build.py
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
RESULTS = ROOT / "results" / "agent"

CONDITIONS = ["baseline", "feedback", "memory", "memory_feedback"]
EXPERIMENTS = [
    {
        "id": "B",
        "model": "gpt-4.1",
        "model_id": "gpt-4.1-2025-04-14",
        "prompt": "test_generation/v2",
        "access": "OpenAI API",
        "run": "agent-gpt41-benchmark-20261204T034905Z-5ae6f4a0",
        "cassette": "results/agent/cassettes/gpt41_benchmark.jsonl",
    },
    {
        "id": "A",
        "model": "Qwen2.5-14B",
        "model_id": "Qwen2.5-14B-Instruct (Q4_K_M) via Ollama",
        "prompt": "test_generation/v1",
        "access": "local GPU",
        "run": "agent-ollama-qwen14b-benchmark-20261130T074120Z-231f7981",
        "cassette": "results/agent/cassettes/ollama_qwen14b_benchmark.jsonl",
    },
]
CONCLUSIVE = {"CONFIRMED_REGRESSION", "COMPATIBLE", "BEHAVIOR_CHANGED"}
OUTCOMES = ["CONFIRMED_REGRESSION", "COMPATIBLE", "BEHAVIOR_CHANGED", "INCONCLUSIVE", "INVALID_TEST",
            "EXECUTION_ERROR"]


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def mcnemar(better: int, worse: int) -> float:
    """Two-sided exact McNemar p-value (binomial test on the discordant pairs)."""
    n = better + worse
    if n == 0:
        return 1.0
    k = min(better, worse)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def short(value, limit: int = 400) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def test_view(v: dict) -> dict:
    t = v.get("test") or {}
    req = t.get("request") or {}
    side = {}
    for ver in ("v1", "v2"):
        r = v.get(ver) or {}
        side[ver] = {
            "status": r.get("status_code"),
            "error": r.get("error"),
            "failed": [a["detail"] for a in r.get("assertion_results") or [] if not a.get("passed")],
        }
    return {
        "title": t.get("title") or v.get("test_id"),
        "category": t.get("category"),
        "outcome": v.get("outcome"),
        "method": req.get("method"),
        "path": req.get("path"),
        "params": {k: req[k] for k in ("path_params", "query_params") if req.get(k)},
        "body": short(req["body"], 300) if req.get("body") is not None else None,
        "assertions": [
            {"kind": a.get("kind"), "contract": a.get("contract"),
             "target": a.get("pointer") or a.get("name"),
             "value": short(a["value"], 80) if "value" in a else None}
            for a in t.get("assertions") or []
        ],
        "rationale": short(t.get("rationale") or "", 300),
        "evidence": [short(e, 200) for e in (v.get("evidence") or [])[:6]],
        "validation_errors": [short(e, 200) for e in (v.get("validation_errors") or [])[:4]],
        "v1": side["v1"],
        "v2": side["v2"],
    }


def per_change_csv(run: Path) -> dict[str, dict]:
    with (run / "report" / "per_change.csv").open(encoding="utf-8") as fh:
        return {row["change_id"]: row for row in csv.DictReader(fh)}


def build_experiment(exp: dict) -> dict:
    run = RESULTS / exp["run"]
    meta = json.loads((run / "metadata.json").read_text(encoding="utf-8"))
    pcsv = per_change_csv(run)
    conditions, changes, rounds = {}, {}, []
    for cond in CONDITIONS:
        m = json.loads((run / cond / "metrics.json").read_text(encoding="utf-8"))
        det = m["regression_detection"]
        conditions[cond] = {
            "tp": det["tp"], "fp": det["fp"], "fn": det["fn"], "tn": det["tn"],
            "recall": det["recall"], "precision": det["precision"], "f1": det["f1"],
            "fpr": det["false_positive_rate"],
            "first_valid": m["validity"]["first_attempt_valid_rate"],
            "final_valid": m["validity"]["valid_rate"],
            "inconclusive": m["validity"]["inconclusive_rate"],
            "coverage": m["coverage"]["change_coverage"],
            "compat_coverage": m["coverage"]["compatibility_test_coverage"],
            "recovered": m.get("agent", {}).get("tests_recovered_by_feedback"),
            "hit_rate": m.get("agent", {}).get("memory_hit_rate"),
            "top_sim": m.get("agent", {}).get("mean_top_similarity"),
            "tests": m["validity"]["tests_generated"],
        }
        # round as the report does (Python rounding), so both show identical figures
        conditions[cond] = {k: round(v, 3) if isinstance(v, float) else v for k, v in conditions[cond].items()}
        per_round: dict[int, Counter] = {}
        for row in read_jsonl(run / cond / "changes.jsonl"):
            cid = row["change_id"]
            agent = row.get("agent") or {}
            for i, outs in enumerate(agent.get("round_outcomes") or []):
                per_round.setdefault(i + 1, Counter()).update(outs)
            c = changes.setdefault(cid, {
                "id": cid, "case": row["case_id"], "type": row["change_type"],
                "regression": bool(row["seeded_regression"]), "conditions": {},
            })
            p = pcsv[cid]
            c["conditions"][cond] = {
                "detected": p[f"{cond}_detected"] == "True",
                "covered": p[f"{cond}_covered"] == "True",
                "rounds": agent.get("rounds", 1),
                "recovered": agent.get("recovered_by_feedback", 0),
                "hits": [{"id": h["change_id"], "type": h.get("change_type"), "score": h["score"]}
                         for h in agent.get("memory_hits") or []],
                "tests": [test_view(v) for v in row.get("verdicts") or []],
                "error": short(row["generation"]["error"], 300) if row.get("generation", {}).get("error") else None,
            }
        for rnd, cnt in sorted(per_round.items()):
            if cond == "feedback" and rnd == 1:
                continue  # identical to the baseline's first round
            total = sum(cnt.values())
            rounds.append({"condition": cond, "round": rnd, "tests": total,
                           **{o: cnt.get(o, 0) for o in OUTCOMES},
                           "conclusive_share": round(sum(cnt[o] for o in CONCLUSIVE) / total, 3) if total else 0})
    stats = []
    ordered = sorted(changes.values(), key=lambda c: c["id"])
    for cond in CONDITIONS[1:]:
        for outcome, key in (("Detection correct", "detected"), ("Covered", "covered")):
            def ok(c, cn):
                v = c["conditions"][cn][key]
                return v == c["regression"] if key == "detected" else v
            better = sum(1 for c in ordered if ok(c, cond) and not ok(c, "baseline"))
            worse = sum(1 for c in ordered if ok(c, "baseline") and not ok(c, cond))
            stats.append({"condition": cond, "outcome": outcome, "better": better, "worse": worse,
                          "p": round(mcnemar(better, worse), 3)})
    return {
        **{k: exp[k] for k in ("id", "model", "model_id", "prompt", "access", "cassette")},
        "run": f"results/agent/{exp['run']}",
        "benchmark_hash": meta["benchmark"].get("sha256", "")[:12] or meta["benchmark"].get("hash", ""),
        "git_commit": (meta.get("git") or {}).get("commit", "")[:7],
        "conditions": conditions,
        "changes": ordered,
        "rounds": rounds,
        "stats": stats,
    }


def build_retrieval() -> dict:
    out = {"summary": [], "queries": []}
    for excl in ("pair", "path"):
        for k in (1, 3, 5):
            s = json.loads((RESULTS / "retrieval" / f"retrieval_{excl}_k{k}.json").read_text(encoding="utf-8"))
            summ = s["summary"]
            out["summary"].append({"exclusion": excl, "k": k,
                                   **{f"{lvl}_{m}": round(summ[lvl][m], 3) for lvl in ("type", "family")
                                      for m in ("precision_at_k", "hit_at_k", "mrr", "random_precision")}})
            if excl == "pair" and k == 3:
                for q in s["queries"]:
                    out["queries"].append({
                        "id": q["change_id"], "type": q["change_type"],
                        "retrieved": [{"id": r[0], "type": r[1], "score": r[2]} for r in q["retrieved"]],
                        "type_answerable": q["type"]["answerable"],
                        "family_precision": q.get("family", {}).get("precision"),
                    })
    return out


def build_data() -> dict:
    return {"experiments": [build_experiment(e) for e in EXPERIMENTS], "retrieval": build_retrieval(),
            "conditions": CONDITIONS}


def data_js(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return ("// Generated by demo/ws3_dashboard/build.py from results/agent/. Do not edit by hand.\n"
            f"window.WS3_DATA = {payload};\n")


def main() -> None:
    target = HERE / "data.js"
    with target.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(data_js(build_data()))
    shown = target.relative_to(ROOT) if target.is_relative_to(ROOT) else target
    print(f"wrote {shown} ({target.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
