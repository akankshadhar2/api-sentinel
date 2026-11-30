"""Compare completed experiment runs on the same records.

    python -m api_sentinel.experiments compare results/<run1> results/<run2> ... [--out comparison.md]

Refuses to compare runs that used different dataset files (SHA-256), splits, record IDs, labeled-ness or experiment
stage, so every approach is compared on identical records under identical evaluation definitions.

Reports per run: method (type, rule-set / baseline version, evidence mode), model (provider, requested and responding
model), prompt (template, version, SHA-256), config SHA-256, git commit and dirty flag, and headline metrics (only
for labeled runs; weighted metrics when the run computed them). Across runs: pairwise prediction agreement and, for
labeled runs, an exact McNemar test on per-record correctness (unweighted; abstentions count as wrong).
"""

from __future__ import annotations

import json
from math import comb
from pathlib import Path
from typing import Any

import yaml

from .metrics import design_rows
from .survey import Design, holm, percentile_ci, rao_wu_multipliers, ratio_estimate, two_sided_t_pvalue
from .runner import ExperimentError, _read_results

PRIMARY_FILE = Path("experiments/primary_comparisons.yaml")


class ComparisonError(ExperimentError):
    pass


def _preds(d: Path) -> dict[str, dict]:
    with open(d / "predictions.jsonl") as fh:
        return {r["change_id"]: r for r in map(json.loads, fh) if r}


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value from discordant counts b (A right, B wrong) and c (A wrong, B right)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = sum(comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)


def approach_key(meta: dict) -> str:
    """Stable approach identifier used by the pre-declared primary comparisons."""
    m = meta.get("method") or {}
    key = m.get("type") or "?"
    if m.get("evidence_mode") == "description_only":
        key += ":no_evidence"
    if m.get("type") == "hybrid_rules_llm":
        key += f":{m.get('hybrid_min_rule_confidence')}"
    return key


def inference_kind(cfg: dict) -> str:
    if cfg["evaluation"].get("weights"):
        return "representative_weighted"
    if "targeted" in str(cfg["dataset"]["split"]):
        return "targeted_unweighted"
    return "unweighted_sample"


def weighted_paired(pa: dict[str, dict], pb: dict[str, dict], cfg: dict, labels: list[str],
                    positive: str) -> dict[str, Any]:
    """Design-based paired comparison of two runs on the SAME representative records and weights."""
    from .metrics import weighted_classification_metrics
    rows_a = design_rows(list(pa.values()))
    rows_b = {r["change_id"]: r for r in design_rows(list(pb.values()))}
    for r in rows_a:
        if r != rows_b[r["change_id"]]:
            raise ComparisonError(f"{r['change_id']}: sampling design differs between the two runs")
    design = Design.from_rows(rows_a)
    ev = cfg["evaluation"]
    ca = [1.0 if pa[i]["correct"] else 0.0 for i in design.ids]
    cb = [1.0 if pb[i]["correct"] else 0.0 for i in design.ids]
    d = ratio_estimate(design, [x - y for x, y in zip(ca, cb)], ev["confidence"])
    if d["se"] > 0 and design.df > 0:
        t = d["estimate"] / d["se"]
        p = two_sided_t_pvalue(t, design.df)
    else:
        t, p = None, None  # census strata only (no sampling variance) or degenerate: difference is exact
    gold = [pa[i]["gold_label"] for i in design.ids]
    preda = [pa[i]["predicted_label"] for i in design.ids]
    predb = [pb[i]["predicted_label"] for i in design.ids]

    def deltas(w):
        ma = weighted_classification_metrics(gold, preda, w, labels, positive)
        mb = weighted_classification_metrics(gold, predb, w, labels, positive)
        return {"accuracy": ma["accuracy"] - mb["accuracy"], "macro_f1": ma["macro"]["f1"] - mb["macro"]["f1"],
                "binary_f1": ma["binary"]["f1"] - mb["binary"]["f1"]}

    point = deltas(design.weights)
    reps: dict[str, list[float]] = {k: [] for k in point}
    for mult in rao_wu_multipliers(design, ev["bootstrap_samples"], cfg["experiment"]["seed"]):
        for k, v in deltas([w * a for w, a in zip(design.weights, mult)]).items():
            reps[k].append(v)
    boot = {}
    for k, vals in reps.items():
        le = sum(v <= 0 for v in vals) / len(vals) if vals else None
        ge = sum(v >= 0 for v in vals) / len(vals) if vals else None
        boot[k] = {"estimate": point[k], "ci": percentile_ci(vals, ev["confidence"]),
                   "approx_p_value": min(1.0, 2 * min(le, ge)) if vals else None}
    return {
        "scope": "Representative set, design-weighted: estimates the difference in the sampling POOL "
                 "(domain: human-labeled records).",
        "accuracy_difference": {**d, "t": t, "p_value": p,
                                "test": "design-based Wald t-test (paired by record; df = sampled units in "
                                        "non-certainty variance strata minus those strata)"},
        "bootstrap_differences": boot,
        "bootstrap": {"method": "paired Rao-Wu rescaling bootstrap (same replicate weights for both runs)",
                      "replicates": ev["bootstrap_samples"], "seed": cfg["experiment"]["seed"]},
        "design": design.summary(),
    }


