"""Build the change-analysis input splits (read-only on the pilot data and the annotation sample).

    data/analysis/pilot_v0.1/dev.jsonl             DEVELOPMENT subset (30): the 10 calibration records + 20 more
                                                   from the pool OUTSIDE the 180-record annotation sample. Use it to
                                                   debug rules/prompts. Never evaluation data.
    data/analysis/pilot_v0.1/eval_unlabeled.jsonl  the 180 annotation-sample records, WITHOUT labels, with hidden
                                                   sampling metadata (sample_set, design_weight). HELD OUT: do not
                                                   run, inspect or tune on it before human gold labels exist.
    data/analysis/pilot_v0.1/manifest.json         seed, source checksums, IDs, counts

The dev extras need resolved evidence: they are resolved with the evidence resolver (dataset/evidence.py) against the
checksum-verified spec cache. Without the cache the build stops rather than producing evidence-less records.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from ..dataset.evidence import SpecCacheError, load_pair_specs, load_raw, resolve_record
from ..dataset.sampling import _api_pair_order, h, interleave, load_dataset, split_pool
from ..dataset.store import dumps, sha256_file, write_jsonl, write_text
from .records import RECORD_VERSION, build_record, read_jsonl

INPUTS_VERSION = "analysis-inputs-0.1"
N_DEV_EXTRA = 20


def build_inputs(root: Path, ann_dir: Path, out_dir: Path, *, seed: int = 20261121, force: bool = False,
                 log=print) -> dict:
    candidates, prov, checksums = load_dataset(root)
    pool, excluded = split_pool(candidates)
    by_id = {c["candidate_id"]: c for c in pool}
    frame = {r["candidate_id"]: r for r in read_jsonl(ann_dir / "sampling_frame.jsonl")}
    manifest = json.loads((ann_dir / "sampling_manifest.json").read_text())
    resolved = {r["candidate_id"]: r for r in read_jsonl(ann_dir / "resolved_evidence.jsonl")}

    eval_ids = sorted(cid for cid, f in frame.items() if f["sample_set"] in ("representative", "targeted"))
    cal_ids = list(manifest["calibration"]["candidate_ids"])

    # Dev extras: outside the 180 and the calibration set; spread over change types, then identities and pairs.
    rest = [c for c in pool if c["candidate_id"] not in set(eval_ids) | set(cal_ids)]
    by_type: dict[str, list[dict]] = defaultdict(list)
    for c in rest:
        by_type[c["change_type"] or "unmapped"].append(c)
    ordered = interleave({t: _api_pair_order(v, seed, f"dev:{t}") for t, v in by_type.items()})
    extra_ids = [c["candidate_id"] for c in ordered[:N_DEV_EXTRA]]
    dev_ids = cal_ids + extra_ids

    # Resolve evidence for dev records that do not have it yet (spec cache required).
    need = [cid for cid in dev_ids if cid not in resolved]
    by_pair: dict[str, list[str]] = defaultdict(list)
    for cid in need:
        by_pair[by_id[cid]["pair_id"]].append(cid)
    for pair in sorted(by_pair):
        try:
            base, rev = load_pair_specs(root, prov[pair])
        except SpecCacheError as exc:
            raise SpecCacheError(f"{exc}. Dev records need resolved evidence; restore the spec cache.") from None
        raw = load_raw(root, prov[pair])
        for cid in sorted(by_pair[pair]):
            resolved[cid] = resolve_record(by_id[cid], raw, base, rev)
        del base, rev, raw

    dev = [build_record(by_id[cid], prov[by_id[cid]["pair_id"]], resolved.get(cid),
                        {"split_role": "dev", "dev_source": "calibration" if cid in cal_ids else "pool_outside_sample"})
           for cid in dev_ids]
    ev = [build_record(by_id[cid], prov[by_id[cid]["pair_id"]], resolved.get(cid), {
        "split_role": "eval_heldout",
        "sample_set": frame[cid]["sample_set"],
        "design_weight": frame[cid]["design_weight"],
        "double_annotation": frame[cid]["double_annotation"],
    }) for cid in eval_ids]
    if set(dev_ids) & set(eval_ids):
        raise AssertionError("dev and held-out evaluation records overlap")

    out = {
        "inputs_version": INPUTS_VERSION, "record_version": RECORD_VERSION, "seed": seed,
        "sources": {"candidate_files_uncompressed_sha256": checksums,
                    "resolved_evidence_sha256": sha256_file(ann_dir / "resolved_evidence.jsonl"),
                    "sampling_manifest_sha256": sha256_file(ann_dir / "sampling_manifest.json")},
        "pool": {"n_contract_scope": len(pool), "n_metadata_scope_excluded": len(excluded)},
        "dev": {"n": len(dev), "from_calibration": len(cal_ids), "from_pool_outside_sample": len(extra_ids),
                "candidate_ids": dev_ids,
                "evidence_resolved_at_build": sorted(need),
                "note": "development only: never evaluation data"},
        "eval_heldout": {"n": len(ev), "candidate_ids": eval_ids,
                         "note": "HELD OUT until human gold labels exist; do not tune rules or prompts on it"},
    }
    res = {
        "dev.jsonl": write_jsonl(out_dir / "dev.jsonl", dev, force=force),
        "eval_unlabeled.jsonl": write_jsonl(out_dir / "eval_unlabeled.jsonl", ev, force=force),
        "manifest.json": write_text(out_dir / "manifest.json", dumps(out), force=force),
    }
    for name, outcome in res.items():
        log(f"{outcome:9s} {out_dir / name}")
    return out
