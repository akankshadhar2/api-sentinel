"""Design-based variance, stratum collapsing, Rao-Wu bootstrap, t distribution, Holm, and weighted paired comparison.

All data are SYNTHETIC; expected values are calculated by hand in the comments.
"""

import math

import pytest

from api_sentinel.experiments.compare import weighted_paired
from api_sentinel.experiments.survey import (
    Design, DesignError, bootstrap, collapse_strata, holm, rao_wu_multipliers, ratio_estimate, t_cdf, t_ppf,
    two_sided_t_pvalue,
)

LABELS = ["BREAKING", "POTENTIALLY_BREAKING", "NON_BREAKING"]


def design(*strata):
    """strata: (name, N, n, [weights of present records]). Records are named <stratum>-<k>."""
    rows = []
    for name, N, n, ws in strata:
        for k, w in enumerate(ws):
            rows.append({"change_id": f"{name}-{k}", "weight": w, "stratum": name, "N": N, "n": n})
    return Design.from_rows(rows)


# ----------------------------------------------------------------------------- hand-calculated variances

def test_single_stratum_equals_textbook_formula():
    # N=10, n=4, y=[1,1,0,1]: mean .75, s^2 = .75/3 = .25, V = (1 - .4) * .25 / 4 = .0375
    d = design(("A", 10, 4, [2.5] * 4))
    r = ratio_estimate(d, [1, 1, 0, 1])
    assert r["estimate"] == pytest.approx(0.75)
    assert r["variance"] == pytest.approx(0.0375)
    assert r["se"] == pytest.approx(math.sqrt(0.0375))
    assert r["df"] == 3


def test_finite_population_correction():
    # Same sample; V = (1 - n/N) s^2 / n. N -> infinity: .25/4 = .0625. N = n: census, 0.
    big = ratio_estimate(design(("A", 10**9, 4, [2.5e8] * 4)), [1, 1, 0, 1])
    assert big["variance"] == pytest.approx(0.0625, rel=1e-6)
    census = ratio_estimate(design(("A", 4, 4, [1.0] * 4)), [1, 1, 0, 1])
    assert census["variance"] == 0 and census["ci"] == [0.75, 0.75]


def test_certainty_stratum_contributes_zero_variance():
    # A: N=8, n=2, y=[1,0], w=4; B: certainty N=n=3, y=[1,1,1], w=1.
    # R = (4 + 0 + 3) / 11 = 7/11. e_A = 4*(y - 7/11) = [16/11, -28/11], mean -6/11, deviations +-2, sum sq = 8.
    # V_A = (1 - 2/8) * 2/1 * 8 = 12. V = 12 / 11^2 = 0.0991736...
    d = design(("A", 8, 2, [4.0, 4.0]), ("B", 3, 3, [1.0] * 3))
    r = ratio_estimate(d, [1, 0, 1, 1, 1])
    assert r["estimate"] == pytest.approx(7 / 11)
    assert r["variance"] == pytest.approx(12 / 121)
    assert r["df"] == 1  # only A is a non-certainty stratum: 2 units - 1 stratum
    only_b = ratio_estimate(design(("B", 3, 3, [1.0] * 3)), [1, 0, 1])
    assert only_b["variance"] == 0


def test_excluded_sampled_units_enter_as_zeros_domain_estimation():
    # N=10, n=4 sampled, but one sampled record was excluded (not_a_change): 3 domain records y=[1,0,1], w=2.5.
    # R = 2/3; e = 2.5*(y - 2/3) = [5/6, -5/3, 5/6] plus 0 for the excluded unit; mean over n=4 units = 0;
    # sum sq = 25/36*2 + 25/9 = 25/6; V = (1 - .4) * 4/3 * (25/6) / 7.5^2 = (10/3) / 56.25 = 0.0592592...
    d = design(("A", 10, 4, [2.5] * 3))
    r = ratio_estimate(d, [1, 0, 1])
    assert r["variance"] == pytest.approx((10 / 3) / 56.25)
    # Conditioning on 3 domain records (n=3) would give (1-.3) * (1/3)/3 = 0.0778: a different, wrong answer.
    assert abs(r["variance"] - 0.7 * (1 / 3) / 3) > 0.01
    assert d.summary()["n_excluded_sampled"] == 1


def test_abstentions_count_as_incorrect_in_weighted_accuracy():
    from api_sentinel.experiments.metrics import weighted_classification_metrics
    m = weighted_classification_metrics(["BREAKING", "NON_BREAKING"], [None, "NON_BREAKING"], [3.0, 1.0],
                                        LABELS, "BREAKING")
    assert m["accuracy"] == pytest.approx(0.25) and m["abstention_rate"] == pytest.approx(0.75)


def test_kish_effective_sample_size():
    d = design(("A", 100, 4, [25.0] * 4), ("B", 2, 2, [1.0, 1.0]))
    # (sum w)^2 / sum w^2 = 102^2 / (4*625 + 2) = 10404 / 2502
    assert d.kish_n_eff() == pytest.approx(10404 / 2502)


