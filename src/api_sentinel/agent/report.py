"""Results report for one experiment run: every number is computed from the run's files, never typed by hand.

    python -m api_sentinel.agent report results/agent/<run>      -> <run>/report/results.md, per_change.csv, figure.svg

Sections
  1. Main metrics per condition (Workstream 2's metric definitions, final test suite)
  2. Raw generation quality per round. The final suite of a feedback condition keeps conclusive tests from both rounds,
     so its validity is partly selection; the per-round counts show what the model itself produced in each round.
  3. Per-change detection matrix (ground truth vs each condition) for error analysis
  4. Paired exact McNemar tests against the first condition
  5. Cost
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from api_sentinel.experiments.compare import mcnemar_exact

OUTCOMES = ["CONFIRMED_REGRESSION", "COMPATIBLE", "BEHAVIOR_CHANGED", "INCONCLUSIVE", "INVALID_TEST",
            "EXECUTION_ERROR"]
CONCLUSIVE = {"CONFIRMED_REGRESSION", "COMPATIBLE", "BEHAVIOR_CHANGED"}


def _rows(cdir: Path) -> list[dict]:
    return [json.loads(line) for line in (cdir / "changes.jsonl").read_text(encoding="utf-8").splitlines() if line]


def _agents(row: dict) -> list[dict]:
    return row["agent"] if isinstance(row["agent"], list) else [row["agent"]]


def _fmt(v: Any, pct: bool = False) -> str:
    if v is None:
        return "–"
    if isinstance(v, float):
        return f"{v:.3f}"
    return str(v)


def load_run(run_dir: Path) -> dict[str, dict]:
    meta = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    out = {}
    for name in meta["conditions"]:
        cdir = run_dir / name
        out[name] = {"metrics": json.loads((cdir / "metrics.json").read_text(encoding="utf-8")),
                     "rows": _rows(cdir), "condition": meta["conditions"][name]["condition"]}
    return out


def round_counts(rows: list[dict], round_index: int) -> Optional[Counter]:
    c: Counter = Counter()
    seen = False
    for row in rows:
        for a in _agents(row):
            rounds = a["round_outcomes"]
            if len(rounds) > round_index:
                seen = True
                c.update(rounds[round_index])
    return c if seen else None


def per_unit(rows: list[dict]) -> dict[str, dict]:
    out = {}
    for r in rows:
        outs = [v["outcome"] for v in r["verdicts"]]
        out[r["change_id"]] = {"seeded": bool(r["seeded_regression"]),
                               "detected": "CONFIRMED_REGRESSION" in outs,
                               "covered": any(o in CONCLUSIVE for o in outs),
                               "change_type": r["change_type"]}
    return out


def svg_figure(results: dict[str, dict]) -> str:
    """Grouped bar chart: recall, first-answer validity, coverage, (1 - inconclusive) per condition. Plain SVG."""
    metrics = [("Detection recall", lambda m: m["regression_detection"]["recall"]),
               ("Detection F1", lambda m: m["regression_detection"]["f1"]),
               ("First-answer validity", lambda m: m["validity"]["first_attempt_valid_rate"]),
               ("Coverage", lambda m: m["coverage"]["change_coverage"])]
    colors = ["#2a78d6", "#eb6834", "#1baf7a", "#6250d6"]
    names = list(results)
    w, h, left, bottom, top = 760, 340, 50, 60, 30
    plot_w, plot_h = w - left - 20, h - bottom - top
    group_w = plot_w / len(metrics)
    bar_w = min(26, (group_w - 30) / len(names))
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" font-family="sans-serif" font-size="12">',
             f'<rect width="{w}" height="{h}" fill="white"/>']
    for t in range(0, 11, 2):
        y = top + plot_h * (1 - t / 10)
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{w - 20}" y2="{y:.1f}" stroke="#e1e0d9"/>')
        parts.append(f'<text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end" fill="#52514e">{t / 10:.1f}</text>')
    for gi, (label, fn) in enumerate(metrics):
        gx = left + gi * group_w + (group_w - bar_w * len(names)) / 2
        for ci, n in enumerate(names):
            v = fn(results[n]["metrics"]) or 0.0
            bh = plot_h * v
            x, y = gx + ci * bar_w, top + plot_h - bh
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w - 3:.1f}" height="{bh:.1f}" '
                         f'fill="{colors[ci % len(colors)]}"><title>{n}: {v:.3f}</title></rect>')
            parts.append(f'<text x="{x + (bar_w - 3) / 2:.1f}" y="{y - 3:.1f}" text-anchor="middle" '
                         f'font-size="10" fill="#0b0b0b">{v:.2f}</text>')
        parts.append(f'<text x="{left + gi * group_w + group_w / 2:.1f}" y="{top + plot_h + 18}" '
                     f'text-anchor="middle" fill="#0b0b0b">{label}</text>')
    lx = left
    for ci, n in enumerate(names):
        parts.append(f'<rect x="{lx}" y="{h - 22}" width="10" height="10" fill="{colors[ci % len(colors)]}"/>')
        parts.append(f'<text x="{lx + 14}" y="{h - 13}" fill="#52514e">{n}</text>')
        lx += 30 + 7 * len(n)
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def build_report(run_dir: str | Path) -> Path:
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    results = load_run(run_dir)
    names = list(results)
    base = names[0]
    out = run_dir / "report"
    out.mkdir(exist_ok=True)
    L: list[str] = [f"# Results: `{meta['run_id']}`", "",
                    f"Model `{meta['model']['provider']}/{meta['model']['name']}` (temperature "
                    f"{meta['model']['temperature']}), prompt `{meta['prompt']['template']}`, "
                    f"{meta['benchmark']['n_tasks']} tasks, benchmark sha256 `{meta['benchmark']['sha256'][:12]}`, "
                    f"git `{(meta['git'].get('commit') or '')[:10]}`. Generated by `api_sentinel.agent.report`.", ""]

    L += ["## 1. Main metrics (final test suite)", "", "| Metric | " + " | ".join(names) + " |",
          "|---|" + "---|" * len(names)]
    rows_spec = [
        ("Seeded regressions detected (TP / positives)", lambda m: f"{m['regression_detection']['tp']} / "
         f"{m['n_seeded_regressions']}"),
        ("Detection recall", lambda m: _fmt(m["regression_detection"]["recall"])),
        ("Detection precision", lambda m: _fmt(m["regression_detection"]["precision"])),
        ("Detection F1", lambda m: _fmt(m["regression_detection"]["f1"])),
        ("False-positive rate (changes)", lambda m: _fmt(m["regression_detection"]["false_positive_rate"])),
        ("First-answer validity", lambda m: _fmt(m["validity"]["first_attempt_valid_rate"])),
        ("Final-suite validity", lambda m: _fmt(m["validity"]["valid_rate"])),
        ("Final-suite inconclusive rate", lambda m: _fmt(m["validity"]["inconclusive_rate"])),
        ("Conclusive tests / tests in suite", lambda m: _fmt(m["validity"]["conclusive_rate"])),
        ("Coverage (changes with >= 1 conclusive test)", lambda m: _fmt(m["coverage"]["change_coverage"])),
        ("Compatibility-test coverage", lambda m: _fmt(m["coverage"]["compatibility_test_coverage"])),
        ("Mean categories per change", lambda m: _fmt(m["coverage"]["mean_categories_per_change"])),
        ("V2-outcome prediction accuracy", lambda m: _fmt(m["prediction"]["v2_outcome_accuracy"])),
        ("Tests recovered by feedback", lambda m: _fmt(m["agent"]["tests_recovered_by_feedback"])),
        ("Memory hit rate", lambda m: _fmt(m["agent"]["memory_hit_rate"])),
        ("Mean top-1 similarity", lambda m: _fmt(m["agent"]["mean_top_similarity"])),
    ]
    for label, fn in rows_spec:
        L.append(f"| {label} | " + " | ".join(fn(results[n]["metrics"]) for n in names) + " |")

    L += ["", "## 2. Raw generation quality per round (all tests the model produced in that round)", "",
          "| Condition | Round | Tests | " + " | ".join(OUTCOMES) + " | Usable (conclusive) |",
          "|---|---|---|" + "---|" * len(OUTCOMES) + "---|"]
    for n in names:
        for ri in (0, 1):
            c = round_counts(results[n]["rows"], ri)
            if c is None:
                continue
            total = sum(c.values())
            usable = sum(c[o] for o in CONCLUSIVE)
            L.append(f"| {n} | {ri + 1} | {total} | " + " | ".join(str(c[o]) for o in OUTCOMES)
                     + f" | {usable} ({usable / total:.3f}) |" if total else f"| {n} | {ri + 1} | 0 |")

    units = {n: per_unit(results[n]["rows"]) for n in names}
    order = list(units[base])
    L += ["", "## 3. Per-change detection (✓ = a test confirmed a regression)", "",
          "| Change | Type | Seeded regression | " + " | ".join(names) + " |", "|---|---|---|" + "---|" * len(names)]
    with open(out / "per_change.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["change_id", "change_type", "seeded_regression",
                    *[f"{n}_{k}" for n in names for k in ("detected", "covered")]])
        for u in order:
            b = units[base][u]
            cells = []
            for n in names:
                x = units[n].get(u)
                mark = "–" if x is None else ("✓" if x["detected"] else "✗")
                if x is not None and x["detected"] != b["seeded"]:
                    mark += " (wrong)"
                cells.append(mark)
            L.append(f"| {u} | {b['change_type']} | {'yes' if b['seeded'] else 'no'} | " + " | ".join(cells) + " |")
            w.writerow([u, b["change_type"], b["seeded"],
                        *[v for n in names for v in (units[n].get(u, {}).get("detected"),
                                                     units[n].get(u, {}).get("covered"))]])

    L += ["", f"## 4. Paired exact McNemar tests against `{base}`", "",
          "| Condition | Outcome | Better than baseline | Worse | p (two-sided) |", "|---|---|---|---|---|"]
    for n in names[1:]:
        for key, label in (("correct", "detection correct"), ("covered", "covered")):
            def ok(x, key=key):
                return (x["detected"] == x["seeded"]) if key == "correct" else x["covered"]
            better = sum(1 for u in order if ok(units[n][u]) and not ok(units[base][u]))
            worse = sum(1 for u in order if not ok(units[n][u]) and ok(units[base][u]))
            L.append(f"| {n} | {label} | {better} | {worse} | {mcnemar_exact(better, worse):.3f} |")

    L += ["", "## 5. Cost", "", "| Condition | LLM calls | Input tokens | Output tokens | Generation latency p50 (s) |",
          "|---|---|---|---|---|"]
    for n in names:
        c = results[n]["metrics"]["cost"]
        p50 = c["generation_latency_ms_p50"]
        L.append(f"| {n} | {c['llm_calls']} | {c['input_tokens']} | {c['output_tokens']} | "
                 f"{'–' if p50 is None else f'{p50 / 1000:.1f}'} |")
    L += ["", "![Main metrics per condition](figure.svg)", ""]
    (out / "results.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    (out / "figure.svg").write_text(svg_figure(results), encoding="utf-8")
    return out