def load_primary(path: Path | None) -> list[dict]:
    p = path or PRIMARY_FILE
    if not Path(p).is_file():
        return []
    data = yaml.safe_load(Path(p).read_text()) or {}
    return list(data.get("primary") or [])


def describe_run(d: Path, meta: dict, cfg: dict) -> dict[str, Any]:
    method = meta.get("method") or {}
    model = meta.get("model") or {}
    prompt = meta.get("prompt") or {}
    return {
        "run": d.name,
        "method": method.get("type"),
        "method_version": method.get("ruleset_version") or method.get("version") or method.get("output_schema_version"),
        "ruleset_sha256": method.get("ruleset_sha256"),
        "evidence_mode": method.get("evidence_mode"),
        "approach": approach_key(meta),
        "provider": model.get("provider"),
        "requested_model": model.get("requested_model"),
        "response_models": model.get("response_models"),
        "prompt": f"{prompt['template']}/{prompt['version']}" if prompt else None,
        "prompt_sha256": prompt.get("sha256"),
        "config_sha256": meta.get("config_sha256"),
        "git_commit": (meta.get("git") or {}).get("commit"),
        "git_dirty": (meta.get("git") or {}).get("dirty"),
        "stage": cfg["experiment"].get("stage"),
        "metrics": meta.get("metrics"),
        "n_abstained": (meta.get("metrics") or {}).get("n_abstained"),
    }


def compare(dirs: list[str | Path], primary_file: Path | None = None) -> dict[str, Any]:
    if len(dirs) < 2:
        raise ComparisonError("give at least two results directories")
    runs = []
    for d in map(Path, dirs):
        cfg, meta = _read_results(d)
        runs.append((d, cfg, meta, _preds(d)))
    ref_d, ref_cfg, ref_meta, ref_p = runs[0]
    problems = []
    for d, cfg, meta, p in runs[1:]:
        for what, a, b in (
            ("dataset sha256", ref_meta["dataset"]["sha256"], meta["dataset"]["sha256"]),
            ("dataset split", ref_meta["dataset"]["split"], meta["dataset"]["split"]),
            ("dataset.labeled", ref_cfg["dataset"]["labeled"], cfg["dataset"]["labeled"]),
            ("experiment.stage", ref_cfg["experiment"].get("stage"), cfg["experiment"].get("stage")),
            ("evaluation.weights", ref_cfg["evaluation"].get("weights"), cfg["evaluation"].get("weights")),
        ):
            if a != b:
                problems.append(f"{d.name}: {what} differs from {ref_d.name} ({a!r} vs {b!r})")
        if set(p) != set(ref_p):
            problems.append(f"{d.name}: record IDs differ from {ref_d.name}")
    if problems:
        raise ComparisonError("runs are not comparable: " + "; ".join(problems))

    keys = [approach_key(meta) for _, _, meta, _ in runs]
    if len(set(keys)) != len(keys):
        raise ComparisonError(f"two runs share an approach key {keys}; compare one run per approach")
    labeled = ref_cfg["dataset"]["labeled"]
    kind = inference_kind(ref_cfg) if labeled else "unlabeled"
    labels, positive = ref_cfg["method"]["labels"], ref_cfg["method"]["positive_label"]
    ids = sorted(ref_p)
    pairwise = []
    for i in range(len(runs)):
        for j in range(i + 1, len(runs)):
            (da, _, ma, pa), (db, _, mb, pb) = runs[i], runs[j]
            entry: dict[str, Any] = {
                "a": da.name, "b": db.name, "a_approach": approach_key(ma), "b_approach": approach_key(mb),
                "prediction_agreement": sum(pa[k]["predicted_label"] == pb[k]["predicted_label"] for k in ids) / len(ids),
            }
            if labeled:
                b = sum(pa[k]["correct"] and not pb[k]["correct"] for k in ids)
                c = sum(pb[k]["correct"] and not pa[k]["correct"] for k in ids)
                entry["unweighted"] = {
                    "scope": ("API-balanced sample, unweighted: describes the evaluated records only"
                              if kind == "representative_weighted" else
                              "Targeted (purposive) records, unweighted: NOT population observations"
                              if kind == "targeted_unweighted" else "Evaluated records, unweighted"),
                    "accuracy_difference": (sum(pa[k]["correct"] for k in ids) - sum(pb[k]["correct"] for k in ids))
                    / len(ids),
                    "mcnemar": {"a_right_b_wrong": b, "a_wrong_b_right": c, "p_value_exact": mcnemar_exact(b, c)},
                }
                if kind == "representative_weighted":
                    entry["weighted"] = weighted_paired(pa, pb, ref_cfg, labels, positive)
            pairwise.append(entry)

    primary = load_primary(primary_file)
    family = []
    if labeled and primary:
        by_pair = {frozenset((e["a_approach"], e["b_approach"])): e for e in pairwise}
        pvals = {}
        for pc in primary:
            e = by_pair.get(frozenset((pc["a"], pc["b"])))
            if e is None:
                family.append({**pc, "status": "missing: approach not among the compared runs"})
                continue
            if kind == "representative_weighted":
                p = e["weighted"]["accuracy_difference"]["p_value"]
                test = "weighted design-based t-test (accuracy difference)"
            else:
                p = e["unweighted"]["mcnemar"]["p_value_exact"]
                test = "exact McNemar (unweighted; secondary/descriptive for this set)"
            pvals[pc["id"]] = p
            family.append({**pc, "test": test, "p_value": p, "pair": [e["a"], e["b"]]})
        adj = holm(pvals)
        for f in family:
            if f["id"] in adj:
                f["holm_adjusted_p"] = adj[f["id"]]
    return {
        "n_records": len(ids),
        "dataset": ref_meta["dataset"],
        "labeled": labeled,
        "inference": kind,
        "note": {
            "unlabeled": "unlabeled runs: agreement only; no accuracy/precision/recall/F1",
            "representative_weighted": "weighted results estimate the sampling pool; unweighted results describe the "
                                       "API-balanced sample",
            "targeted_unweighted": "targeted records are purposive: unweighted, never population estimates",
            "unweighted_sample": "unweighted comparison of the evaluated records",
        }[kind],
        "runs": [describe_run(d, meta, cfg) for d, cfg, meta, _ in runs],
        "pairwise": pairwise,
        "primary_comparisons": {"source": str(primary_file or PRIMARY_FILE), "correction": "Holm-Bonferroni",
                                "family": family} if labeled else None,
    }


