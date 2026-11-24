"""Offline evaluation infrastructure: oasdiff severity baseline, design-weighted metrics, development/final stage
guard, gold-label pipeline, run comparison, hybrid method and no-evidence ablation.

Everything here uses SYNTHETIC annotations and labels (no human gold labels exist). Nothing calls a real model.
"""

import gzip
import json
import math
import subprocess
from pathlib import Path

import pytest

from api_sentinel.analysis import evaluation as ev
from api_sentinel.analysis.baselines import MAPPING, SemanticSeverityBaseline
from api_sentinel.analysis.predictors import HybridRulesLLM, LLMCompatibilityClassifier, ablate_spec_evidence
from api_sentinel.analysis.records import SPEC_ITEM_IDS
from api_sentinel.experiments.compare import ComparisonError, compare, mcnemar_exact, to_markdown
from api_sentinel.experiments.config import ConfigError, resolve_config
from api_sentinel.experiments.metrics import (
    WeightError, classification_metrics, validate_weights, weighted_classification_metrics,
)
from api_sentinel.experiments.runner import ExperimentError, rescore, run_experiment
from conftest import REPO_ROOT, read_jsonl

QUIET = lambda *_: None  # noqa: E731
DEV = REPO_ROOT / "data" / "analysis" / "pilot_v0.1" / "dev.jsonl"
PILOT = REPO_ROOT / "data" / "real" / "pilot" / "v0.1"
LABELS = ["BREAKING", "POTENTIALLY_BREAKING", "NON_BREAKING"]


def write_jsonl(path: Path, rows) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


# ============================================================================ A. oasdiff severity baseline

def raw_index(tmp: Path, pair: str, levels: dict) -> Path:
    rows = [{"raw_finding_id": rid, "level": lvl, "pair_id": pair} for rid, lvl in levels.items()]
    p = tmp / "raw_findings" / f"{pair}.index.jsonl.gz"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(gzip.compress("".join(json.dumps(r) + "\n" for r in rows).encode()))
    return tmp


def sev_baseline(root: Path):
    return SemanticSeverityBaseline({"method": {"labels": LABELS, "raw_findings_root": str(root)}}, 0)


def test_severity_mapping_is_explicit():
    assert MAPPING == {"ERR": "BREAKING", "WARN": "POTENTIALLY_BREAKING", "INFO": "NON_BREAKING"}


def test_severity_aggregates_max_level_and_preserves_distribution(tmp_path):
    b = sev_baseline(raw_index(tmp_path, "p", {"p#r0000": 1, "p#r0001": 3, "p#r0002": 1}))
    out = b.predict({"pair_id": "p", "raw_finding_ids": ["p#r0000", "p#r0001", "p#r0002"], "tool_severity": "ERR"})
    assert out["predicted_label"] == "BREAKING"
    assert out["details"]["level_counts"] == {"INFO": 2, "ERR": 1} and out["details"]["mixed_levels"] is True
    assert out["details"]["aggregate_severity"] == "ERR"


@pytest.mark.parametrize("record,kind", [
    ({"pair_id": "p", "raw_finding_ids": ["p#r9999"]}, "raw_findings_missing"),
    ({"pair_id": "p", "raw_finding_ids": []}, "raw_findings_missing"),
    ({"pair_id": "other", "raw_finding_ids": ["other#r0000"]}, "raw_findings_missing"),
    ({"pair_id": "p", "raw_finding_ids": ["p#r0001"]}, "level_unknown"),
    ({"pair_id": "p", "raw_finding_ids": ["p#r0000"], "tool_severity": "ERR"}, "severity_mismatch"),
])
def test_severity_abstains_explicitly(tmp_path, record, kind):
    b = sev_baseline(raw_index(tmp_path, "p", {"p#r0000": 2, "p#r0001": None}))
    out = b.predict(record)
    assert out["predicted_label"] is None and out["error_kind"] == kind


def test_severity_describe_records_index_checksums(tmp_path):
    d = sev_baseline(raw_index(tmp_path, "p", {"p#r0000": 1})).describe()
    assert len(d["raw_index_sha256"]["p.index.jsonl.gz"]) == 64 and "never ground truth" in d["note"]


