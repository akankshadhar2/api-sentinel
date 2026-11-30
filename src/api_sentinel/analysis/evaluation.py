"""Gold-label evaluation pipeline: completed human annotations -> labeled evaluation splits.

Nothing here invents labels. Until annotation and adjudication are complete it refuses to write evaluation files.

    build_gold_splits(eval_unlabeled.jsonl, annotations/pilot_v0.1/, out_dir)

writes, ONLY when every one of the 180 records has a final decision:
    <out_dir>/eval_representative.jsonl   API-balanced probability sample, with design_weight + stratum verified
                                          against sampling_frame.jsonl (for weighted metrics)
    <out_dir>/eval_targeted.jsonl         purposive difficult cases: no weights; reported separately
    <out_dir>/gold_report.json            decisions, exclusions, pending, adjudication counts, agreement, input checksums
With pending records it writes only `<out_dir>/gold_report.json` with status "incomplete" (or, with
allow_partial=True, the splits into `<out_dir>_partial/`, which no shipped config reads).

Final decision per record (docs/ANNOTATION_GUIDELINES.md §7a, §9):
- double-annotated (30): both annotators must have finished (review_status annotated, annotator, annotated_at).
  * agree on disposition (and label, if labeled) -> final ("double_agreed"); agreements need no adjudication;
  * disagree -> final ONLY with a recorded adjudication: adjudicated_disposition (+ adjudicated_label when
    labeled), adjudicator and adjudicated_at; otherwise pending.
- single-annotated (150): final when the row is finished (review_status annotated/adjudicated, annotator,
  annotated_at).
Only disposition `labeled` produces a gold record. `not_a_change` / `insufficient_evidence` are counted as excluded
(never treated as a label). Dispositions and labels are validated; a label on an excluded disposition is an error.
"""

from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from ..dataset.store import dumps, sha256_file, write_jsonl, write_text
from ..experiments.survey import COLLAPSE_RULE, collapse_strata
from .llm_outputs import LABELS
from .records import read_jsonl

DISPOSITIONS = ("labeled", "not_a_change", "insufficient_evidence")
DONE = ("annotated", "adjudicated")
ANNOTATORS = ("annotator_A", "annotator_B")
GOLD_VERSION = "gold-pipeline-1"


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


def _finished(r: dict) -> bool:
    return r.get("review_status") in DONE and bool(_norm(r.get("annotator"))) and bool(_norm(r.get("annotated_at")))


def final_decisions(ann_dir: Path, annotators: tuple[str, ...] = ANNOTATORS) -> tuple[dict, dict]:
    """Returns ({candidate_id: decision}, agreement pairs). A decision has status final|pending."""
    rows: dict[str, dict[str, dict]] = {}
    for a in annotators:
        for r in read_jsonl(ann_dir / "assignments" / f"{a}.jsonl"):
            rows.setdefault(r["candidate_id"], {})[a] = r
    with open(ann_dir / "adjudication_template.csv") as fh:
        adj = {r["candidate_id"]: r for r in csv.DictReader(fh)}

    decisions: dict[str, dict] = {}
    pairs: dict[str, list] = {"disposition": [], "label": []}
    for cid, per in rows.items():
        if len(per) == 2:
            if not all(_finished(r) for r in per.values()):
                decisions[cid] = {"status": "pending", "why": "not finished by both annotators", "double": True}
                continue
            (a1, r1), (a2, r2) = sorted(per.items())
            d1, d2 = _norm(r1.get("disposition")), _norm(r2.get("disposition"))
            l1, l2 = _norm(r1.get("gold_label")), _norm(r2.get("gold_label"))
            _check(cid, d1, l1, a1)
            _check(cid, d2, l2, a2)
            pairs["disposition"].append((cid, d1, d2))
            if d1 == d2 == "labeled":
                pairs["label"].append((cid, l1, l2))
            if d1 == d2 and l1 == l2:
                decisions[cid] = {"status": "final", "disposition": d1, "gold_label": l1,
                                  "gold_source": "double_agreed", "double": True}
                continue
            a = adj.get(cid, {})
            ad, al = _norm(a.get("adjudicated_disposition")), _norm(a.get("adjudicated_label"))
            if not ad or not _norm(a.get("adjudicator")) or not _norm(a.get("adjudicated_at")):
                decisions[cid] = {"status": "pending", "double": True,
                                  "why": "annotators disagree; adjudication (disposition, adjudicator, date) missing"}
                continue
            if ad == "labeled" and not al:
                decisions[cid] = {"status": "pending", "double": True, "why": "adjudicated as labeled without a label"}
                continue
            _check(cid, ad, al, "adjudication")
            decisions[cid] = {"status": "final", "disposition": ad, "gold_label": al,
                              "gold_source": "adjudicated", "double": True}
        else:
            (a1, r1), = per.items()
            if not _finished(r1):
                decisions[cid] = {"status": "pending", "why": "not finished", "double": False}
                continue
            d1, l1 = _norm(r1.get("disposition")), _norm(r1.get("gold_label"))
            _check(cid, d1, l1, a1)
            decisions[cid] = {"status": "final", "disposition": d1, "gold_label": l1, "gold_source": "single",
                              "double": False}
    return decisions, pairs