def to_markdown(res: dict[str, Any]) -> str:
    lines = [f"# Run comparison ({res['dataset']['name']} {res['dataset']['version']} / {res['dataset']['split']}, "
             f"n = {res['n_records']})", ""]
    if res["note"]:
        lines += [f"> {res['note']}", ""]
    metric_keys = sorted({k for r in res["runs"] for k in (r["metrics"] or {})})
    head = ["run", "method", "version", "evidence", "model", "prompt", "commit", "dirty"] + metric_keys
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in res["runs"]:
        vals = [r["run"], r["method"], r["method_version"] or "", r["evidence_mode"] or "",
                r["requested_model"] or "", r["prompt"] or "", (r["git_commit"] or "")[:10], str(r["git_dirty"])]
        vals += [(f"{r['metrics'][k]:.3f}" if isinstance(r["metrics"].get(k), float) else str(r["metrics"].get(k, "")))
                 for k in metric_keys]
        lines.append("| " + " | ".join(vals) + " |")
    wd = next((p["weighted"]["design"] for p in res["pairwise"] if p.get("weighted")), None)
    if wd:
        lines += ["", f"Weighted design: {wd['n_included']} included, {wd['n_excluded_sampled']} sampled but excluded, "
                      f"Kish n_eff = {wd['kish_n_eff']:.1f}, {wd['n_variance_strata']} variance strata "
                      f"({wd['n_certainty_strata']} certainty, {wd['n_collapsed_strata']} collapsed), df = {wd['df']}. "
                      "Weighted rows estimate the sampling POOL; unweighted rows describe the evaluated sample."]
    lines += ["", f"Inference: **{res['inference']}**. {res['note']}", "",
              "| a | b | agreement | unweighted Δacc | McNemar p | weighted Δacc [CI] | weighted p | Δ macro-F1 [CI] |",
              "|---|---|---|---|---|---|---|---|"]

    def f3(x):
        return "n/a" if x is None else f"{x:.3f}"
    for p in res["pairwise"]:
        u, w = p.get("unweighted"), p.get("weighted")
        wa = w["accuracy_difference"] if w else None
        wf = w["bootstrap_differences"]["macro_f1"] if w else None
        lines.append(" | ".join([
            f"| {p['a_approach']}", p["b_approach"], f3(p["prediction_agreement"]),
            f3(u["accuracy_difference"]) if u else "n/a", f3(u["mcnemar"]["p_value_exact"]) if u else "n/a",
            f"{f3(wa['estimate'])} [{f3(wa['ci'][0])}, {f3(wa['ci'][1])}]" if wa else "n/a",
            f3(wa["p_value"]) if wa else "n/a",
            f"{f3(wf['estimate'])} [{f3(wf['ci'][0])}, {f3(wf['ci'][1])}]" if wf else "n/a"]) + " |")
    pc = res.get("primary_comparisons")
    if pc and pc["family"]:
        lines += ["", f"Primary comparisons ({pc['correction']}):", "", "| id | a | b | test | p | Holm p |",
                  "|---|---|---|---|---|---|"]
        for f in pc["family"]:
            lines.append(f"| {f['id']} | {f['a']} | {f['b']} | {f.get('test', f.get('status'))} | "
                         f"{f3(f.get('p_value'))} | {f3(f.get('holm_adjusted_p'))} |")
    return "\n".join(lines) + "\n"
