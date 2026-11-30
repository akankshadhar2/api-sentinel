"""Deterministic annotation sampler for the real-world pilot.

Reads the committed candidate changes (never modifies them) and writes the annotation sample:

    representative.jsonl        150 stratified records       (annotator-facing)
    targeted_review.jsonl        30 difficult/uncertain ones  (annotator-facing)
    calibration.jsonl            10 practice records from OUTSIDE the 180 (annotator-facing; never gold)
    combined_annotation.csv     both, one row per record      (owner's master sheet)
    sampling_frame.jsonl        ALL eligible records with stratum, inclusion probability, weight,
                                severity and normalization flags  (HIDDEN; never shown to annotators)
    sampling_manifest.json      seed, config, input checksums, allocations, counts
    assignments/annotator_{A,B}.{jsonl,csv}, adjudication_template.csv

Design (see docs/PILOT_REPORT.md §12 and the manifest):

* Representative sample (API-BALANCED, not self-weighting): a stratified design that gives each API identity an equal share
  (capped at the identity's size, leftovers redistributed). Within an identity, the share is
  split across pairs in proportion to size (minimum one per pair). Within a pair, the explicit
  strata are oasdiff severity (proportional, minimum one per non-empty stratum), and change type
  is an implicit stratum: a fractional-interval systematic sample over records sorted by
  (change type, direction, rule, seeded hash). Every record in stratum h has inclusion
  probability exactly n_h / N_h and design weight N_h / n_h.
* Targeted sample: purposive, from records NOT in the representative sample. Categories are
  taken in priority order with per-category quotas, round-robin across identities and pairs.
  Not for population estimates (no design weight). Unweighted statistics over the representative sample describe an
  API-balanced sample; only design-weighted estimates refer to the 2,318-record pool.
* All randomness comes from SHA-256 of (seed, purpose, id) or random.Random seeded with a string,
  so the result depends only on the dataset files, the config and the seed.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Optional

import yaml

from .store import dumps, read_gz_text, sha256_bytes, sha256_file, write_jsonl, write_text

SAMPLER_VERSION = "pilot-sampler-0.1"

# Fields an annotator must never see (tool verdicts, automated confidence, sampling design).
HIDDEN_FIELDS = frozenset({
    "oasdiff_level", "oasdiff_severity", "severity", "needs_manual_review", "review_reasons", "grouping",
    "grouping_confidence", "change_type_source", "rule_id", "stratum", "inclusion_probability",
    "design_weight", "sample_set", "targeted_category", "double_annotation", "predicted_label",
})

ANNOTATION_BLANKS: dict[str, Any] = {
    "disposition": None,         # labeled | not_a_change | insufficient_evidence  (separate from the label)
    "gold_label": None,          # BREAKING | POTENTIALLY_BREAKING | NON_BREAKING (only when disposition = labeled)
    "rationale": "",
    "evidence_base": "",
    "evidence_revision": "",
    "affected_client_behavior": "",
    "failure_mode": "",
    "confidence": None,          # low | medium | high (the annotator's own confidence)
    "ambiguity_notes": "",
    "minutes_spent": None,
    "annotator": "",
    "annotated_at": "",
    "review_status": "unreviewed",
}

MAX_OPS_SHOWN = 20
MAX_MESSAGES_SHOWN = 3


# =========================================================================== deterministic helpers

def h(*parts: Any) -> str:
    """Seeded, platform-independent sort key."""
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()


def allocate(total: int, caps: dict[str, int], weights: dict[str, float], minimum: int = 0) -> dict[str, int]:
    """Integer allocation of `total` units over keys, proportional to `weights`, capped at `caps`.

    Greedy largest-deficit (Hamilton-like) with deterministic tie-breaking by key; each key first gets
    min(minimum, cap). Capped keys release their excess to the others.
    """
    keys = sorted(caps)
    if total >= sum(caps.values()):
        return {k: caps[k] for k in keys}
    alloc = {k: min(minimum, caps[k]) for k in keys}
    if sum(alloc.values()) > total:
        raise ValueError(f"cannot give minimum {minimum} to {len(keys)} strata with total {total}")
    wsum = sum(weights[k] for k in keys)
    target = {k: total * weights[k] / wsum for k in keys}
    while sum(alloc.values()) < total:
        open_keys = [k for k in keys if alloc[k] < caps[k]]
        k = max(open_keys, key=lambda k: (target[k] - alloc[k], -alloc[k], [-ord(ch) for ch in k]))
        alloc[k] += 1
    return alloc


def systematic(records: list[dict], n: int, rng: random.Random) -> list[dict]:
    """Fractional-interval systematic sample: each record has inclusion probability exactly n/len."""
    N = len(records)
    if n >= N:
        return list(records)
    step = N / n
    start = rng.random() * step
    return [records[int(start + k * step)] for k in range(n)]


def interleave(groups: dict[str, list]) -> list:
    """Round-robin over groups in key order (used to spread targeted picks across APIs/pairs)."""
    out, lists = [], [list(groups[k]) for k in sorted(groups)]
    while any(lists):
        for lst in lists:
            if lst:
                out.append(lst.pop(0))
    return out


# =========================================================================== loading

def load_config(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def load_dataset(root: Path) -> tuple[list[dict], dict[str, dict], dict[str, str]]:
    """All candidate changes, provenance per pair, and uncompressed SHA-256 per candidate file."""
    candidates, checksums = [], {}
    for f in sorted((root / "candidate_changes").glob("*.jsonl.gz")):
        text = read_gz_text(f)
        checksums[f"candidate_changes/{f.name}"] = sha256_bytes(text.encode())
        candidates += [json.loads(line) for line in text.splitlines() if line.strip()]
    prov = {p.stem: json.loads(p.read_text()) for p in sorted((root / "provenance").glob("*.json"))}
    return candidates, prov, checksums


def split_pool(candidates: list[dict]) -> tuple[list[dict], list[dict]]:
    pool = [c for c in candidates if c["candidate_scope"] == "contract"]
    excluded = [c for c in candidates if c["candidate_scope"] != "contract"]
    ids = [c["candidate_id"] for c in candidates]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate candidate IDs in the dataset")
    return pool, excluded


def severity_of(c: dict) -> str:
    return c["oasdiff_severity"]


def change_type_label(c: dict) -> str:
    return c["change_type"] or "unmapped"


# =========================================================================== representative sample

def representative_sample(pool: list[dict], cfg: dict, seed: int) -> tuple[list[dict], dict]:
    """Returns (frame rows for every pool record, allocation report). Frame rows carry selection info."""
    n_total = cfg["n"]
    by_api: dict[str, list[dict]] = defaultdict(list)
    for c in pool:
        by_api[c["api_identity"]].append(c)
    api_caps = {a: len(v) for a, v in by_api.items()}
    api_alloc = allocate(n_total, api_caps, {a: 1.0 for a in api_caps})  # equal shares, capped

    frame, report = {}, {"api": {}, "pair": {}, "stratum": {}}
    for api in sorted(by_api):
        report["api"][api] = {"N": api_caps[api], "n": api_alloc[api]}
        by_pair: dict[str, list[dict]] = defaultdict(list)
        for c in by_api[api]:
            by_pair[c["pair_id"]].append(c)
        pcaps = {p: len(v) for p, v in by_pair.items()}
        palloc = allocate(api_alloc[api], pcaps, {p: float(n) for p, n in pcaps.items()},
                          minimum=1 if api_alloc[api] >= len(pcaps) else 0)
        for pair in sorted(by_pair):
            report["pair"][pair] = {"N": pcaps[pair], "n": palloc[pair]}
            by_sev: dict[str, list[dict]] = defaultdict(list)
            for c in by_pair[pair]:
                by_sev[severity_of(c)].append(c)
            scaps = {s: len(v) for s, v in by_sev.items()}
            salloc = allocate(palloc[pair], scaps, {s: float(n) for s, n in scaps.items()},
                              minimum=1 if palloc[pair] >= len(scaps) else 0)
            for sev in sorted(by_sev):
                stratum = f"{pair}|{sev}"
                members = sorted(by_sev[sev], key=lambda c: (
                    change_type_label(c), c["direction"], c["rule_id"], h(seed, "rep", c["candidate_id"])))
                N, n = len(members), salloc[sev]
                chosen = {c["candidate_id"] for c in systematic(members, n, random.Random(f"{seed}|rep|{stratum}"))} \
                    if n else set()
                prob = n / N
                report["stratum"][stratum] = {"N": N, "n": n, "inclusion_probability": prob}
                for c in members:
                    frame[c["candidate_id"]] = {
                        "stratum": stratum,
                        "stratum_N": N,
                        "stratum_n": n,
                        "inclusion_probability": prob,
                        "design_weight": (N / n) if n else None,
                        "in_representative": c["candidate_id"] in chosen,
                    }
    return frame, report


# =========================================================================== targeted sample

def _category_members(c: dict, cat: dict) -> bool:
    if "review_reason" in cat:
        return cat["review_reason"] in c["review_reasons"]
    if "min_affected_operations" in cat:
        return c["grouping"]["method"] == "shared_component" and \
            len(c["affected_operations"]) >= cat["min_affected_operations"]
    if cat.get("needs_manual_review"):
        return bool(c["needs_manual_review"])
    raise ValueError(f"unknown targeted category definition: {cat}")


def _api_pair_order(records: list[dict], seed: int, purpose: str) -> list[dict]:
    """Seeded order that alternates identities, and pairs within each identity."""
    by_api: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for c in records:
        by_api[c["api_identity"]][c["pair_id"]].append(c)
    per_api = {}
    for api, pairs in by_api.items():
        per_api[api] = interleave({p: sorted(v, key=lambda c: h(seed, purpose, c["candidate_id"]))
                                   for p, v in pairs.items()})
    return interleave(per_api)


def targeted_sample(pool: list[dict], excluded_ids: set[str], cfg: dict, seed: int) -> tuple[list[dict], dict]:
    """Purposive sample. Returns (selected [{candidate, category, cell_N, cell_rank}], report)."""
    chosen: list[dict] = []
    taken = set(excluded_ids)
    report = {}
    cats = cfg["categories"]
    for cat in cats:
        eligible = [c for c in pool if c["candidate_id"] not in taken and _category_members(c, cat)]
        order = _api_pair_order(eligible, seed, f"tgt:{cat['name']}")
        picks = order[:cat["quota"]]
        for c in picks:
            taken.add(c["candidate_id"])
            chosen.append({"candidate": c, "category": cat["name"], "category_eligible": len(eligible)})
        report[cat["name"]] = {"quota": cat["quota"], "eligible": len(eligible), "selected": len(picks)}
    # If some category ran short, fill the remainder from the fallback definition (all flagged records).
    shortfall = cfg["n"] - len(chosen)
    if shortfall > 0:
        fb = cfg["fallback"]
        eligible = [c for c in pool if c["candidate_id"] not in taken and _category_members(c, fb)]
        picks = _api_pair_order(eligible, seed, f"tgt:{fb['name']}")[:shortfall]
        for c in picks:
            taken.add(c["candidate_id"])
            chosen.append({"candidate": c, "category": fb["name"], "category_eligible": len(eligible)})
        report[fb["name"]] = {"quota": shortfall, "eligible": len(eligible), "selected": len(picks)}
    return chosen, report


# =========================================================================== double annotation & assignments

def double_annotation(rep_ids: list[str], tgt: list[dict], by_id: dict[str, dict], cfg: dict, seed: int) -> list[str]:
    per_api = cfg["from_representative_per_api"]
    by_api: dict[str, list[dict]] = defaultdict(list)
    for cid in rep_ids:
        by_api[by_id[cid]["api_identity"]].append(by_id[cid])
    out = []
    for api in sorted(by_api):
        out += [c["candidate_id"] for c in _api_pair_order(by_api[api], seed, "double:rep")[:per_api]]
    by_cat: dict[str, list[str]] = defaultdict(list)
    for t in tgt:
        by_cat[t["category"]].append(t["candidate"]["candidate_id"])
    tgt_order = interleave({k: sorted(v, key=lambda cid: h(seed, "double:tgt", cid)) for k, v in by_cat.items()})
    out += tgt_order[:cfg["from_targeted"]]
    if len(out) != cfg["n"] or len(set(out)) != len(out):
        raise ValueError(f"double-annotation selection produced {len(out)} records ({len(set(out))} unique)")
    return out


def assign(all_ids: list[str], double_ids: list[str], by_id: dict[str, dict], annotators: list[str],
           seed: int) -> dict[str, list[str]]:
    """Each annotator gets every double-annotation record once, plus an API-balanced half of the rest."""
    single = [cid for cid in all_ids if cid not in set(double_ids)]
    single.sort(key=lambda cid: (by_id[cid]["api_identity"], h(seed, "split", cid)))
    out = {a: list(double_ids) for a in annotators}
    for i, cid in enumerate(single):
        out[annotators[i % len(annotators)]].append(cid)
    for a in annotators:
        out[a].sort(key=lambda cid: h(seed, "order", a, cid))  # shuffled: overlap records are not identifiable
    return out


# =========================================================================== annotator-facing records

def side_status(e: dict, side: str) -> str:
    """present | not_found | not_extracted.

    Grouped evidence stores an explicit null when the element is not in that version. Singleton evidence that
    resolved the element (it carries `value_semantics`) looked the element up on both sides and omits the key
    when it was not found. Anything else was never located by the tool.
    """
    key = f"{side}_value"
    if key in e:
        return "not_found" if e[key] is None else "present"
    return "not_found" if "value_semantics" in e else "not_extracted"


def _side(e: dict, side: str) -> dict:
    status = side_status(e, side)
    value = e.get(f"{side}_value") if status == "present" else None
    source = e.get(f"{side}_source") or (e.get("representative_sources") or {}).get(side)
    out = {"status": status, "value": value, "source_location": source}
    op = e.get(f"{side}_operation")
    if op is not None:
        out["operation"] = op
    if f"operation_in_{side}" in e:
        out["operation_present"] = e[f"operation_in_{side}"]
    return out


def annotator_evidence(c: dict) -> dict:
    """Original tool extraction (preserved as-is), nested so it is not confused with the resolved evidence."""
    e = c["evidence"]
    return {
        "shared_declaration": e.get("shared_declaration"),
        "shared_schema_reported_by_oasdiff": e.get("oasdiff_shared_schema"),
        "tool_extraction": {
            "base": _side(e, "base"),
            "revision": _side(e, "revision"),
            "status_meaning": "Original normalization-time extraction (values may be shortened or a bare $ref). "
                              "present = found; not_found = looked up, not found; not_extracted = not located. "
                              "Prefer `resolved`, and always verify in the specs.",
        },
    }


def _spec_ref(v: dict) -> dict:
    return {"ref": v["ref"], "commit_sha": v["commit_sha"], "source_url": v["source_url"],
            "info_version": v.get("info_version")}


RESOLVED_EVIDENCE_FILE = "resolved_evidence.jsonl"
POINTER_NOTE = ("JSON pointers refer to the analyzed spec file: the original file for Stripe, GitHub, Twilio and Xero; "
                "the redocly bundle for DigitalOcean; the swagger2openapi (OAS 3) conversion for Netlify. For the "
                "last two, find the same element in the original repository files at the pinned commit.")


def annotator_resolved(res: Optional[dict]) -> tuple[Optional[dict], bool, list[str]]:
    """Annotator view of resolve_record() output (no raw-finding IDs, no tool verdicts)."""
    if res is None:
        return None, True, ["resolved_evidence_unavailable"]
    view = {side: res[side] for side in ("base", "revision")}
    view["difference"] = res["difference"]
    view["change_visible_at_location"] = res["change_visible_at_location"]
    view["pointer_note"] = POINTER_NOTE
    return view, res["manual_spec_lookup_required"], list(res["manual_lookup_reasons"])


def load_resolved(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    return {r["candidate_id"]: r for r in (json.loads(x) for x in path.read_text().splitlines() if x.strip())}


def annotator_record(c: dict, prov: dict, resolved: Optional[dict] = None) -> dict:
    ops = [f"{o['method']} {o['path']}" for o in c["affected_operations"]]
    p = prov[c["pair_id"]]
    view, manual, reasons = annotator_resolved(resolved)
    evidence = annotator_evidence(c)
    evidence["resolved"] = view
    rec = {
        "candidate_id": c["candidate_id"],
        "pair_id": c["pair_id"],
        "api_identity": c["api_identity"],
        "vendor": c["vendor"],
        "change_type": c["change_type"],
        "direction": c["direction"] if c["direction"] in ("request", "response") else None,
        "change_description": c["messages"][:MAX_MESSAGES_SHOWN],
        "n_distinct_descriptions": len(c["messages"]),
        "affected_operations": ops[:MAX_OPS_SHOWN],
        "n_affected_operations": len(ops),
        "evidence": evidence,
        "manual_spec_lookup_required": manual,
        "manual_lookup_reasons": reasons,
        "base_spec": _spec_ref(p["base"]),
        "revision_spec": _spec_ref(p["revision"]),
        **ANNOTATION_BLANKS,
    }
    leaked = HIDDEN_FIELDS & set(rec)
    assert not leaked, leaked
    return rec


def csv_text(rows: list[dict], cols: list[str]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: (" || ".join(map(str, v)) if isinstance(v, list)
                        else json.dumps(v, sort_keys=True) if isinstance(v, dict)
                        else "" if v is None else v) for k, v in r.items()})
    return buf.getvalue()


# =========================================================================== orchestration

def run(root: Path, config_path: Path, out: Path, *, force: bool = False, log=print) -> dict:
    cfg = load_config(config_path)
    seed = int(cfg["seed"])
    candidates, prov, checksums = load_dataset(root)
    pool, excluded = split_pool(candidates)
    by_id = {c["candidate_id"]: c for c in pool}

    frame_info, rep_report = representative_sample(pool, cfg["representative"], seed)
    rep_ids = sorted((cid for cid, f in frame_info.items() if f["in_representative"]),
                     key=lambda cid: (by_id[cid]["api_identity"], by_id[cid]["pair_id"], cid))
    tgt, tgt_report = targeted_sample(pool, set(rep_ids), cfg["targeted"], seed)
    tgt_ids = [t["candidate"]["candidate_id"] for t in tgt]
    if set(rep_ids) & set(tgt_ids):
        raise AssertionError("representative and targeted samples overlap")
    cal_pool = [c for c in pool if c["candidate_id"] not in set(rep_ids) | set(tgt_ids)]
    cal_ids = [c["candidate_id"] for c in _api_pair_order(cal_pool, seed, "calibration")[:cfg["calibration"]["n"]]]
    double_ids = double_annotation(rep_ids, tgt, by_id, cfg["double_annotation"], seed)
    annotators = cfg["double_annotation"]["annotators"]
    assignments = assign(rep_ids + tgt_ids, double_ids, by_id, annotators, seed)
    assigned_to = defaultdict(list)
    for a, ids in assignments.items():
        for cid in ids:
            assigned_to[cid].append(a)

    tgt_by_id = {t["candidate"]["candidate_id"]: t for t in tgt}
    frame = []
    for c in sorted(pool, key=lambda c: c["candidate_id"]):
        cid, f = c["candidate_id"], frame_info[c["candidate_id"]]
        sample_set = ("representative" if f["in_representative"] else "targeted" if cid in tgt_by_id
                      else "calibration" if cid in set(cal_ids) else None)
        t = tgt_by_id.get(cid)
        frame.append({
            "candidate_id": cid, "pair_id": c["pair_id"], "api_identity": c["api_identity"],
            "rule_id": c["rule_id"], "change_type": c["change_type"], "direction": c["direction"],
            "oasdiff_severity": c["oasdiff_severity"], "oasdiff_level": c["oasdiff_level"],
            "grouping_method": c["grouping"]["method"], "grouping_confidence": c["grouping"]["confidence"],
            "n_raw_findings": len(c["raw_finding_ids"]), "n_affected_operations": len(c["affected_operations"]),
            "needs_manual_review": c["needs_manual_review"], "review_reasons": c["review_reasons"],
            "stratum": f["stratum"], "stratum_N": f["stratum_N"], "stratum_n": f["stratum_n"],
            "inclusion_probability": f["inclusion_probability"],
            "design_weight": f["design_weight"] if f["in_representative"] else None,
            "sample_set": sample_set,
            "targeted_category": t["category"] if t else None,
            "targeted_category_eligible": t["category_eligible"] if t else None,
            "double_annotation": cid in set(double_ids),
            "assigned_to": sorted(assigned_to.get(cid, [])),
        })

    resolved_path = config_path.parent / RESOLVED_EVIDENCE_FILE
    resolved = load_resolved(resolved_path)
    rep_rows = [annotator_record(by_id[cid], prov, resolved.get(cid)) for cid in rep_ids]
    tgt_rows = [annotator_record(by_id[cid], prov, resolved.get(cid)) for cid in tgt_ids]
    cal_rows = [annotator_record(by_id[cid], prov, resolved.get(cid)) for cid in cal_ids]
    cols = list(rep_rows[0])
    combined_cols = ["sample_set"] + cols
    combined = [{"sample_set": "representative", **r} for r in rep_rows] + \
               [{"sample_set": "targeted", **r} for r in tgt_rows]

    rec_by_id = {r["candidate_id"]: r for r in rep_rows + tgt_rows}
    sel = [r for r in frame if r["sample_set"] in ("representative", "targeted")]
    manifest = {
        "sampler_version": SAMPLER_VERSION,
        "sampler_code_sha256": sha256_file(Path(__file__)),
        "seed": seed,
        "config_file": config_path.name,
        "config_sha256": sha256_file(config_path),
        "config": cfg,
        "dataset": {"name": next(iter(prov.values()))["dataset"],
                    "version": next(iter(prov.values()))["dataset_version"],
                    "candidate_files_uncompressed_sha256": checksums,
                    "n_candidates_total": len(candidates)},
        "resolved_evidence": {"file": RESOLVED_EVIDENCE_FILE,
                              "sha256": sha256_file(resolved_path) if resolved_path.exists() else None,
                              "n_records": len(resolved),
                              "note": "built by `python -m api_sentinel.dataset evidence` from the checksum-verified "
                                      "spec cache; never affects which records are selected"},
        "pool": {
            "n_eligible_contract_scope": len(pool),
            "eligible_ids_sha256": sha256_bytes("\n".join(sorted(by_id)).encode()),
            "n_excluded_metadata_scope": len(excluded),
            "excluded_ids_sha256": sha256_bytes("\n".join(sorted(c["candidate_id"] for c in excluded)).encode()),
            "excluded_note": "metadata-scope records stay in candidate_changes/ (dataset archive); not annotated",
        },
        "representative": {"n": len(rep_ids), "design": cfg["representative"]["design_note"],
                           "allocation": rep_report},
        "targeted": {"n": len(tgt_ids), "categories": tgt_report,
                     "note": "purposive; no design weight; exclude from population estimates"},
        "calibration": {"n": len(cal_ids), "candidate_ids": cal_ids,
                        "note": "practice rows for both annotators, drawn outside the 180; never gold, never in kappa"},
        "double_annotation": {"n": len(double_ids), "candidate_ids": double_ids,
                              "from_representative": sum(cid in set(rep_ids) for cid in double_ids),
                              "from_targeted": sum(cid in set(tgt_ids) for cid in double_ids)},
        "assignments": {a: {"n": len(ids), "n_double": sum(cid in set(double_ids) for cid in ids)}
                        for a, ids in assignments.items()},
        "counts": {
            "by_sample_set": dict(Counter(r["sample_set"] for r in sel)),
            "by_api": {s: dict(Counter(r["api_identity"] for r in sel if r["sample_set"] == s))
                       for s in ("representative", "targeted")},
            "by_pair": {s: dict(Counter(r["pair_id"] for r in sel if r["sample_set"] == s))
                        for s in ("representative", "targeted")},
            "by_change_type": {s: dict(Counter(r["change_type"] or "unmapped" for r in sel if r["sample_set"] == s))
                               for s in ("representative", "targeted")},
            "by_severity_hidden": {s: dict(Counter(r["oasdiff_severity"] for r in sel if r["sample_set"] == s))
                                   for s in ("representative", "targeted")},
            "needs_manual_review": {s: sum(r["needs_manual_review"] for r in sel if r["sample_set"] == s)
                                    for s in ("representative", "targeted")},
        },
        "files": {
            "annotator_facing": ["representative.jsonl", "targeted_review.jsonl", "calibration.jsonl",
                                 *[f"assignments/{a}.jsonl" for a in annotators],
                                 *[f"assignments/{a}.csv" for a in annotators]],
            "owner_only": ["combined_annotation.csv", "adjudication_template.csv"],
            "hidden_metadata": ["sampling_frame.jsonl", "sampling_manifest.json"],
        },
        "hidden_fields": sorted(HIDDEN_FIELDS),
    }

    adjudication = [{
        "candidate_id": cid, "pair_id": rec_by_id[cid]["pair_id"], "api_identity": rec_by_id[cid]["api_identity"],
        "change_type": rec_by_id[cid]["change_type"],
        **{f"{a}_{k}": "" for a in annotators for k in ("disposition", "gold_label", "confidence", "rationale")},
        "disposition_agreement": "", "label_agreement": "", "adjudicated_disposition": "", "adjudicated_label": "",
        "adjudication_rationale": "",
        "guideline_change_needed": "", "adjudicator": "", "adjudicated_at": "",
    } for cid in sorted(double_ids)]

    out.mkdir(parents=True, exist_ok=True)
    results = {
        "representative.jsonl": write_jsonl(out / "representative.jsonl", rep_rows, force=force),
        "targeted_review.jsonl": write_jsonl(out / "targeted_review.jsonl", tgt_rows, force=force),
        "calibration.jsonl": write_jsonl(out / "calibration.jsonl", cal_rows, force=force),
        "combined_annotation.csv": write_text(out / "combined_annotation.csv", csv_text(combined, combined_cols),
                                              force=force),
        "sampling_frame.jsonl": write_jsonl(out / "sampling_frame.jsonl", frame, force=force),
        "sampling_manifest.json": write_text(out / "sampling_manifest.json", dumps(manifest), force=force),
        "adjudication_template.csv": write_text(out / "adjudication_template.csv",
                                                csv_text(adjudication, list(adjudication[0])), force=force),
    }
    for a, ids in assignments.items():
        rows = [rec_by_id[cid] for cid in ids]
        results[f"assignments/{a}.jsonl"] = write_jsonl(out / "assignments" / f"{a}.jsonl", rows, force=force)
        results[f"assignments/{a}.csv"] = write_text(out / "assignments" / f"{a}.csv", csv_text(rows, cols),
                                                     force=force)
    for name, outcome in results.items():
        log(f"{outcome:9s} {out / name}")
    return manifest


# =========================================================================== design self-check (read-only)

def verify_design(ann: Path) -> dict:
    """Recompute the sampling-design invariants from the written files. Returns {check: (ok, detail)}."""
    def jl(name: str) -> list[dict]:
        return [json.loads(x) for x in (ann / name).read_text().splitlines() if x.strip()]
    frame = jl("sampling_frame.jsonl")
    man = json.loads((ann / "sampling_manifest.json").read_text())
    rep = [r["candidate_id"] for r in jl("representative.jsonl")]
    tgt = [r["candidate_id"] for r in jl("targeted_review.jsonl")]
    cal = [r["candidate_id"] for r in jl("calibration.jsonl")]
    a = [r["candidate_id"] for r in jl("assignments/annotator_A.jsonl")]
    b = [r["candidate_id"] for r in jl("assignments/annotator_B.jsonl")]
    double = man["double_annotation"]["candidate_ids"]
    with open(ann / "combined_annotation.csv") as fh:
        combined = [r["candidate_id"] for r in csv.DictReader(fh)]
    strata: dict[str, list[dict]] = defaultdict(list)
    for r in frame:
        strata[r["stratum"]].append(r)
    prob_ok = weight_ok = True
    for rows in strata.values():
        N, n = len(rows), sum(r["sample_set"] == "representative" for r in rows)
        prob_ok &= all(abs(r["inclusion_probability"] - n / N) < 1e-12 for r in rows)
        sel = [r for r in rows if r["sample_set"] == "representative"]
        weight_ok &= abs(sum(r["design_weight"] for r in sel) - N) < 1e-9 if n else True
    fr = {r["candidate_id"]: r for r in frame}
    return {
        "representative_size_150_unique": (len(rep) == 150 == len(set(rep)), len(rep)),
        "targeted_size_30_unique": (len(tgt) == 30 == len(set(tgt)), len(tgt)),
        "representative_targeted_disjoint": (not set(rep) & set(tgt), len(set(rep) & set(tgt))),
        "inclusion_probability_equals_n_h_over_N_h": (prob_ok, f"{len(strata)} strata"),
        "weights_sum_to_stratum_sizes": (weight_ok, f"{len(strata)} strata"),
        "weights_sum_to_pool": (abs(sum(fr[c]["design_weight"] for c in rep) - len(frame)) < 1e-6,
                                round(sum(fr[c]["design_weight"] for c in rep), 6)),
        "targeted_have_no_design_weight": (all(fr[c]["design_weight"] is None for c in tgt), len(tgt)),
        "calibration_disjoint_from_180": (not set(cal) & (set(rep) | set(tgt)), len(cal)),
        "calibration_not_in_assignments_or_combined": (not set(cal) & (set(a) | set(b) | set(combined)), 0),
        "double_annotation_in_both_assignments": (set(double) <= set(a) and set(double) <= set(b)
                                                  and set(a) & set(b) == set(double), len(double)),
        "no_duplicates_within_an_assignment": (len(a) == len(set(a)) and len(b) == len(set(b)), (len(a), len(b))),
        "assignments_cover_180_exactly": (set(a) | set(b) == set(rep) | set(tgt), len(set(a) | set(b))),
    }