def verify_weights(records: list[dict], frame: dict[str, dict]) -> list[str]:
    """Representative records must carry the frame's design weight (= 1/inclusion probability); targeted none."""
    problems = []
    for r in records:
        f = frame.get(r["change_id"])
        if f is None:
            problems.append(f"{r['change_id']}: not in the sampling frame")
            continue
        if f["sample_set"] != r["sample_set"]:
            problems.append(f"{r['change_id']}: sample_set {r['sample_set']} != frame {f['sample_set']}")
        if r["sample_set"] == "representative":
            w = r.get("design_weight")
            if w is None or w != f["design_weight"] or abs(w * f["inclusion_probability"] - 1) > 1e-9:
                problems.append(f"{r['change_id']}: design_weight {w} does not match the frame "
                                f"({f['design_weight']}, pi={f['inclusion_probability']})")
        elif r.get("design_weight") is not None:
            problems.append(f"{r['change_id']}: targeted record must not carry a design weight")
    return problems


def variance_design(frame: dict[str, dict]) -> dict[str, dict]:
    """Pre-declared variance strata from the SAMPLING DESIGN only (no outcomes): every sampling stratum of the frame
    with its N, n, pair and API, collapsed by COLLAPSE_RULE."""
    strata: dict[str, dict] = {}
    for r in frame.values():
        s = strata.setdefault(r["stratum"], {"N": r["stratum_N"], "n": r["stratum_n"], "pair_id": r["pair_id"],
                                             "api_identity": r["api_identity"]})
        if (s["N"], s["n"]) != (r["stratum_N"], r["stratum_n"]):
            raise GoldError(f"sampling frame has inconsistent sizes for stratum {r['stratum']}")
    return collapse_strata(strata)


def _agreement(pairs: list[tuple], ids: Optional[set] = None) -> dict:
    sel = [(a, b) for cid, a, b in pairs if ids is None or cid in ids]
    return {"n": len(sel), "percent_agreement": (sum(a == b for a, b in sel) / len(sel)) if sel else None,
            "cohen_kappa": cohen_kappa([a for a, _ in sel], [b for _, b in sel])}


