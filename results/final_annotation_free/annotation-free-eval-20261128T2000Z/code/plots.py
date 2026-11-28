"""Figures from ../tables/*.csv only (so every figure shows exactly the reported numbers). Needs matplotlib.

    <python with matplotlib> code/plots.py
"""

import csv
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

EXP = Path(__file__).resolve().parents[1]
T, F = EXP / "tables", EXP / "figures"
F.mkdir(exist_ok=True)
COL = {"rules_v1": "#4C72B0", "oasdiff_severity": "#8C8C8C", "llm_impact_v3": "#DD8452",
       "llm_v3_with_rules_fallback": "#C44E52", "documented_oasdiff_level": "#8C8C8C"}


def rows(name):
    return list(csv.DictReader(open(T / name)))


def ci(s):
    lo, hi = s.strip("[]").split(",")
    return float(lo), float(hi)


# 1. main synthetic metrics with bootstrap CIs (primary pipeline)
r = rows("synthetic_primary_main.csv")
fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), sharey=True)
for ax, (metric, cicol, title) in zip(axes, (("accuracy", "accuracy_ci95", "Accuracy"),
                                              ("macro_f1", "macro_f1_ci95", "Macro-F1"))):
    names = [x["method"] for x in r]
    vals = [float(x[metric]) for x in r]
    lo_hi = [ci(x[cicol]) for x in r]
    err = [[v - lo for v, (lo, _) in zip(vals, lo_hi)], [hi - v for v, (_, hi) in zip(vals, lo_hi)]]
    ax.bar(range(len(names)), vals, color=[COL[n] for n in names], yerr=err, capsize=4)
    ax.set_xticks(range(len(names)), [n.replace("_", "\n") for n in names], fontsize=8)
    ax.set_title(f"{title} (n=23, 95% bootstrap CI)")
    ax.set_ylim(0, 1)
    for i, v in enumerate(vals):
        ax.text(i, 0.03, f"{v:.2f}", ha="center", color="white", fontsize=9, fontweight="bold")
fig.suptitle("Synthetic benchmark v0.1, end-to-end pipeline (labels: provisional, designed with the seeded change)",
             fontsize=9)
fig.tight_layout()
fig.savefig(F / "fig1_synthetic_main_metrics.png", dpi=150)

# 2. per-class F1
r = rows("synthetic_primary_per_class.csv")
methods = ["rules_v1", "oasdiff_severity", "llm_impact_v3"]
classes = ["BREAKING", "POTENTIALLY_BREAKING", "NON_BREAKING"]
fig, ax = plt.subplots(figsize=(8, 3.6))
for i, m in enumerate(methods):
    v = [float(next(x["f1"] for x in r if x["method"] == m and x["class"] == c)) for c in classes]
    ax.bar([j + i * 0.27 for j in range(3)], v, width=0.27, color=COL[m], label=m)
sup = {c: next(x["support"] for x in r if x["class"] == c) for c in classes}
ax.set_xticks([j + 0.27 for j in range(3)], [f"{c}\n(support {sup[c]})" for c in classes], fontsize=8)
ax.set_ylim(0, 1)
ax.set_ylabel("F1")
ax.legend(fontsize=8)
ax.set_title("Per-class F1, synthetic benchmark (end-to-end)", fontsize=10)
fig.tight_layout()
fig.savefig(F / "fig2_synthetic_per_class_f1.png", dpi=150)

# 3. confusion matrices
r = rows("synthetic_primary_confusion.csv")
fig, axes = plt.subplots(1, 3, figsize=(12, 3.6))
for ax, m in zip(axes, methods):
    sub = [x for x in r if x["method"] == m]
    cols = [k for k in sub[0] if k.startswith("pred_")]
    mat = [[int(x[c]) for c in cols] for x in sub]
    ax.imshow(mat, cmap="Blues", vmin=0, vmax=12)
    ax.set_xticks(range(len(cols)), [c[5:] for c in cols])
    ax.set_yticks(range(3), ["B", "PB", "NB"])
    ax.set_xlabel("predicted")
    ax.set_ylabel("gold (synthetic)")
    for i, row in enumerate(mat):
        for j, v in enumerate(row):
            ax.text(j, i, v, ha="center", va="center", color="white" if v > 6 else "black")
    ax.set_title(m, fontsize=10)
fig.tight_layout()
fig.savefig(F / "fig3_synthetic_confusion.png", dpi=150)

# 4. pilot change-type distribution (population)
r = rows("pilot_change_types.csv")
fig, ax = plt.subplots(figsize=(8, 5))
ax.barh([x["change_type"] for x in r][::-1], [int(x["n"]) for x in r][::-1], color="#4C72B0")
ax.set_xlabel("contract changes (all 15 pairs, n=2,318)")
ax.set_title("Real API pilot: normalized change types", fontsize=10)
fig.tight_layout()
fig.savefig(F / "fig4_pilot_change_types.png", dpi=150)

# 5. pilot sample cross-tabs (agreement, not accuracy)
r = rows("pilot_sample_crosstabs.csv")
pairs = [("rules", "llm"), ("severity", "llm"), ("rules", "severity")]
fig, axes = plt.subplots(1, 3, figsize=(12, 3.8))
for ax, (a, b) in zip(axes, pairs):
    sub = [x for x in r if x["row_method"] == a and x["col_method"] == b]
    cols = ["col_B", "col_PB", "col_NB"]
    mat = [[int(x[c]) for c in cols] for x in sub]
    ax.imshow(mat, cmap="Greens")
    ax.set_xticks(range(3), [c.split("_")[-1] for c in cols])
    ax.set_yticks(range(3), ["B", "PB", "NB"])
    ax.set_xlabel(b)
    ax.set_ylabel(a)
    mx = max(max(row) for row in mat)
    for i, row in enumerate(mat):
        for j, v in enumerate(row):
            ax.text(j, i, v, ha="center", va="center", color="white" if v > mx / 2 else "black")
    ax.set_title(f"{a} vs {b}", fontsize=10)
fig.suptitle("Real API pilot sample: method agreement (no gold labels; agreement is not accuracy)", fontsize=9)
fig.tight_layout()
fig.savefig(F / "fig5_pilot_agreement.png", dpi=150)

# 6. LLM reliability
r = rows("llm_reliability.csv")
fig, ax = plt.subplots(figsize=(8, 2.8))
left = [0] * len(r)
for status, c in (("accepted", "#55A868"), ("rejected", "#C44E52"), ("refused", "#8172B3"), ("error", "#937860")):
    v = [int(x[status]) / int(x["n_calls"]) for x in r]
    ax.barh([x["source"] for x in r], v, left=left, color=c, label=status)
    left = [a + b for a, b in zip(left, v)]
ax.set_xlim(0, 1)
ax.set_xlabel("share of LLM calls")
ax.legend(fontsize=8, ncol=4, loc="lower right")
ax.set_title("LLM impact v3 (gpt-4.1-2025-04-14): validator outcomes", fontsize=10)
fig.tight_layout()
fig.savefig(F / "fig6_llm_reliability.png", dpi=150)
print("figures:", sorted(p.name for p in F.glob("*.png")))