def test_pilot_semantic_severity_equals_max_of_raw_levels():
    """Dataset integrity: every contract-scope change's stored severity is the max of its raw findings' levels."""
    from api_sentinel.dataset.sampling import load_dataset, split_pool
    b = SemanticSeverityBaseline({"method": {"labels": LABELS, "raw_findings_root": str(PILOT)}}, 0)
    cands, _, _ = load_dataset(PILOT)
    pool, _ = split_pool(cands)
    bad = [c["candidate_id"] for c in pool if b.predict({"pair_id": c["pair_id"], "raw_finding_ids": c["raw_finding_ids"],
                                                          "tool_severity": c["oasdiff_severity"]})["predicted_label"] is None]
    assert len(pool) == 2318 and bad == []


# ============================================================================ B. weighted metrics

def test_weighted_metrics_hand_computed():
    gold = ["BREAKING", "BREAKING", "NON_BREAKING", "NON_BREAKING"]
    pred = ["BREAKING", "NON_BREAKING", "NON_BREAKING", "BREAKING"]
    w = [10.0, 1.0, 1.0, 3.0]
    m = weighted_classification_metrics(gold, pred, w, LABELS, "BREAKING")
    assert m["sum_weights"] == 15 and m["accuracy"] == pytest.approx(11 / 15)
    # BREAKING: tp=10, fp=3, fn=1
    assert m["binary"]["precision"] == pytest.approx(10 / 13) and m["binary"]["recall"] == pytest.approx(10 / 11)
    assert m["per_class"]["BREAKING"]["estimated_support"] == 11
    assert m["confusion_matrix"]["matrix"][0][0] == 10


def test_equal_weights_reproduce_unweighted_metrics():
    gold = ["BREAKING", "NON_BREAKING", "POTENTIALLY_BREAKING", "BREAKING"]
    pred = ["BREAKING", "BREAKING", None, "POTENTIALLY_BREAKING"]
    u = classification_metrics(gold, pred, LABELS, "BREAKING")
    w = weighted_classification_metrics(gold, pred, [2.5] * 4, LABELS, "BREAKING")
    assert w["accuracy"] == pytest.approx(u["accuracy"]) and w["macro"]["f1"] == pytest.approx(u["macro"]["f1"])
    assert w["abstention_rate"] == pytest.approx(0.25)


WCFG = {"field": "w", "stratum_field": "stratum", "population_field": "N", "sample_field": "n"}
OKROW = {"change_id": "a", "w": 2.0, "stratum": "s", "N": 10, "n": 5}


@pytest.mark.parametrize("change,msg", [
    ({"w": None}, "missing w"),
    ({"w": 0}, "invalid"),
    ({"w": -1.0}, "invalid"),
    ({"w": float("nan")}, "invalid"),
    ({"w": float("inf")}, "invalid"),
    ({"w": "2"}, "invalid"),
    ({"w": True}, "invalid"),
    ({"stratum": None}, "missing stratum"),
    ({"N": None}, "invalid N"),
    ({"n": 0}, "invalid n"),
    ({"n": 1, "N": 10}, "must be collapsed"),
    ({"n": 11, "N": 10}, "invalid sizes"),
    ({"sample_set": "targeted"}, "must not be weighted"),
])
def test_invalid_weights_are_rejected(change, msg):
    row = {**OKROW, **change}
    with pytest.raises(WeightError, match=msg):
        validate_weights([row], WCFG)


def test_valid_weights_pass():
    validate_weights([OKROW, {**OKROW, "change_id": "b"}], WCFG)


def test_weights_config_validation():
    base = {"experiment": {"name": "x"}, "dataset": {"name": "d", "version": "v", "split": "s"},
            "method": {"type": "structured_rules"}}
    with pytest.raises(ConfigError, match="field"):
        resolve_config({**base, "evaluation": {"weights": {"field": "design_weight"}}})
    with pytest.raises(ConfigError, match="labeled"):
        resolve_config({**base, "dataset": {**base["dataset"], "labeled": False},
                        "evaluation": {"weights": {"field": "design_weight", "stratum_field": "variance_stratum",
                                                   "population_field": "variance_stratum_N",
                                                   "sample_field": "variance_stratum_n"}}})
    with pytest.raises(ConfigError, match="stage"):
        resolve_config({**base, "experiment": {"name": "x", "stage": "final"}})


# ============================================================================ synthetic gold fixtures

