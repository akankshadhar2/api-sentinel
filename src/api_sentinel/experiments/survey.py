"""Design-based inference for the stratified, API-balanced representative annotation sample.

Pure Python (no SciPy). Used by metrics.py (weighted metrics) and compare.py (weighted paired comparisons).

DESIGN
  Each evaluated record i belongs to a *variance stratum* c (a sampling stratum, or a collapsed group of strata, see
  `collapse_strata`) with population size N_c and number of SAMPLED records n_c. n_c counts every record that was
  sampled, including records later excluded from the evaluation domain (disposition not_a_change /
  insufficient_evidence). Those excluded units still enter the variance as zero contributions: the evaluation is a
  DOMAIN estimate, and conditioning on the number of domain records in each stratum would be wrong.
  Design weight w_i = N_h / n_h of the record's ORIGINAL sampling stratum h (unchanged by collapsing or exclusion).

LINEAR(IZED) ESTIMATOR  (accuracy and accuracy differences)
  R = Σ_D w_i y_i / Σ_D w_i  over domain records D (y_i = 1[correct], or d_i = c_Ai − c_Bi for a paired difference).
  Taylor linearization: e_i = w_i (y_i − R) for i in D, e_i = 0 for sampled non-domain units.
  V(R) = (1 / N_D²) Σ_c (1 − f_c) · n_c / (n_c − 1) · Σ_{i∈c} (e_i − ē_c)²,  f_c = n_c / N_c,  N_D = Σ_D w_i
  (stratified SRS without replacement; ē_c averages over all n_c sampled units of stratum c).
  Certainty strata (n_c = N_c, f_c = 1) contribute exactly 0.
  Degrees of freedom: Σ_c n_c − C over the C non-certainty variance strata. CI: R ± t_{df, 1−α/2} · SE.

RAO-WU RESCALING BOOTSTRAP  (non-linear metrics: precision, recall, F1, macro-F1; paired differences)
  For each non-certainty variance stratum c: draw m_c = n_c − 1 units with replacement from its n_c sampled units
  (domain records and excluded placeholders), counts r_i; multiplier
  a_i = 1 − λ_c + λ_c (n_c / m_c) r_i,  λ_c = sqrt(m_c (1 − f_c) / (n_c − 1)) = sqrt(1 − f_c).
  Certainty strata: a_i = 1 (fixed). Replicate weights w_i* = w_i a_i ≥ 0. The same multipliers are applied to every
  approach in a paired comparison, so pairing is preserved. Percentile intervals over B replicates; fixed seed.

ASSUMPTIONS / APPROXIMATIONS (see docs/METHODOLOGY_FREEZE.md)
  * Within-stratum fractional-interval systematic sampling is treated as SRS without replacement (usual, typically
    conservative when the implicit ordering by change type is informative).
  * Collapsed strata: the variance is computed as if the collapsed group were one stratum with f_c = n_c / N_c and
    the original (unequal) weights. This usually OVERSTATES the variance (between-stratum differences count as
    variance); the FPC of a collapsed group is itself an approximation.
  * Ratio estimators use first-order linearization; small domains can make it unstable.
  * Only sampling variance is represented; annotation (label) noise is not.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence

COLLAPSE_RULE = (
    "A sampled stratum with n_h = 1 and n_h < N_h (singleton, non-certainty) is merged into the non-certainty stratum "
    "of the SAME pair with n ≥ 2 and the largest N (ties: lexicographically smallest name); if the pair has none, the "
    "same rule within the same API identity; otherwise it is an error. Computed from the sampling design only "
    "(sampling_frame.jsonl), never from outcomes."
)


class DesignError(ValueError):
    pass


# =========================================================================== stratum collapsing (design only)

def collapse_strata(strata: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """strata: {name: {N, n, pair_id, api_identity}} -> {name: {variance_stratum, variance_stratum_N,
    variance_stratum_n, certainty, collapsed}}. Deterministic; depends on sizes and names only."""
    def certainty(s):
        return s["n"] == s["N"]

    target: dict[str, str] = {}
    for name, s in sorted(strata.items()):
        if s["n"] < 1:
            raise DesignError(f"stratum {name} has no sampled record; its population is not covered")
        if s["n"] > s["N"]:
            raise DesignError(f"stratum {name}: n={s['n']} > N={s['N']}")
        if s["n"] == 1 and not certainty(s):
            for scope in ("pair_id", "api_identity"):
                cands = [(o["N"], k) for k, o in strata.items()
                         if k != name and o[scope] == s[scope] and not certainty(o) and o["n"] >= 2]
                if cands:
                    best_n = max(c[0] for c in cands)
                    target[name] = min(k for n_, k in cands if n_ == best_n)
                    break
            else:
                raise DesignError(f"singleton stratum {name} has no eligible stratum to collapse into")
        else:
            target[name] = name
    groups: dict[str, list[str]] = defaultdict(list)
    for name, t in target.items():
        groups[t].append(name)
    out = {}
    for t, members in groups.items():
        vname = t if len(members) == 1 else t + "+collapsed"
        N = sum(strata[m]["N"] for m in members)
        n = sum(strata[m]["n"] for m in members)
        for m in members:
            out[m] = {"variance_stratum": vname, "variance_stratum_N": N, "variance_stratum_n": n,
                      "certainty": n == N, "collapsed": len(members) > 1, "collapsed_members": sorted(members)}
    return out


# =========================================================================== design object built from evaluated rows

@dataclass
class Design:
    """Evaluated records (in a fixed order) with their variance strata and design sizes."""
    ids: list[str]
    weights: list[float]
    strata: list[str]
    sizes: dict[str, tuple[int, int]]                     # variance stratum -> (N_c, n_c)
    members: dict[str, list[int]] = field(default_factory=dict)  # stratum -> indices into ids

    @classmethod
    def from_rows(cls, rows: Sequence[dict[str, Any]]) -> "Design":
        """rows: dicts with change_id, weight, stratum, N, n (prediction rows' `sampling` merged with change_id)."""
        order = sorted(range(len(rows)), key=lambda i: rows[i]["change_id"])
        ids, weights, strata, sizes, members = [], [], [], {}, defaultdict(list)
        for pos, i in enumerate(order):
            r = rows[i]
            ids.append(r["change_id"])
            weights.append(float(r["weight"]))
            strata.append(r["stratum"])
            sz = (int(r["N"]), int(r["n"]))
            if sizes.setdefault(r["stratum"], sz) != sz:
                raise DesignError(f"variance stratum {r['stratum']} has inconsistent sizes {sizes[r['stratum']]} vs {sz}")
            members[r["stratum"]].append(pos)
        d = cls(ids, weights, strata, sizes, dict(members))
        d.validate()
        return d

    def validate(self) -> None:
        for s, (N, n) in self.sizes.items():
            present = len(self.members[s])
            if not (1 <= n <= N):
                raise DesignError(f"{s}: invalid sizes N={N}, n={n}")
            if present > n:
                raise DesignError(f"{s}: {present} evaluated records but only n={n} sampled")
            if n < N and n < 2:
                raise DesignError(f"{s}: non-certainty stratum with n={n} < 2 must be collapsed (see COLLAPSE_RULE)")

    def order(self, values_by_id: dict[str, Any]) -> list[Any]:
        return [values_by_id[i] for i in self.ids]

    @property
    def n_included(self) -> int:
        return len(self.ids)

    @property
    def n_sampled(self) -> int:
        return sum(n for _, n in self.sizes.values())

    @property
    def noncertainty(self) -> list[str]:
        return sorted(s for s, (N, n) in self.sizes.items() if n < N)

    @property
    def df(self) -> int:
        return sum(self.sizes[s][1] for s in self.noncertainty) - len(self.noncertainty)

    def kish_n_eff(self) -> float:
        sw, sw2 = sum(self.weights), sum(w * w for w in self.weights)
        return sw * sw / sw2 if sw2 else 0.0

    def summary(self) -> dict[str, Any]:
        return {"n_included": self.n_included, "n_sampled_in_strata": self.n_sampled,
                "n_excluded_sampled": self.n_sampled - self.n_included,
                "sum_weights": sum(self.weights), "kish_n_eff": self.kish_n_eff(),
                "n_variance_strata": len(self.sizes), "n_certainty_strata": len(self.sizes) - len(self.noncertainty),
                "n_collapsed_strata": sum(1 for s in self.sizes if s.endswith("+collapsed")),
                "df": self.df}


# =========================================================================== linearized ratio estimator

def ratio_estimate(design: Design, y: Sequence[float], confidence: float = 0.95) -> dict[str, Any]:
    """Weighted mean of y over the evaluated (domain) records, with its design-based SE and t interval."""
    w = design.weights
    nd = sum(w)
    if nd <= 0:
        raise DesignError("no domain records")
    r = sum(wi * yi for wi, yi in zip(w, y)) / nd
    var = 0.0
    for s in design.noncertainty:
        N, n = design.sizes[s]
        e = [w[i] * (y[i] - r) for i in design.members[s]] + [0.0] * (n - len(design.members[s]))
        mean = sum(e) / n
        var += (1 - n / N) * n / (n - 1) * sum((x - mean) ** 2 for x in e)
    var /= nd * nd
    se = math.sqrt(var)
    df = design.df
    tcrit = t_ppf(1 - (1 - confidence) / 2, df) if df > 0 else None
    ci = [r - tcrit * se, r + tcrit * se] if tcrit is not None else [r, r]
    return {"estimate": r, "se": se, "variance": var, "df": df, "t_crit": tcrit, "ci": ci,
            "confidence": confidence,
            "method": "Taylor linearization; stratified SRS without replacement with FPC; domain estimation"}


# =========================================================================== Rao-Wu rescaling bootstrap

def rao_wu_multipliers(design: Design, n_replicates: int, seed: int) -> list[list[float]]:
    """Per-replicate weight multipliers for the evaluated records (certainty strata fixed at 1)."""
    rng = random.Random(seed)
    reps = []
    for _ in range(n_replicates):
        a = [1.0] * design.n_included
        for s in design.noncertainty:
            N, n = design.sizes[s]
            m = n - 1
            lam = math.sqrt(m * (1 - n / N) / (n - 1))
            idx = design.members[s]                       # domain records; positions len(idx).. are excluded units
            counts = [0] * n
            for _ in range(m):
                counts[rng.randrange(n)] += 1
            for j, i in enumerate(idx):
                a[i] = 1 - lam + lam * (n / m) * counts[j]
        reps.append(a)
    return reps


def percentile_ci(values: list[float], confidence: float) -> list[float]:
    v = sorted(values)
    if not v:
        return [math.nan, math.nan]
    alpha = (1 - confidence) / 2
    return [v[int(alpha * (len(v) - 1))], v[int((1 - alpha) * (len(v) - 1))]]


def bootstrap(design: Design, stat: Callable[[list[float]], float], n_replicates: int, seed: int,
              confidence: float) -> dict[str, Any]:
    """stat(weights) -> float. Returns point estimate, replicate SE, percentile CI."""
    point = stat(design.weights)
    vals = [stat([w * a for w, a in zip(design.weights, mult)])
            for mult in rao_wu_multipliers(design, n_replicates, seed)]
    mean = sum(vals) / len(vals) if vals else math.nan
    se = math.sqrt(sum((v - mean) ** 2 for v in vals) / (len(vals) - 1)) if len(vals) > 1 else math.nan
    return {"estimate": point, "bootstrap_se": se, "ci": percentile_ci(vals, confidence),
            "replicates": n_replicates, "seed": seed, "confidence": confidence,
            "method": "Rao-Wu rescaling bootstrap (m_h = n_h - 1), certainty strata fixed; percentile interval",
            "_values": vals}


# =========================================================================== Student t (regularized incomplete beta)

def _betacf(a: float, b: float, x: float) -> float:
    tiny, eps = 1e-300, 3e-16
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c if abs(1 + aa / c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c if abs(1 + aa / c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1) < eps:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def t_cdf(t: float, df: float) -> float:
    x = df / (df + t * t)
    tail = 0.5 * betainc(df / 2, 0.5, x)
    return 1 - tail if t >= 0 else tail


def t_ppf(p: float, df: float) -> float:
    lo, hi = -1e3, 1e3
    for _ in range(200):
        mid = (lo + hi) / 2
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def two_sided_t_pvalue(t: float, df: float) -> float:
    return min(1.0, 2 * (1 - t_cdf(abs(t), df)))


def holm(pvalues: dict[str, Optional[float]]) -> dict[str, Optional[float]]:
    """Holm-Bonferroni adjusted p-values (family = the given keys with a p-value)."""
    items = sorted(((p, k) for k, p in pvalues.items() if p is not None))
    m, out, running = len(items), {k: None for k in pvalues}, 0.0
    for rank, (p, k) in enumerate(items):
        running = max(running, min(1.0, (m - rank) * p))
        out[k] = running
    return out