def build_gold_splits(eval_unlabeled: Path, ann_dir: Path, out_dir: Path, *, allow_partial: bool = False,
                      force: bool = False) -> dict:
    records = read_jsonl(eval_unlabeled)
    frame = {r["candidate_id"]: r for r in read_jsonl(ann_dir / "sampling_frame.jsonl")}
    decisions, pairs = final_decisions(ann_dir)
    missing = [r["change_id"] for r in records if r["change_id"] not in decisions]
    if missing:
        raise GoldError(f"{len(missing)} evaluation records have no annotation row, e.g. {missing[:3]}")
    weight_problems = verify_weights(records, frame)
    if weight_problems:
        raise GoldError(f"sampling weights do not match the sampling frame: {weight_problems[:3]}")

    vdesign = variance_design(frame)
    splits: dict[str, list[dict]] = {"representative": [], "targeted": []}
    for r in records:
        d = decisions[r["change_id"]]
        if d["status"] == "final" and d["disposition"] == "labeled":
            extra = {}
            if r["sample_set"] == "representative":
                f = frame[r["change_id"]]
                v = vdesign[f["stratum"]]
                extra = {"stratum": f["stratum"], "stratum_N": f["stratum_N"], "stratum_n": f["stratum_n"],
                         "inclusion_probability": f["inclusion_probability"],
                         "variance_stratum": v["variance_stratum"], "variance_stratum_N": v["variance_stratum_N"],
                         "variance_stratum_n": v["variance_stratum_n"]}
            splits[r["sample_set"]].append({**r, **extra, "gold_label": d["gold_label"],
                                            "gold_source": d["gold_source"]})

    by_set = {}
    for s in ("representative", "targeted"):
        mine = [(r, decisions[r["change_id"]]) for r in records if r["sample_set"] == s]
        by_set[s] = {
            "n_records": len(mine),
            "n_gold": len(splits[s]),
            "n_pending": sum(d["status"] == "pending" for _, d in mine),
            "pending_ids": [r["change_id"] for r, d in mine if d["status"] == "pending"],
            "n_excluded": dict(Counter(d["disposition"] for _, d in mine
                                       if d["status"] == "final" and d["disposition"] != "labeled")),
            "gold_source": dict(Counter(d["gold_source"] for _, d in mine if d["status"] == "final")),
        }
    rep = [r for r in records if r["sample_set"] == "representative"]
    w_all = sum(r["design_weight"] for r in rep)
    w_excl = sum(r["design_weight"] for r in rep
                 if decisions[r["change_id"]].get("disposition") in ("not_a_change", "insufficient_evidence"))
    rep_ids = {r["change_id"] for r in rep}
    tgt_ids = {r["change_id"] for r in records if r["sample_set"] == "targeted"}
    n_pending = sum(v["n_pending"] for v in by_set.values())
    complete = n_pending == 0
    report: dict[str, Any] = {
        "gold_pipeline_version": GOLD_VERSION,
        "status": "complete" if complete else "incomplete",
        "by_sample_set": by_set,
        "n_adjudicated": sum(d.get("gold_source") == "adjudicated" for d in decisions.values()),
        "representative_weighted_excluded_share": (w_excl / w_all) if w_all else None,
        "variance_design": {"collapse_rule": COLLAPSE_RULE,
                            "collapsed": {k: v["variance_stratum"] for k, v in sorted(vdesign.items()) if v["collapsed"]},
                            "n_certainty_strata": sum(1 for v in {x["variance_stratum"]: x for x in vdesign.values()}.values()
                                                      if v["certainty"])},
        "agreement": {
            "note": "agreement between human annotators on the shared double-annotated records (not model accuracy)",
            "disposition": {"all": _agreement(pairs["disposition"]),
                            "representative": _agreement(pairs["disposition"], rep_ids),
                            "targeted": _agreement(pairs["disposition"], tgt_ids)},
            "label_where_both_labeled": {"all": _agreement(pairs["label"]),
                                         "representative": _agreement(pairs["label"], rep_ids),
                                         "targeted": _agreement(pairs["label"], tgt_ids)},
        },
        "inputs_sha256": {
            "eval_unlabeled": sha256_file(eval_unlabeled),
            "sampling_frame": sha256_file(ann_dir / "sampling_frame.jsonl"),
            "adjudication_template": sha256_file(ann_dir / "adjudication_template.csv"),
            **{f"assignments/{a}.jsonl": sha256_file(ann_dir / "assignments" / f"{a}.jsonl") for a in ANNOTATORS},
        },
    }
    if complete:
        target = out_dir
    elif allow_partial:
        target = out_dir.with_name(out_dir.name + "_partial")
        report["warning"] = "PARTIAL: pending records omitted; not for final evaluation"
    else:
        report["warning"] = (f"{n_pending} record(s) pending: no evaluation files written. Finish annotation and "
                             "adjudication (or pass allow_partial for a clearly marked partial build).")
        write_text(out_dir / "gold_report.json", dumps(report), force=True)
        return report
    write_jsonl(target / "eval_representative.jsonl", splits["representative"], force=force)
    write_jsonl(target / "eval_targeted.jsonl", splits["targeted"], force=force)
    write_text(target / "gold_report.json", dumps(report), force=force)
    return report
