"""Compute every table, metric and analysis record of the annotation-free evaluation from the run records.

Implements ../EVALUATION_SCOPE.md exactly (unit, max aggregation, abstention rules, no-change rule, statistics).
Reads only files under ../runs, ../inputs and the committed dev runs; writes ../tables, ../records, ../metrics.json.
Deterministic (bootstrap seed 13). Run with the project venv:  python code/evaluate.py
"""

from __future__ import annotations

import csv
import glob
import gzip
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

import yaml

EXP = Path(__file__).resolve().parents[1]
ROOT = EXP.parents[2]
sys.path.insert(0, str(ROOT / "src"))
from api_sentinel.experiments.compare import mcnemar_exact  # noqa: E402
from api_sentinel.experiments.metrics import classification_metrics  # noqa: E402

LABELS = ["BREAKING", "POTENTIALLY_BREAKING", "NON_BREAKING"]
RANK = {"BREAKING": 0, "POTENTIALLY_BREAKING": 1, "NON_BREAKING": 2}
SHORT = {"BREAKING": "B", "POTENTIALLY_BREAKING": "PB", "NON_BREAKING": "NB", None: "-"}
TABLES, RECORDS = EXP / "tables", EXP / "records"


def one(pattern: str) -> Path:
    hits = sorted(glob.glob(str(EXP / "runs" / pattern)))
    if len(hits) != 1:
        raise SystemExit(f"expected exactly one run for {pattern}, found {hits}")
    return Path(hits[0])


def jl(path: Path) -> list[dict]:
    op = gzip.open if str(path).endswith(".gz") else open
    with op(path, "rt") as fh:
        return [json.loads(x) for x in fh if x.strip()]


