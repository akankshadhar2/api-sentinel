"""Evaluation interface: turn completed human annotations into labeled splits for the experiment runner.

Nothing here runs until annotation is finished. It is tested on synthetic annotation files only.

    build_gold_splits(eval_unlabeled.jsonl, annotations/pilot_v0.1/, out_dir)
        -> eval_representative.jsonl   API-balanced probability sample (carries design_weight)
        -> eval_targeted.jsonl         purposive difficult cases (report separately; never pooled)
        -> gold_report.json            exclusions, pending rows, disposition agreement, Cohen's kappa (overlap)

Final decision per record (docs/ANNOTATION_GUIDELINES.md §7a, §9):
- double-annotated (30): the adjudicated disposition/label when given, else the annotators' value if they agree,
  else `pending` (not usable yet);
- single-annotated: the annotator's own row, which must have review_status annotated/adjudicated.
Only disposition `labeled` with a valid label becomes gold. `not_a_change` / `insufficient_evidence` rows are
excluded from label metrics and counted in the report; nothing is guessed.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from ..dataset.store import dumps, write_jsonl, write_text
from .llm_outputs import LABELS
from .records import read_jsonl

DISPOSITIONS = ("labeled", "not_a_change", "insufficient_evidence")
DONE = ("annotated", "adjudicated")


class GoldError(ValueError):
    pass


def _norm(v: Any) -> Optional[str]:
    return None if v in (None, "") else str(v).strip()


def cohen_kappa(a: list[str], b: list[str]) -> Optional[float]:
    if not a:
        return None
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return None if pe == 1 else (po - pe) / (1 - pe)


def _check(cid: str, disp: Optional[str], label: Optional[str], who: str) -> None:
    if disp not in DISPOSITIONS:
        raise GoldError(f"{cid} ({who}): disposition {disp!r} not in {DISPOSITIONS}")
    if disp == "labeled" and label not in LABELS:
        raise GoldError(f"{cid} ({who}): disposition labeled requires a gold_label in {LABELS}, got {label!r}")
    if disp != "labeled" and label is not None:
        raise GoldError(f"{cid} ({who}): disposition {disp} must leave gold_label empty")


def final_decisions(ann_dir: Path, annotators: tuple[str, ...] = ("annotator_A", "annotator_B")) -> tuple[dict, dict]:
    rows: dict[str, dict[str, dict]] = {}
    for a in annotators:
        for r in read_jsonl(ann_dir / "assignments" / f"{a}.jsonl"):
            rows.setdefault(r["candidate_id"], {})[a] = r
    with open(ann_dir / "adjudication_template.csv") as fh:
        adj = {r["candidate_id"]: r for r in csv.DictReader(fh)}

    decisions, agreement_pairs = {}, {"disposition": [], "label": []}
    for cid, per in rows.items():
        done = {a: r for a, r in per.items() if r.get("review_status") in DONE}
        if len(per) == 2:  # double-annotated
            if len(done) < 2:
                decisions[cid] = {"status": "pending", "why": "not annotated by both annotators"}
                continue
            (a1, r1), (a2, r2) = sorted(done.items())
            d1, d2 = _norm(r1.get("disposition")), _norm(r2.get("disposition"))
            l1, l2 = _norm(r1.get("gold_label")), _norm(r2.get("gold_label"))
            _check(cid, d1, l1, a1)
            _check(cid, d2, l2, a2)
            agreement_pairs["disposition"].append((d1, d2))
            if d1 == d2 == "labeled":
                agreement_pairs["label"].append((l1, l2))
            a = adj.get(cid, {})
            disp = _norm(a.get("adjudicated_disposition")) or (d1 if d1 == d2 else None)
            label = _norm(a.get("adjudicated_label")) or (l1 if (d1 == d2 == "labeled" and l1 == l2) else None)
            if disp is None or (disp == "labeled" and label is None):
                decisions[cid] = {"status": "pending", "why": "annotators disagree and no adjudication recorded"}
                continue
            _check(cid, disp, label if disp == "labeled" else None, "final")
            src = "adjudicated" if _norm(a.get("adjudicated_disposition")) or _norm(a.get("adjudicated_label")) \
                else "double_agreed"
            decisions[cid] = {"status": "final", "disposition": disp,
                              "gold_label": label if disp == "labeled" else None, "gold_source": src}
        else:
            (a1, r1), = per.items()
            if a1 not in done:
                decisions[cid] = {"status": "pending", "why": "not annotated"}
                continue
            d1, l1 = _norm(r1.get("disposition")), _norm(r1.get("gold_label"))
            _check(cid, d1, l1, a1)
            decisions[cid] = {"status": "final", "disposition": d1, "gold_label": l1, "gold_source": "single"}
    return decisions, agreement_pairs


def build_gold_splits(eval_unlabeled: Path, ann_dir: Path, out_dir: Path, *, force: bool = False) -> dict:
    records = read_jsonl(eval_unlabeled)
    decisions, pairs = final_decisions(ann_dir)
    missing = [r["change_id"] for r in records if r["change_id"] not in decisions]
    if missing:
        raise GoldError(f"{len(missing)} evaluation records have no annotation row, e.g. {missing[:3]}")
    splits: dict[str, list[dict]] = {"representative": [], "targeted": []}
    report: dict[str, Any] = {"by_sample_set": {}}
    for r in records:
        d = decisions[r["change_id"]]
        if d["status"] == "final" and d["disposition"] == "labeled":
            splits[r["sample_set"]].append({**r, "gold_label": d["gold_label"], "gold_source": d["gold_source"]})
    for s in ("representative", "targeted"):
        mine = [decisions[r["change_id"]] for r in records if r["sample_set"] == s]
        report["by_sample_set"][s] = {
            "n_records": len(mine),
            "n_gold": len(splits[s]),
            "n_pending": sum(d["status"] == "pending" for d in mine),
            "n_excluded": dict(Counter(d["disposition"] for d in mine
                                       if d["status"] == "final" and d["disposition"] != "labeled")),
        }
    rep = [r for r in records if r["sample_set"] == "representative"]
    w_all = sum(r["design_weight"] for r in rep)
    w_excl = sum(r["design_weight"] for r in rep if decisions[r["change_id"]].get("disposition") in
                 ("not_a_change", "insufficient_evidence"))
    report["representative_weighted_excluded_share"] = (w_excl / w_all) if w_all else None
    dp, lp = pairs["disposition"], pairs["label"]
    report["agreement"] = {
        "n_overlap_annotated": len(dp),
        "disposition_agreement": (sum(a == b for a, b in dp) / len(dp)) if dp else None,
        "n_both_labeled": len(lp),
        "label_percent_agreement": (sum(a == b for a, b in lp) / len(lp)) if lp else None,
        "label_cohen_kappa": cohen_kappa([a for a, _ in lp], [b for _, b in lp]),
        "note": "agreement between human annotators (not model accuracy)",
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(out_dir / "eval_representative.jsonl", splits["representative"], force=force)
    write_jsonl(out_dir / "eval_targeted.jsonl", splits["targeted"], force=force)
    write_text(out_dir / "gold_report.json", dumps(report), force=force)
    return report
