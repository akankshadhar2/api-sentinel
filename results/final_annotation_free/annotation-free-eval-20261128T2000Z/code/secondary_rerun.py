"""Tables for the DATASET-CORRECTION RERUN of the secondary synthetic evaluation (Sriya's records at 02b4beb).

Not tuning: same frozen rules-v1, prompt impact_reasoning/v3, model gpt-4.1-2025-04-14 and the same metric code as the
original secondary evaluation (it imports evaluate.py's functions). Only the input records changed (4 of 23;
labels and specs unchanged). The original secondary tables (tables/synthetic_secondary_*.csv) are left untouched.
Writes tables/synthetic_secondary_02b4beb_*.csv and secondary_rerun_02b4beb_metrics.json. Deterministic.

    python code/secondary_rerun.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evaluate as ev  # noqa: E402  (same metrics, bootstrap, McNemar, error categories)

E = ev.EXP
SNAP = E / "inputs_02b4beb/data/synthetic/v0.1"
SEV = {"ERR": "BREAKING", "WARN": "POTENTIALLY_BREAKING", "INFO": "NON_BREAKING"}
METHODS = {"rules_v1": "pred_rules", "llm_impact_v3": "pred_llm", "documented_oasdiff_level": "pred_documented_severity"}


def rows_for(rules_pat: str, llm_pat: str, records: Path, labels: Path) -> list[dict]:
    rules = {r["change_id"]: r for r in ev.jl(ev.one(rules_pat) / "predictions.jsonl")}
    llm = {r["change_id"]: r for r in ev.jl(ev.one(llm_pat) / "predictions.jsonl")}
    recs = {r["change_id"]: r for r in ev.jl(records)}
    gold = {r["change_id"]: r["provisional_label"] for r in ev.jl(labels)}
    out = []
    for cid in sorted(gold):
        out.append({"case": cid.split("#")[0], "gold": gold[cid], "rule_id": recs[cid]["rule_id"],
                    "tool_severity": recs[cid].get("tool_severity"),
                    "pred_rules": rules[cid].get("predicted_label"), "pred_llm": llm[cid].get("predicted_label"),
                    "pred_documented_severity": SEV.get(recs[cid].get("tool_severity")),
                    "llm_error_kind": llm[cid].get("error_kind"),
                    **ev.evidence_profile((llm[cid].get("details") or {}).get("structured_output"))})
    return out


def main() -> int:
    old = rows_for("synthetic-records-rules_v1-*", "synthetic-records-llm_impact_v3-*",
                   E / "inputs/data/synthetic/v0.1/records.jsonl", E / "inputs/data/synthetic/v0.1/labels_provisional.jsonl")
    new = rows_for("synthetic-records-02b4beb-rules_v1-*", "synthetic-records-02b4beb-llm_impact_v3-*",
                   SNAP / "records.jsonl", SNAP / "labels_provisional.jsonl")
    assert [r["gold"] for r in old] == [r["gold"] for r in new], "labels must be unchanged between snapshots"
    for r in new:
        for k, col in METHODS.items():
            r[f"cat_{k}"] = ev.error_category(r["gold"], r[col])
    m_old, m_new = ev.method_metrics(old, METHODS), ev.method_metrics(new, METHODS)
    mc = ev.mcnemar_table(new, METHODS)

    ev.write_csv("synthetic_secondary_02b4beb_per_case.csv", new)
    ev.write_csv("synthetic_secondary_02b4beb_main.csv", [
        {"method": k, "n": m["n"], "coverage": m["coverage"], "accuracy": round(m["accuracy"], 3),
         "accuracy_ci95": m["bootstrap"]["accuracy_ci95"], "macro_precision": round(m["macro"]["precision"], 3),
         "macro_recall": round(m["macro"]["recall"], 3), "macro_f1": round(m["macro"]["f1"], 3),
         "macro_f1_ci95": m["bootstrap"]["macro_f1_ci95"], "breaking_precision": round(m["binary"]["precision"], 3),
         "breaking_recall": round(m["binary"]["recall"], 3), "breaking_f1": round(m["binary"]["f1"], 3)}
        for k, m in m_new.items()])
    ev.write_csv("synthetic_secondary_02b4beb_per_class.csv", [
        {"method": k, "class": c, "precision": round(v["precision"], 3), "recall": round(v["recall"], 3),
         "f1": round(v["f1"], 3), "support": v["support"]} for k, m in m_new.items() for c, v in m["per_class"].items()])
    ev.write_csv("synthetic_secondary_02b4beb_confusion.csv", [
        {"method": k, "gold": g, **{f"pred_{ev.SHORT.get(c, c)}": n for c, n in zip(m["confusion_matrix"]["cols_predicted"], row)}}
        for k, m in m_new.items() for g, row in zip(m["confusion_matrix"]["rows_gold"], m["confusion_matrix"]["matrix"])])
    ev.write_csv("synthetic_secondary_02b4beb_mcnemar.csv", mc)
    ev.write_csv("synthetic_secondary_old_vs_02b4beb.csv", [
        {"method": k, "accuracy_old": round(m_old[k]["accuracy"], 3), "accuracy_new": round(m_new[k]["accuracy"], 3),
         "macro_f1_old": round(m_old[k]["macro"]["f1"], 3), "macro_f1_new": round(m_new[k]["macro"]["f1"], 3),
         "coverage_old": m_old[k]["coverage"], "coverage_new": m_new[k]["coverage"]} for k in METHODS])
    changed = []
    for o, n in zip(old, new):
        diffs = {k: (o[c], n[c]) for k, c in METHODS.items() if o[c] != n[c]}
        if diffs or o["rule_id"] != n["rule_id"] or o["tool_severity"] != n["tool_severity"]:
            changed.append({"case": n["case"], "gold": n["gold"],
                            "record_changed_rule_or_severity": o["rule_id"] != n["rule_id"] or o["tool_severity"] != n["tool_severity"],
                            "rule_id_old": o["rule_id"], "rule_id_new": n["rule_id"],
                            "tool_severity_old": o["tool_severity"], "tool_severity_new": n["tool_severity"],
                            **{f"{k}_old": v[0] for k, v in diffs.items()}, **{f"{k}_new": v[1] for k, v in diffs.items()}})
    (E / "secondary_rerun_02b4beb_metrics.json").write_text(json.dumps(
        {"note": "Dataset-correction rerun of the SECONDARY synthetic evaluation (Sriya 02b4beb). Not tuning.",
         "old_ad731f7": m_old, "new_02b4beb": m_new, "mcnemar_new": mc, "changed_cases": changed}, indent=1, default=str) + "\n")
    for k in METHODS:
        print(f"{k:26} acc {m_old[k]['accuracy']:.3f} -> {m_new[k]['accuracy']:.3f}  macro-F1 {m_old[k]['macro']['f1']:.3f} -> "
              f"{m_new[k]['macro']['f1']:.3f}  cov {m_old[k]['coverage']} -> {m_new[k]['coverage']}  CI(acc) {m_new[k]['bootstrap']['accuracy_ci95']}")
    print("McNemar (new):", [(x["method_a"], x["method_b"], x["a_right_b_wrong"], x["a_wrong_b_right"], x["exact_mcnemar_p"]) for x in mc])
    print("changed cases:", json.dumps(changed, indent=0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