def synthetic_gold_records(n_rep=6, n_tgt=2):
    """Real dev analysis records relabeled with SYNTHETIC gold (test-only) and fake sampling metadata."""
    dev = read_jsonl(DEV)
    out = []
    for i, r in enumerate(dev[: n_rep + n_tgt]):
        rep = i < n_rep
        out.append({**r, "split_role": "eval_heldout", "sample_set": "representative" if rep else "targeted",
                    "design_weight": float(1 + i % 3) if rep else None, "stratum": f"s{i % 2}" if rep else None,
                    "variance_stratum": f"s{i % 2}" if rep else None, "variance_stratum_N": 30 if rep else None,
                    "variance_stratum_n": 4 if rep else None,
                    "gold_label": LABELS[i % 3], "gold_source": "synthetic-test"})
    return out


def git_project(project: Path) -> Path:
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    (project / ".gitignore").write_text("results/\n")
    subprocess.run(["git", "add", "."], cwd=project, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"], cwd=project, check=True)
    return project


def final_cfg(path: Path, method="structured_rules", weights=True, **exp):
    cfg = {"experiment": {"name": f"final-{method}", "seed": 5, "stage": "final_evaluation", **exp},
           "dataset": {"name": "real-pilot", "version": "v0.1", "split": "eval", "path": str(path), "labeled": True},
           "method": {"type": method}, "evaluation": {"bootstrap_samples": 20}}
    if weights:
        cfg["evaluation"]["weights"] = {"field": "design_weight", "stratum_field": "variance_stratum",
                                        "population_field": "variance_stratum_N", "sample_field": "variance_stratum_n"}
    if method == "oasdiff_severity_semantic":
        cfg["method"]["raw_findings_root"] = str(PILOT)
    return resolve_config(cfg)


# ============================================================================ D. stage guard (development vs final)

def test_development_run_refuses_heldout_records(project, tmp_path):
    p = write_jsonl(tmp_path / "eval.jsonl", [{**r, "gold_label": None} for r in synthetic_gold_records()][:1])
    rec = read_jsonl(p)[0]
    rec.pop("gold_label")
    write_jsonl(p, [rec])
    cfg = resolve_config({"experiment": {"name": "dev"}, "dataset": {"name": "d", "version": "v", "split": "s",
                                                                     "path": str(p), "labeled": False},
                          "method": {"type": "structured_rules"}})
    with pytest.raises(ExperimentError, match="held-out evaluation records"):
        run_experiment(cfg, project, log=QUIET)


def test_final_evaluation_requires_clean_git(project, tmp_path):
    p = write_jsonl(tmp_path / "gold.jsonl", [r for r in synthetic_gold_records() if r["sample_set"] == "representative"])
    with pytest.raises(ExperimentError, match="no uncommitted changes"):
        run_experiment(final_cfg(p), project, log=QUIET)  # fixture project is not a git repo


def test_final_evaluation_requires_labeled_data():
    with pytest.raises(ConfigError, match="labeled"):
        resolve_config({"experiment": {"name": "x", "stage": "final_evaluation"},
                        "dataset": {"name": "d", "version": "v", "split": "s", "labeled": False},
                        "method": {"type": "structured_rules"}})


def test_final_weighted_run_end_to_end_and_rescore(project, tmp_path):
    p = write_jsonl(tmp_path / "gold.jsonl", [r for r in synthetic_gold_records() if r["sample_set"] == "representative"])
    git_project(project)
    out = run_experiment(final_cfg(p), project, log=QUIET)
    m = json.loads((out / "metrics.json").read_text())
    assert "weighted" in m and "UNWEIGHTED" in m["scope"] and "pool" in m["weighted"]["scope"]
    d = m["weighted"]["design"]
    assert d["sum_weights"] == pytest.approx(sum(r["design_weight"] for r in read_jsonl(p)))
    assert d["n_included"] == 6 and d["n_sampled_in_strata"] == 8 and d["n_excluded_sampled"] == 2
    assert d["kish_n_eff"] > 0 and d["df"] == 6 and "merged" in d["collapse_rule"]
    acc = m["weighted"]["accuracy"]
    assert acc["se"] >= 0 and acc["ci"][0] <= acc["estimate"] <= acc["ci"][1] and acc["df"] == 6
    assert "Rao-Wu" in m["weighted"]["bootstrap"]["method"] and m["weighted"]["limitations"]
    assert set(m["weighted"]["estimates"]) >= {"macro_f1", "binary_f1", "BREAKING_precision"}
    assert m["per_api_unweighted"] and all("note" in v for v in m["per_api_unweighted"].values())
    meta = json.loads((out / "metadata.json").read_text())
    assert {"weighted_accuracy", "weighted_accuracy_se", "kish_n_eff", "accuracy"} <= set(meta["metrics"])
    assert meta["git"]["dirty"] is False
    assert all(r["sampling"]["weight"] for r in read_jsonl(out / "predictions.jsonl"))
    assert rescore(out)["match"]


def test_weighted_run_rejects_targeted_records(project, tmp_path):
    p = write_jsonl(tmp_path / "gold.jsonl", synthetic_gold_records())  # includes targeted (unweighted) records
    git_project(project)
    with pytest.raises(ExperimentError, match="must not be weighted|missing design_weight"):
        run_experiment(final_cfg(p), project, log=QUIET)


def test_targeted_runs_unweighted(project, tmp_path):
    p = write_jsonl(tmp_path / "tgt.jsonl", [r for r in synthetic_gold_records() if r["sample_set"] == "targeted"])
    git_project(project)
    out = run_experiment(final_cfg(p, weights=False), project, log=QUIET)
    assert "weighted" not in json.loads((out / "metrics.json").read_text())


# ============================================================================ C. gold pipeline (synthetic annotations)

def ann_row(cid, disp="labeled", label="BREAKING", status="annotated", who="annotator_A", when="2026-12-01"):
    return {"candidate_id": cid, "disposition": disp, "gold_label": label, "review_status": status,
            "annotator": who if status != "unreviewed" else "", "annotated_at": when if status != "unreviewed" else ""}


def gold_fixture(tmp: Path, a_rows, b_rows, adjudication, records=None):
    records = records or [
        {"change_id": "c1", "sample_set": "representative", "design_weight": 2.0, "split_role": "eval_heldout"},
        {"change_id": "c2", "sample_set": "representative", "design_weight": 1.0, "split_role": "eval_heldout"},
        {"change_id": "c3", "sample_set": "targeted", "design_weight": None, "split_role": "eval_heldout"},
    ]
    evf = write_jsonl(tmp / "eval_unlabeled.jsonl", records)
    ann = tmp / "ann"
    design = {"c1": ("p|A", 4, 2), "c2": ("p|B", 1, 1), "c3": ("p|C", 10, 1)}  # (stratum, N, n)
    frame = [{"candidate_id": r["change_id"], "sample_set": r["sample_set"], "design_weight": r["design_weight"],
              "inclusion_probability": (1 / r["design_weight"]) if r["design_weight"] else 0.1,
              "stratum": design[r["change_id"]][0], "stratum_N": design[r["change_id"]][1],
              "stratum_n": design[r["change_id"]][2], "pair_id": "p", "api_identity": "api"} for r in records]
    write_jsonl(ann / "sampling_frame.jsonl", frame)
    write_jsonl(ann / "assignments" / "annotator_A.jsonl", a_rows)
    write_jsonl(ann / "assignments" / "annotator_B.jsonl", b_rows)
    cols = ["candidate_id", "adjudicated_disposition", "adjudicated_label", "adjudicator", "adjudicated_at"]
    (ann / "adjudication_template.csv").write_text(
        ",".join(cols) + "\n" + "".join(",".join(r.get(c, "") for c in cols) + "\n" for r in adjudication))
    return evf, ann


def test_complete_annotations_produce_separate_gold_splits(tmp_path):
    evf, ann = gold_fixture(tmp_path,
                            [ann_row("c1"), ann_row("c2", "not_a_change", None)],
                            [ann_row("c1", who="annotator_B"), ann_row("c3", label="POTENTIALLY_BREAKING",
                                                                       who="annotator_B")], [])
    rep = ev.build_gold_splits(evf, ann, tmp_path / "gold")
    assert rep["status"] == "complete"
    gold_rep = read_jsonl(tmp_path / "gold" / "eval_representative.jsonl")
    gold_tgt = read_jsonl(tmp_path / "gold" / "eval_targeted.jsonl")
    assert [(r["change_id"], r["gold_label"], r["gold_source"]) for r in gold_rep] == [("c1", "BREAKING", "double_agreed")]
    assert gold_rep[0]["stratum"] == "p|A" and gold_rep[0]["inclusion_probability"] == 0.5
    assert gold_rep[0]["variance_stratum"] == "p|A+collapsed"  # p|C (singleton) collapses into p|A
    assert (gold_rep[0]["variance_stratum_N"], gold_rep[0]["variance_stratum_n"]) == (14, 3)
    assert rep["variance_design"]["collapsed"] == {"p|A": "p|A+collapsed", "p|C": "p|A+collapsed"}
    assert gold_tgt[0]["gold_label"] == "POTENTIALLY_BREAKING" and gold_tgt[0]["design_weight"] is None
    assert rep["by_sample_set"]["representative"]["n_excluded"] == {"not_a_change": 1}
    assert rep["representative_weighted_excluded_share"] == pytest.approx(1 / 3)
    assert rep["agreement"]["label_where_both_labeled"]["representative"]["n"] == 1
    assert len(rep["inputs_sha256"]) == 5


def test_incomplete_annotations_write_no_evaluation_files(tmp_path):
    evf, ann = gold_fixture(tmp_path, [ann_row("c1"), ann_row("c2", status="unreviewed")],
                            [ann_row("c1", who="annotator_B"), ann_row("c3", who="annotator_B")], [])
    rep = ev.build_gold_splits(evf, ann, tmp_path / "gold")
    assert rep["status"] == "incomplete" and rep["by_sample_set"]["representative"]["pending_ids"] == ["c2"]
    assert not (tmp_path / "gold" / "eval_representative.jsonl").exists()
    part = ev.build_gold_splits(evf, ann, tmp_path / "gold", allow_partial=True)
    assert "PARTIAL" in part["warning"] and (tmp_path / "gold_partial" / "eval_representative.jsonl").exists()


def test_disagreement_needs_recorded_adjudication(tmp_path):
    a = [ann_row("c1", label="BREAKING"), ann_row("c2")]
    b = [ann_row("c1", label="NON_BREAKING", who="annotator_B"), ann_row("c3", who="annotator_B")]
    _, ann = gold_fixture(tmp_path, a, b, [{"candidate_id": "c1", "adjudicated_disposition": "labeled",
                                           "adjudicated_label": "BREAKING"}])  # no adjudicator/date
    decisions, _ = ev.final_decisions(ann)
    assert decisions["c1"]["status"] == "pending"
    _, ann2 = gold_fixture(tmp_path / "2", a, b, [{"candidate_id": "c1", "adjudicated_disposition": "labeled",
                                                  "adjudicated_label": "BREAKING", "adjudicator": "adj",
                                                  "adjudicated_at": "2026-12-05"}])
    d2, pairs = ev.final_decisions(ann2)
    assert d2["c1"] == {"status": "final", "disposition": "labeled", "gold_label": "BREAKING",
                        "gold_source": "adjudicated", "double": True}
    assert pairs["label"] == [("c1", "BREAKING", "NON_BREAKING")]


def test_unfinished_rows_without_annotator_provenance_are_pending(tmp_path):
    row = ann_row("c2")
    row["annotated_at"] = ""
    _, ann = gold_fixture(tmp_path, [ann_row("c1"), row], [ann_row("c1", who="annotator_B"),
                                                          ann_row("c3", who="annotator_B")], [])
    assert ev.final_decisions(ann)[0]["c2"]["status"] == "pending"


@pytest.mark.parametrize("row,msg", [
    (ann_row("c2", "not_a_change", "BREAKING"), "must leave gold_label empty"),
    (ann_row("c2", "labeled", None), "requires a gold_label"),
    (ann_row("c2", "maybe", None), "not in"),
    (ann_row("c2", "labeled", "SORT_OF"), "requires a gold_label"),
])
def test_invalid_annotations_are_errors(tmp_path, row, msg):
    evf, ann = gold_fixture(tmp_path, [ann_row("c1"), row], [ann_row("c1", who="annotator_B"),
                                                            ann_row("c3", who="annotator_B")], [])
    with pytest.raises(ev.GoldError, match=msg):
        ev.build_gold_splits(evf, ann, tmp_path / "gold")


def test_weights_must_match_the_sampling_frame(tmp_path):
    evf, ann = gold_fixture(tmp_path, [ann_row("c1"), ann_row("c2")],
                            [ann_row("c1", who="annotator_B"), ann_row("c3", who="annotator_B")], [])
    recs = read_jsonl(evf)
    recs[0]["design_weight"] = 9.0
    write_jsonl(evf, recs)
    with pytest.raises(ev.GoldError, match="does not match the frame"):
        ev.build_gold_splits(evf, ann, tmp_path / "gold")
    recs[0]["design_weight"], recs[2]["design_weight"] = 2.0, 4.0
    write_jsonl(evf, recs)
    with pytest.raises(ev.GoldError, match="targeted record must not carry"):
        ev.build_gold_splits(evf, ann, tmp_path / "gold")


def test_real_eval_inputs_match_the_real_sampling_frame():
    recs = read_jsonl(REPO_ROOT / "data" / "analysis" / "pilot_v0.1" / "eval_unlabeled.jsonl")
    frame = {r["candidate_id"]: r for r in read_jsonl(REPO_ROOT / "annotations" / "pilot_v0.1" / "sampling_frame.jsonl")}
    assert ev.verify_weights(recs, frame) == []
    assert all("gold_label" not in r for r in recs)


def test_cli_build_gold_refuses_on_real_unannotated_files(tmp_path, capsys):
    from api_sentinel.analysis.cli import main
    src = REPO_ROOT / "data" / "analysis" / "pilot_v0.1" / "eval_unlabeled.jsonl"
    (tmp_path / "eval_unlabeled.jsonl").write_bytes(src.read_bytes())
    rc = main(["build-gold", "--annotations", str(REPO_ROOT / "annotations" / "pilot_v0.1"),
               "--out", str(tmp_path)])
    assert rc == 3 and "180 record(s) pending" in capsys.readouterr().err
    assert not (tmp_path / "gold" / "eval_representative.jsonl").exists()


# ============================================================================ D. comparison

def dev_cfg(method, **extra):
    cfg = {"experiment": {"name": f"dev-{method}", "seed": 3},
           "dataset": {"name": "real-pilot", "version": "v0.1", "split": "dev", "path": str(DEV), "labeled": False},
           "method": {"type": method}, **extra}
    if method == "oasdiff_severity_semantic":
        cfg["method"]["raw_findings_root"] = str(PILOT)
    return resolve_config(cfg)


def test_compare_unlabeled_runs_reports_agreement_only(project):
    a = run_experiment(dev_cfg("structured_rules"), project, log=QUIET)
    b = run_experiment(dev_cfg("oasdiff_severity_semantic"), project, log=QUIET)
    res = compare([a, b])
    assert res["labeled"] is False and "no accuracy" in res["note"]
    assert 0 <= res["pairwise"][0]["prediction_agreement"] <= 1 and "mcnemar" not in res["pairwise"][0]
    assert {r["method"] for r in res["runs"]} == {"structured_rules", "oasdiff_severity_semantic"}
    assert "| a | b | agreement" in to_markdown(res)


def test_compare_refuses_different_datasets(project, tmp_path):
    a = run_experiment(dev_cfg("structured_rules"), project, log=QUIET)
    sub = write_jsonl(tmp_path / "sub.jsonl", read_jsonl(DEV)[:5])
    cfg = dev_cfg("structured_rules")
    cfg["dataset"]["path"] = str(sub)
    b = run_experiment(cfg, project, log=QUIET)
    with pytest.raises(ComparisonError, match="dataset sha256"):
        compare([a, b])


def test_compare_labeled_runs_has_mcnemar(project, tmp_path):
    p = write_jsonl(tmp_path / "gold.jsonl", [r for r in synthetic_gold_records() if r["sample_set"] == "representative"])
    git_project(project)
    a = run_experiment(final_cfg(p), project, log=QUIET)
    b = run_experiment(final_cfg(p, method="oasdiff_severity_semantic"), project, log=QUIET)
    res = compare([a, b])
    mc = res["pairwise"][0]["unweighted"]["mcnemar"]
    assert res["labeled"] and 0 <= mc["p_value_exact"] <= 1 and res["inference"] == "representative_weighted"
    w = res["pairwise"][0]["weighted"]
    assert "POOL" in w["scope"] and w["accuracy_difference"]["df"] == 6
    assert "API-balanced" in res["pairwise"][0]["unweighted"]["scope"]
    fam = {f["id"]: f for f in res["primary_comparisons"]["family"]}
    assert fam["P1"]["holm_adjusted_p"] is not None or fam["P1"]["p_value"] is None
    assert fam["P2"]["status"].startswith("missing")
    assert all(r["git_dirty"] is False and r["stage"] == "final_evaluation" for r in res["runs"])


def test_mcnemar_exact_values():
    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(5, 5) == 1.0
    assert mcnemar_exact(0, 6) == pytest.approx(2 / 64)


# ============================================================================ D. hybrid and ablation

def llm_cfg(method="llm_compatibility", **method_extra):
    return resolve_config({
        "experiment": {"name": "t", "seed": 1},
        "dataset": {"name": "d", "version": "v", "split": "s", "labeled": False},
        "method": {"type": method, **method_extra},
        "model": {"provider": "fake", "name": "offline", "fallbacks": None},
        "prompt": {"template": "compatibility_classification", "version": "v1"}})


class CountingClient:
    def __init__(self, inner):
        self.inner, self.calls = inner, []

    def complete(self, system, user, schema):
        self.calls.append(user)
        return self.inner.complete(system, user, schema)


def test_hybrid_uses_rules_when_confident_and_llm_otherwise():
    h = HybridRulesLLM(llm_cfg("hybrid_rules_llm"), 1)
    h.client = CountingClient(h.client)
    dev = read_jsonl(DEV)
    paths = {}
    for r in dev:
        out = h.predict(r)
        paths[out["details"]["path"]] = paths.get(out["details"]["path"], 0) + 1
        assert out["predicted_label"] is not None
    assert paths.get("rules") and paths.get("llm")
    assert len(h.client.calls) == paths["llm"]
    assert all("rule_result" not in u and "[response." not in u for u in h.client.calls), "LLM must not see rules"


def test_hybrid_threshold_low_never_calls_llm_when_rules_fire():
    h = HybridRulesLLM(llm_cfg("hybrid_rules_llm", hybrid_min_rule_confidence="low"), 1)
    h.client = CountingClient(h.client)
    for r in read_jsonl(DEV):
        h.predict(r)
    assert h.client.calls == []  # every dev record matches a rule


def test_ablation_withholds_spec_evidence_and_keeps_full_mode_identical():
    r = read_jsonl(DEV)[2]
    full = LLMCompatibilityClassifier(llm_cfg(), 1)
    default_render = full.render(r)
    explicit = LLMCompatibilityClassifier(llm_cfg(evidence_mode="full"), 1).render(r)
    assert default_render == explicit
    abl = LLMCompatibilityClassifier(llm_cfg(evidence_mode="description_only"), 1)
    system, user, ids, sids = abl.render(r)
    assert sids == [] and not set(ids) & set(SPEC_ITEM_IDS)
    assert "specification_evidence_withheld_for_ablation" in user and '"base.element"' not in user
    assert ablate_spec_evidence(r) is not r and r["evidence"] is not None  # input not mutated
    out = abl.predict(r)
    assert out["predicted_label"] is not None and out["details"]["evidence_mode"] == "description_only"


def test_invalid_evidence_mode_rejected():
    with pytest.raises(ValueError, match="evidence_mode"):
        LLMCompatibilityClassifier(llm_cfg(evidence_mode="none"), 1)


def test_all_offline_approaches_run_on_dev_without_credentials(project, monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    fake = {"model": {"provider": "fake", "name": "offline", "fallbacks": None}}
    cfgs = [dev_cfg("oasdiff_severity_semantic"), dev_cfg("structured_rules"),
            dev_cfg("llm_compatibility", **fake, prompt={"template": "compatibility_classification", "version": "v1"}),
            dev_cfg("llm_impact", **fake, prompt={"template": "impact_reasoning", "version": "v1"}),
            dev_cfg("hybrid_rules_llm", **fake, prompt={"template": "compatibility_classification", "version": "v1"})]
    abl = dev_cfg("llm_compatibility", **fake, prompt={"template": "compatibility_classification", "version": "v1"})
    abl["method"]["evidence_mode"] = "description_only"
    outs = [run_experiment(c, project, log=QUIET) for c in cfgs + [abl]]
    res = compare(outs)
    assert len(res["runs"]) == 6 and res["n_records"] == 30
    for o in outs:
        m = json.loads((o / "metrics.json").read_text())
        assert m["evaluated"] is False and not math.isnan(m["n"])