# ----------------------------------------------------------------------------- design validation

def test_uncollapsed_singleton_is_rejected():
    with pytest.raises(DesignError, match="must be collapsed"):
        design(("A", 10, 1, [10.0]))


def test_more_records_than_sampled_is_rejected():
    with pytest.raises(DesignError, match="only n=2 sampled"):
        design(("A", 10, 2, [5.0, 5.0, 5.0]))


def test_inconsistent_stratum_sizes_rejected():
    rows = [{"change_id": "a", "weight": 1.0, "stratum": "S", "N": 10, "n": 4},
            {"change_id": "b", "weight": 1.0, "stratum": "S", "N": 11, "n": 4}]
    with pytest.raises(DesignError, match="inconsistent sizes"):
        Design.from_rows(rows)


# ----------------------------------------------------------------------------- collapsing rule (design only)

def S(N, n, pair="p1", api="api1"):
    return {"N": N, "n": n, "pair_id": pair, "api_identity": api}


def test_singleton_collapses_into_largest_eligible_stratum_of_same_pair():
    out = collapse_strata({"p1|ERR": S(21, 1), "p1|INFO": S(223, 16), "p1|WARN": S(67, 5), "p2|INFO": S(999, 30, "p2")})
    assert out["p1|ERR"]["variance_stratum"] == "p1|INFO+collapsed"
    assert out["p1|INFO"]["variance_stratum"] == "p1|INFO+collapsed"
    assert out["p1|WARN"]["variance_stratum"] == "p1|WARN"          # untouched
    assert (out["p1|ERR"]["variance_stratum_N"], out["p1|ERR"]["variance_stratum_n"]) == (244, 17)
    assert out["p2|INFO"]["collapsed"] is False


def test_several_singletons_into_one_target_and_certainty_singletons_kept():
    out = collapse_strata({"a|ERR": S(10, 1), "a|WARN": S(4, 1), "a|INFO": S(193, 12), "a|X": S(1, 1)})
    assert out["a|ERR"]["variance_stratum"] == out["a|WARN"]["variance_stratum"] == "a|INFO+collapsed"
    assert out["a|INFO"]["variance_stratum_n"] == 14 and out["a|INFO"]["variance_stratum_N"] == 207
    assert out["a|X"] == {"variance_stratum": "a|X", "variance_stratum_N": 1, "variance_stratum_n": 1,
                          "certainty": True, "collapsed": False, "collapsed_members": ["a|X"]}


def test_collapse_falls_back_to_same_api_then_errors():
    out = collapse_strata({"p1|A": S(9, 1, "p1"), "p2|B": S(50, 5, "p2"), "p2|C": S(80, 3, "p2")})
    assert out["p1|A"]["variance_stratum"] == "p2|C+collapsed"
    with pytest.raises(DesignError, match="no eligible stratum"):
        collapse_strata({"p1|A": S(9, 1), "p1|B": S(3, 3)})


def test_collapse_ties_break_on_name():
    out = collapse_strata({"p|Z": S(5, 1), "p|B": S(40, 2), "p|A": S(40, 3)})
    assert out["p|Z"]["variance_stratum"] == "p|A+collapsed"


def test_real_pilot_collapse_map_from_design_only():
    import json
    from api_sentinel.analysis.evaluation import variance_design
    from conftest import REPO_ROOT
    frame = {json.loads(x)["candidate_id"]: json.loads(x)
             for x in (REPO_ROOT / "annotations" / "pilot_v0.1" / "sampling_frame.jsonl").read_text().splitlines()}
    vd = variance_design(frame)
    collapsed = sorted(k for k, v in vd.items() if v["collapsed"] and v["variance_stratum"].split("+")[0] != k)
    assert collapsed == ["digitalocean-api-v2--2026-08--2026-09|ERR", "digitalocean-api-v2--2026-09--2026-10|ERR",
                         "digitalocean-api-v2--2026-09--2026-10|WARN", "github-rest-2026-03-10--2026-08--2026-09|WARN",
                         "github-rest-2026-03-10--2026-09--2026-10|ERR", "stripe-api--2026-08--2026-09|WARN"]
    vs = {v["variance_stratum"]: v for v in vd.values()}
    noncert = [v for v in vs.values() if not v["certainty"]]
    assert len(vs) == 19 and len(noncert) == 10
    assert sum(v["variance_stratum_n"] for v in noncert) - len(noncert) == 98
    assert sum(v["variance_stratum_n"] for v in vs.values()) == 150


# ----------------------------------------------------------------------------- Rao-Wu bootstrap

def test_rao_wu_certainty_fixed_nonnegative_and_mean_one():
    d = design(("A", 20, 5, [4.0] * 5), ("B", 3, 3, [1.0] * 3))
    reps = rao_wu_multipliers(d, 2000, seed=1)
    b_idx = d.members["B"]
    assert all(r[i] == 1.0 for r in reps for i in b_idx)
    assert all(a >= 0 for r in reps for a in r)
    for i in d.members["A"]:
        assert sum(r[i] for r in reps) / len(reps) == pytest.approx(1.0, abs=0.05)