def write_csv(name: str, rows: list[dict]) -> None:
    TABLES.mkdir(exist_ok=True)
    with open(TABLES / name, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def most_severe(labels: list) -> str | None:
    labels = [x for x in labels if x]
    return min(labels, key=RANK.get) if labels else None


def bootstrap(gold, pred, n=1000, seed=13):
    rng, idx = random.Random(seed), list(range(len(gold)))
    acc, mf1 = [], []
    for _ in range(n):
        s = [rng.choice(idx) for _ in idx]
        m = classification_metrics([gold[i] for i in s], [pred[i] for i in s], LABELS, "BREAKING")
        acc.append(m["accuracy"]); mf1.append(m["macro"]["f1"])
    q = lambda v: [round(sorted(v)[int(0.025 * n)], 3), round(sorted(v)[int(0.975 * n) - 1], 3)]
    return {"accuracy_ci95": q(acc), "macro_f1_ci95": q(mf1), "resamples": n, "seed": seed}


def kappa(a: list, b: list) -> float | None:
    pairs = [(x, y) for x, y in zip(a, b) if x and y]
    n = len(pairs)
    if not n:
        return None
    po = sum(x == y for x, y in pairs) / n
    ca, cb = Counter(x for x, _ in pairs), Counter(y for _, y in pairs)
    pe = sum(ca[k] * cb[k] for k in LABELS) / n ** 2
    return round((po - pe) / (1 - pe), 3) if pe < 1 else None


def evidence_profile(impact: dict | None) -> dict:
    if not impact:
        return {}
    fb = impact.get("failing_behaviors") or []
    return {"llm_confidence": impact.get("confidence"),
            "n_failing_behaviors": len(fb),
            "fb_direct_affects_all": sum(1 for b in fb if b["evidence_basis"] == "direct_specification_evidence"
                                         and b["likelihood"] == "affects_all_clients_using_it"),
            "fb_inferred_depends": sum(1 for b in fb if b["evidence_basis"] == "inferred_client_impact"
                                       and b["likelihood"] == "depends_on_client_behavior"),
            "fb_unlikely": sum(1 for b in fb if b["likelihood"] == "unlikely"),
            "n_missing_context": len(impact.get("missing_context") or []),
            "n_assumptions": len(impact.get("assumptions") or [])}


# =========================================================================== A. synthetic benchmark

def gold_cases() -> dict[str, dict]:
    out = {}
    for f in sorted((EXP / "inputs/benchmark/v0.1/cases").glob("*/case.yaml")):
        d = yaml.safe_load(f.read_text())
        (ch,) = d["changes"]
        r = ch["record"]
        out[d["case_id"]] = {"gold": r["gold_label"], "change_type_gold": r["change_type"], "rule_gold": r["rule_id"],
                             "operation": f"{r['operation']['method']} {r['operation']['path']}",
                             "seeded_regression": ch["seeded_regression"], "title": d["title"]}
    return out


def synthetic_primary(gold: dict) -> tuple[list[dict], dict]:
    run = one("synthetic-e2e-analyze-v3-*")
    rows, per_change = [], []
    for case, g in gold.items():
        res = [r for r in jl(run / case / "results.jsonl") if r["scope"] == "contract"]
        rules = [r["rules"].get("label") for r in res]
        sev = [r["severity_baseline"]["label"] for r in res]
        llm = [r["llm_impact"]["label"] if r["llm_impact"]["status"] == "accepted" else None for r in res]
        fused = [r["label"] for r in res]                        # analyze's label: LLM if accepted, else rules
        if not res:                                              # no contract change detected -> NON_BREAKING
            p = {"rules": "NON_BREAKING", "severity": "NON_BREAKING", "llm": "NON_BREAKING",
                 "llm_fallback_rules": "NON_BREAKING"}
        else:
            p = {"rules": most_severe(rules), "severity": most_severe(sev), "llm": most_severe(llm),
                 "llm_fallback_rules": most_severe(fused)}
        for r in res:
            per_change.append({"case": case, "gold": g["gold"], "detected_rule_id": r["rule_id"],
                               "change_id": r["change_id"], "rules": r["rules"].get("label"),
                               "rules_rule": r["rules"].get("rule"), "severity": r["severity_baseline"]["label"],
                               "llm_status": r["llm_impact"]["status"], "llm": r["llm_impact"]["label"],
                               "llm_error": (r["llm_impact"].get("error") or "")[:160],
                               **evidence_profile(r.get("impact"))})
        rows.append({"case": case, "gold": g["gold"], "seeded_regression": g["seeded_regression"],
                     "n_detected_contract_changes": len(res),
                     "detected_rule_ids": ";".join(sorted({r["rule_id"] for r in res})),
                     **{f"pred_{k}": v for k, v in p.items()},
                     "llm_accepted": sum(1 for r in res if r["llm_impact"]["status"] == "accepted"),
                     "llm_rejected": sum(1 for r in res if r["llm_impact"]["status"] == "rejected"),
                     "rules_abstained": sum(1 for x in rules if x is None)})
    return rows, {"run": run.name, "per_change": per_change}


def synthetic_secondary(gold: dict) -> list[dict]:
    rules = {r["change_id"]: r for r in jl(one("synthetic-records-rules_v1-*") / "predictions.jsonl")}
    llm = {r["change_id"]: r for r in jl(one("synthetic-records-llm_impact_v3-*") / "predictions.jsonl")}
    recs = {r["change_id"]: r for r in jl(EXP / "inputs/data/synthetic/v0.1/records.jsonl")}
    sevmap = {"ERR": "BREAKING", "WARN": "POTENTIALLY_BREAKING", "INFO": "NON_BREAKING"}
    out = []
    for case, g in gold.items():
        cid = f"{case}#c1"
        out.append({"case": case, "gold": g["gold"], "pred_rules": rules[cid].get("predicted_label"),
                    "pred_llm": llm[cid].get("predicted_label"),
                    "pred_documented_severity": sevmap.get(recs[cid].get("tool_severity")),
                    "llm_error_kind": llm[cid].get("error_kind"),
                    **evidence_profile((llm[cid].get("details") or {}).get("structured_output"))})
    return out


def method_metrics(rows: list[dict], methods: dict[str, str]) -> dict:
    gold = [r["gold"] for r in rows]
    out = {}
    for name, col in methods.items():
        pred = [r[col] for r in rows]
        m = classification_metrics(gold, pred, LABELS, "BREAKING")
        m["coverage"] = round(1 - m["n_abstained"] / m["n"], 3)
        m["bootstrap"] = bootstrap(gold, pred)
        out[name] = m
    return out


def mcnemar_table(rows: list[dict], methods: dict[str, str]) -> list[dict]:
    names, out = list(methods), []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            ca = [r[methods[a]] == r["gold"] for r in rows]
            cb = [r[methods[b]] == r["gold"] for r in rows]
            b_ = sum(1 for x, y in zip(ca, cb) if x and not y)
            c_ = sum(1 for x, y in zip(ca, cb) if y and not x)
            out.append({"method_a": a, "method_b": b, "a_right_b_wrong": b_, "a_wrong_b_right": c_,
                        "exact_mcnemar_p": round(mcnemar_exact(b_, c_), 4), "n": len(rows),
                        "note": "exploratory, n=23, no multiplicity correction"})
    return out


def error_category(gold: str, pred: str | None) -> str:
    if pred is None:
        return "abstained"
    if gold == pred:
        return "correct"
    if RANK[pred] < RANK[gold]:
        return f"over-severe ({SHORT[gold]}->{SHORT[pred]})"
    return f"under-severe ({SHORT[gold]}->{SHORT[pred]})"


# =========================================================================== C. development validation

def dev_validation() -> list[dict]:
    base = ROOT / "results/change_analysis_dev_openai"
    runs = [("A1", "v1", "change-analysis-llm-impact-dev-openai-20261124T060608Z-2615a2da", "4 dev records"),
            ("A1", "v2", "change-analysis-llm-impact-dev-openai-20261124T061507Z-cb8dc7e4", "same 4 dev records"),
            ("A2", "v2", "change-analysis-llm-impact-dev-openai-v2-20261128T011529Z-2a9bb40c", "30 dev records"),
            ("A2", "v3", "change-analysis-llm-impact-dev-openai-v3-20261128T011529Z-046d2c0e", "30 dev records")]
    out = []
    for amend, ver, run, scope in runs:
        P = jl(base / run / "predictions.jsonl")
        valid = sum(1 for p in P if p.get("predicted_label"))
        errs = Counter(((p.get("details") or {}).get("validation_errors") or [p.get("error") or ""])[0][:70]
                       for p in P if not p.get("predicted_label"))
        out.append({"amendment": amend, "prompt": f"impact_reasoning/{ver}", "run": run, "records": scope,
                    "n": len(P), "valid": valid, "validity": round(valid / len(P), 3),
                    "labels": json.dumps(dict(Counter(p.get("predicted_label") for p in P if p.get("predicted_label")))),
                    "invalid_reasons": json.dumps(dict(errs))})
    for f in sorted((ROOT / "tests/fixtures/llm/a2").glob("*.json")):
        d = json.loads(f.read_text())
        out.append({"amendment": "A2 (C1)", "prompt": d["prompt"], "run": d["request_id"],
                    "records": f"fixture {d['fixture']}", "n": 1, "valid": int(d["status"] == "accepted"),
                    "validity": float(d["status"] == "accepted"), "labels": "",
                    "invalid_reasons": json.dumps(d["validation_errors"])})
    return out


# =========================================================================== D. real API pilot

def pilot() -> dict:
    pop_run = one("pilot-population-rules-severity-*")
    pop = jl(pop_run / "predictions.jsonl.gz")
    llm_eval = {r["change_id"]: r for r in jl(one("pilot-eval_unlabeled-llm_impact_v3-2*") / "predictions.jsonl")}
    # Completion merge (added 2026-11-28, REPRODUCE.md step 2b): the main run's 20 rate_limit rows ("no credits
    # remaining", the call never reached the model) are replaced by the completion run. Only those rows; anything else
    # (duplicates, unexpected ids, a non-rate_limit row being replaced) aborts.
    comp = jl(one("pilot-eval_unlabeled-llm_impact_v3-completion-*") / "predictions.jsonl")
    pending = {c for c, r in llm_eval.items() if r.get("error_kind") == "rate_limit"}
    ids = [r["change_id"] for r in comp]
    if len(ids) != len(set(ids)) or set(ids) != pending:
        raise SystemExit(f"completion run does not match the {len(pending)} rate-limited records exactly")
    llm_eval.update({r["change_id"]: {**r, "merged_from": "completion_run"} for r in comp})
    llm_dev = {r["change_id"]: r for r in jl(ROOT / "results/change_analysis_dev_openai/"
                                             "change-analysis-llm-impact-dev-openai-v3-20261128T011529Z-046d2c0e/predictions.jsonl")}
    recs = {r["change_id"]: r for r in jl(ROOT / "data/analysis/pilot_v0.1/eval_unlabeled.jsonl")}
    recs.update({r["change_id"]: {**r, "sample_set": "dev"} for r in jl(ROOT / "data/analysis/pilot_v0.1/dev.jsonl")})
    popd = {r["change_id"]: r for r in pop}

    # population descriptives (rules + severity, all 2,318)
    per_pair = defaultdict(Counter)
    for r in pop:
        per_pair[r["pair_id"]]["n"] += 1
        per_pair[r["pair_id"]]["rules_" + SHORT[r["rules"]["label"]]] += 1
        per_pair[r["pair_id"]]["sev_" + SHORT[r["severity"]["label"]]] += 1
        per_pair[r["pair_id"]]["agree"] += r["rules"]["label"] == r["severity"]["label"]
    pair_rows = [{"pair_id": p, "n_contract_changes": c["n"],
                  **{f"rules_{s}": c[f"rules_{s}"] for s in ("B", "PB", "NB")},
                  **{f"severity_{s}": c[f"sev_{s}"] for s in ("B", "PB", "NB")},
                  "rules_severity_agreement": round(c["agree"] / c["n"], 3)} for p, c in sorted(per_pair.items())]
    ctype = Counter(r["change_type"] or "unmapped (None)" for r in pop)
    cross_pop = Counter((r["rules"]["label"], r["severity"]["label"]) for r in pop)

    # sample: three methods
    sample = []
    for cid, rec in recs.items():
        src = llm_dev.get(cid) if rec["sample_set"] == "dev" else llm_eval.get(cid)
        p = popd[cid]
        so = (src.get("details") or {}).get("structured_output") if src else None
        sample.append({"change_id": cid, "pair_id": rec["pair_id"], "api_identity": rec["api_identity"],
                       "sample_set": rec["sample_set"], "design_weight": rec.get("design_weight"),
                       "rule_id": p["rule_id"], "change_type": p["change_type"],
                       "rules": p["rules"]["label"], "rules_rule": p["rules"]["rule"],
                       "rules_confidence": p["rules"]["confidence"], "severity": p["severity"]["label"],
                       "llm": src.get("predicted_label") if src else None,
                       "llm_status": ("accepted" if src and src.get("predicted_label") else
                                      (src.get("error_kind") if src else "not_run")),
                       "llm_error": ((src.get("details") or {}).get("validation_errors") or [src.get("error") or ""])[0][:160]
                       if src and not src.get("predicted_label") else "",
                       "llm_what_changed": (so or {}).get("what_changed", {}).get("statement", ""),
                       "llm_missing_context": " | ".join((so or {}).get("missing_context", [])[:2]),
                       **evidence_profile(so),
                       "evidence_missing": ";".join(p["evidence_missing"])})
    return {"population_run": pop_run.name, "population": pop, "pair_rows": pair_rows, "change_types": ctype,
            "cross_pop": cross_pop, "sample": sample}


def dist(rows, key, weight=None):
    c = Counter()
    for r in rows:
        c[r[key]] += (r[weight] if weight else 1)
    tot = sum(c.values())
    return {SHORT.get(k, str(k)): round(v / tot, 3) for k, v in c.items()} if tot else {}


# =========================================================================== main

def main() -> int:
    RECORDS.mkdir(exist_ok=True)
    metrics: dict = {"scope": "EVALUATION_SCOPE.md", "labels": LABELS}

    # ---- A. synthetic
    gold = gold_cases()
    prim, prim_extra = synthetic_primary(gold)
    sec = synthetic_secondary(gold)
    pm = {"rules_v1": "pred_rules", "oasdiff_severity": "pred_severity", "llm_impact_v3": "pred_llm",
          "llm_v3_with_rules_fallback": "pred_llm_fallback_rules"}
    sm = {"rules_v1": "pred_rules", "llm_impact_v3": "pred_llm", "documented_oasdiff_level": "pred_documented_severity"}
    metrics["synthetic_primary"] = {"run": prim_extra["run"], "n_cases": len(prim),
                                    "gold_distribution": dict(Counter(r["gold"] for r in prim)),
                                    "methods": method_metrics(prim, pm),
                                    "mcnemar": mcnemar_table(prim, {k: v for k, v in pm.items()
                                                                    if k != "llm_v3_with_rules_fallback"})}
    metrics["synthetic_secondary"] = {"n_cases": len(sec), "methods": method_metrics(sec, sm),
                                      "mcnemar": mcnemar_table(sec, sm)}
    for r in prim:
        for k, col in pm.items():
            r[f"cat_{k}"] = error_category(r["gold"], r[col])
    for r in sec:
        for k, col in sm.items():
            r[f"cat_{k}"] = error_category(r["gold"], r[col])
    write_csv("synthetic_primary_per_case.csv", prim)
    write_csv("synthetic_primary_per_detected_change.csv", prim_extra["per_change"])
    write_csv("synthetic_secondary_per_case.csv", sec)
    for tag, block in (("primary", metrics["synthetic_primary"]), ("secondary", metrics["synthetic_secondary"])):
        write_csv(f"synthetic_{tag}_main.csv", [
            {"method": k, "n": m["n"], "coverage": m["coverage"], "accuracy": round(m["accuracy"], 3),
             "accuracy_ci95": m["bootstrap"]["accuracy_ci95"], "macro_precision": round(m["macro"]["precision"], 3),
             "macro_recall": round(m["macro"]["recall"], 3), "macro_f1": round(m["macro"]["f1"], 3),
             "macro_f1_ci95": m["bootstrap"]["macro_f1_ci95"],
             "breaking_precision": round(m["binary"]["precision"], 3), "breaking_recall": round(m["binary"]["recall"], 3),
             "breaking_f1": round(m["binary"]["f1"], 3)} for k, m in block["methods"].items()])
        write_csv(f"synthetic_{tag}_per_class.csv", [
            {"method": k, "class": c, "precision": round(v["precision"], 3), "recall": round(v["recall"], 3),
             "f1": round(v["f1"], 3), "support": v["support"]}
            for k, m in block["methods"].items() for c, v in m["per_class"].items()])
        write_csv(f"synthetic_{tag}_confusion.csv", [
            {"method": k, "gold": g, **{f"pred_{SHORT.get(c, c)}": n for c, n in zip(m["confusion_matrix"]["cols_predicted"], row)}}
            for k, m in block["methods"].items() for g, row in zip(m["confusion_matrix"]["rows_gold"], m["confusion_matrix"]["matrix"])])
        write_csv(f"synthetic_{tag}_mcnemar.csv", block["mcnemar"])

    # synthetic error analysis (categorized)
    err = []
    for r in prim:
        for k in ("rules_v1", "oasdiff_severity", "llm_impact_v3"):
            if r[f"cat_{k}"] != "correct":
                err.append({"source": "synthetic_primary", "case": r["case"], "method": k, "gold": r["gold"],
                            "pred": r[pm[k]], "category": r[f"cat_{k}"], "detected_rule_ids": r["detected_rule_ids"]})
        lc, rc = r["cat_llm_impact_v3"] == "correct", r["cat_rules_v1"] == "correct"
        if lc != rc:
            err.append({"source": "synthetic_primary", "case": r["case"], "method": "llm_vs_rules",
                        "gold": r["gold"], "pred": f"llm={SHORT[r['pred_llm']]} rules={SHORT[r['pred_rules']]}",
                        "category": "llm_right_rules_wrong" if lc else "rules_right_llm_wrong",
                        "detected_rule_ids": r["detected_rule_ids"]})
    with open(RECORDS / "synthetic_error_analysis.jsonl", "w") as fh:
        for e in err:
            fh.write(json.dumps(e) + "\n")

    # LLM reliability
    rel = []
    pc = prim_extra["per_change"]
    rel.append({"source": "synthetic primary (per detected change)", "n_calls": len(pc),
                **{s: sum(1 for x in pc if x["llm_status"] == s) for s in ("accepted", "rejected", "refused", "error")},
                "fallback_to_rules": sum(1 for x in pc if x["llm_status"] != "accepted"), "not_run_no_api_credits": 0})
    rel.append({"source": "synthetic secondary (records)", "n_calls": len(sec),
                "accepted": sum(1 for x in sec if x["pred_llm"]), "rejected": sum(1 for x in sec if x["llm_error_kind"] == "invalid_response"),
                "refused": sum(1 for x in sec if x["llm_error_kind"] == "refusal"),
                "error": sum(1 for x in sec if x["llm_error_kind"] not in (None, "invalid_response", "refusal")),
                "fallback_to_rules": "n/a", "not_run_no_api_credits": 0})

    # ---- C. dev validation
    dv = dev_validation()
    write_csv("dev_validation_prompts.csv", dv)
    metrics["dev_validation"] = dv

    # ---- D. pilot
    P = pilot()
    write_csv("pilot_per_pair.csv", P["pair_rows"])
    write_csv("pilot_change_types.csv", [{"change_type": k, "n": v, "share": round(v / len(P["population"]), 3)}
                                         for k, v in P["change_types"].most_common()])
    write_csv("pilot_population_rules_vs_severity.csv", [
        {"rules": SHORT[a], **{f"severity_{SHORT[b]}": P["cross_pop"][(a, b)] for b in LABELS}} for a in LABELS])
    S = P["sample"]
    write_csv("pilot_sample_210_three_methods.csv", S)
    stat = Counter(r["llm_status"] for r in S)
    # rate_limit = "429 You have no credits remaining": the call never reached the model (billing), so these records
    # are NOT RUN, not model failures; they are excluded from n_calls and from all reliability rates.
    rel.append({"source": "pilot sample (30 dev + 180 sampled)", "n_calls": len(S) - stat["rate_limit"],
                "accepted": stat["accepted"], "rejected": stat["invalid_response"], "refused": stat["refusal"],
                "error": len(S) - stat["rate_limit"] - stat["accepted"] - stat["invalid_response"] - stat["refusal"],
                "fallback_to_rules": "n/a (runner semantics: no fallback)",
                "not_run_no_api_credits": stat["rate_limit"]})
    write_csv("llm_reliability.csv", rel)
    metrics["llm_reliability"] = rel

    rep = [r for r in S if r["sample_set"] == "representative"]
    tgt = [r for r in S if r["sample_set"] == "targeted"]
    acc_rep = [r for r in rep if r["llm"]]
    desc = {
        "n_pairs": len(P["pair_rows"]), "n_apis": len({r["api_identity"] for r in P["population"]}),
        "n_contract_changes": len(P["population"]),
        "population_rules_distribution": dist(P["population"], "rules_label_flat") if False else
            {SHORT[k]: v for k, v in Counter(r["rules"]["label"] for r in P["population"]).items()},
        "population_severity_distribution": {SHORT[k]: v for k, v in Counter(r["severity"]["label"] for r in P["population"]).items()},
        "population_rules_severity_agreement": round(sum(r["rules"]["label"] == r["severity"]["label"] for r in P["population"]) / len(P["population"]), 3),
        "population_rules_severity_kappa": kappa([r["rules"]["label"] for r in P["population"]], [r["severity"]["label"] for r in P["population"]]),
        "representative_weighted_share": {
            "rules": dist(rep, "rules", "design_weight"), "severity": dist(rep, "severity", "design_weight"),
            "llm_accepted_only": dist(acc_rep, "llm", "design_weight"),
            "note": "Hajek ratio estimates over the 150 representative records (weights sum to 2,318); LLM shares "
                    "condition on accepted outputs. Descriptive, not accuracy."},
        "sample_unweighted": {s: {"n": len(g), "rules": dist(g, "rules"), "severity": dist(g, "severity"),
                                  "llm": dist([r for r in g if r["llm"]], "llm")}
                              for s, g in (("dev", [r for r in S if r["sample_set"] == "dev"]),
                                           ("representative", rep), ("targeted", tgt))},
    }
    agree = []
    for a, b in (("rules", "severity"), ("rules", "llm"), ("severity", "llm")):
        for sname, g in (("all_210", S), ("representative_150", rep), ("targeted_30", tgt), ("dev_30", [r for r in S if r["sample_set"] == "dev"])):
            both = [r for r in g if r[a] and r[b]]
            w = [r for r in both if r["design_weight"]]
            agree.append({"methods": f"{a} vs {b}", "subset": sname, "n_both_labeled": len(both),
                          "agreement": round(sum(r[a] == r[b] for r in both) / len(both), 3) if both else None,
                          "weighted_agreement": round(sum(r["design_weight"] for r in w if r[a] == r[b]) / sum(r["design_weight"] for r in w), 3)
                          if sname == "representative_150" and w else "",
                          "cohen_kappa": kappa([r[a] for r in both], [r[b] for r in both])})
    write_csv("pilot_method_agreement.csv", agree)
    xt = []
    for a, b in (("rules", "llm"), ("severity", "llm"), ("rules", "severity")):
        c = Counter((r[a], r[b]) for r in S if r[a] and r[b])
        for la in LABELS:
            xt.append({"row_method": a, "col_method": b, "row_label": la, **{f"col_{SHORT[lb]}": c[(la, lb)] for lb in LABELS}})
    write_csv("pilot_sample_crosstabs.csv", xt)
    ev = Counter()
    for r in S:
        if r["llm"]:
            ev[(r["llm"], "direct+affects_all" if r.get("fb_direct_affects_all") else
                ("inferred+depends" if r.get("fb_inferred_depends") else "no likely failure"))] += 1
    write_csv("pilot_llm_evidence_basis.csv", [{"llm_label": a, "failing_behavior_profile": b, "n": n} for (a, b), n in sorted(ev.items())])
    conf = Counter((r["llm"], r.get("llm_confidence")) for r in S if r["llm"])
    write_csv("pilot_llm_confidence.csv", [{"llm_label": a, "confidence": b, "n": n} for (a, b), n in sorted(conf.items())])
    desc["agreement"] = agree
    metrics["pilot_descriptive"] = desc

    # pilot disagreement records (categorized; NOT errors: no gold)
    with open(RECORDS / "pilot_disagreements.jsonl", "w") as fh:
        for r in S:
            labs = {m: r[m] for m in ("rules", "severity", "llm")}
            if r["llm"] is None:
                cat = f"llm_not_accepted:{r['llm_status']}"
            elif len(set(labs.values())) == 1:
                cat = "all_agree"
            else:
                cat = "disagree:" + "/".join(f"{m}={SHORT[v]}" for m, v in labs.items())
            fh.write(json.dumps({**r, "category": cat}, ensure_ascii=False) + "\n")
    metrics["pilot_disagreement_categories"] = dict(Counter(
        json.loads(x)["category"].split(":")[0] if not json.loads(x)["category"].startswith("disagree") else json.loads(x)["category"]
        for x in open(RECORDS / "pilot_disagreements.jsonl")).most_common())

    (EXP / "metrics.json").write_text(json.dumps(metrics, indent=1, default=str) + "\n")
    print(json.dumps({"synthetic_primary": {k: {"acc": round(m["accuracy"], 3), "macro_f1": round(m["macro"]["f1"], 3),
                                                 "coverage": m["coverage"]} for k, m in metrics["synthetic_primary"]["methods"].items()},
                      "synthetic_secondary": {k: {"acc": round(m["accuracy"], 3), "macro_f1": round(m["macro"]["f1"], 3),
                                                   "coverage": m["coverage"]} for k, m in metrics["synthetic_secondary"]["methods"].items()},
                      "llm_reliability": rel}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