def test_rao_wu_reproduces_analytic_variance_for_a_linear_statistic():
    d = design(("A", 40, 6, [40 / 6] * 6), ("B", 30, 4, [7.5] * 4), ("C", 2, 2, [1.0, 1.0]))
    y = [1, 0, 1, 1, 0, 1, 1, 1, 0, 0, 1, 0]
    analytic = ratio_estimate(d, y)["variance"]

    def mean_y(w):
        return sum(wi * yi for wi, yi in zip(w, y)) / sum(w)
    b = bootstrap(d, mean_y, 6000, seed=7, confidence=0.95)
    assert b["bootstrap_se"] ** 2 == pytest.approx(analytic, rel=0.12)


def test_bootstrap_reproducible_with_fixed_seed():
    d = design(("A", 40, 6, [40 / 6] * 6))
    stat = lambda w: sum(w[:3]) / sum(w)  # noqa: E731
    a = bootstrap(d, stat, 200, seed=3, confidence=0.9)
    b = bootstrap(d, stat, 200, seed=3, confidence=0.9)
    c = bootstrap(d, stat, 200, seed=4, confidence=0.9)
    assert a["_values"] == b["_values"] and a["ci"] == b["ci"] and a["_values"] != c["_values"]


def test_rao_wu_with_excluded_units_resamples_them_too():
    # 3 domain records in a stratum with n=6 sampled: placeholders are drawable, so some replicates drop domain mass.
    d = design(("A", 60, 6, [10.0] * 3))
    reps = rao_wu_multipliers(d, 500, seed=2)
    totals = [sum(r) for r in reps]
    assert min(totals) < 3 < max(totals)


# ----------------------------------------------------------------------------- t distribution and Holm

def test_t_distribution_reference_values():
    assert t_ppf(0.975, 10) == pytest.approx(2.228139, abs=1e-5)
    assert t_ppf(0.975, 98) == pytest.approx(1.984467, abs=1e-5)
    assert t_cdf(0.0, 7) == pytest.approx(0.5)
    assert two_sided_t_pvalue(2.228139, 10) == pytest.approx(0.05, abs=1e-5)


def test_holm_adjustment():
    adj = holm({"a": 0.01, "b": 0.04, "c": 0.03, "d": None})
    assert adj["a"] == pytest.approx(0.03) and adj["c"] == pytest.approx(0.06) and adj["b"] == pytest.approx(0.06)
    assert adj["d"] is None


# ----------------------------------------------------------------------------- weighted paired comparison

def preds(correct, gold="BREAKING", n_sampled=4, N=10, w=2.5):
    out = {}
    for k, c in enumerate(correct):
        out[f"r{k}"] = {"change_id": f"r{k}", "gold_label": gold, "predicted_label": gold if c else "NON_BREAKING",
                        "correct": bool(c), "sampling": {"weight": w, "stratum": "A", "N": N, "n": n_sampled,
                                                         "sample_set": "representative"}}
    return out


CFG = {"evaluation": {"confidence": 0.95, "bootstrap_samples": 400}, "experiment": {"seed": 11}}


def test_weighted_paired_accuracy_difference_hand_calculated():
    # d = cA - cB = [0,1,0,1]: Δ = .5, s^2 = 1/3, V = (1 - .4) * (1/3) / 4 = .05, SE = .2236, t = 2.236, df = 3
    res = weighted_paired(preds([1, 1, 0, 1]), preds([1, 0, 0, 0]), CFG, LABELS, "BREAKING")
    a = res["accuracy_difference"]
    assert a["estimate"] == pytest.approx(0.5) and a["variance"] == pytest.approx(0.05)
    assert a["t"] == pytest.approx(0.5 / math.sqrt(0.05)) and a["df"] == 3
    assert a["p_value"] == pytest.approx(two_sided_t_pvalue(0.5 / math.sqrt(0.05), 3)) and 0.10 < a["p_value"] < 0.12
    assert a["ci"][0] < 0.5 < a["ci"][1]
    assert "paired Rao-Wu" in res["bootstrap"]["method"]


def test_weighted_paired_identical_runs_have_zero_difference_in_every_replicate():
    res = weighted_paired(preds([1, 0, 1]), preds([1, 0, 1]), CFG, LABELS, "BREAKING")
    assert res["accuracy_difference"]["estimate"] == 0 and res["accuracy_difference"]["p_value"] is None
    for k in ("accuracy", "macro_f1", "binary_f1"):
        assert res["bootstrap_differences"][k]["ci"] == [0, 0]


def test_weighted_paired_refuses_different_designs():
    from api_sentinel.experiments.compare import ComparisonError
    a, b = preds([1, 0, 1]), preds([1, 0, 1], N=12)
    with pytest.raises(ComparisonError, match="sampling design differs"):
        weighted_paired(a, b, CFG, LABELS, "BREAKING")
