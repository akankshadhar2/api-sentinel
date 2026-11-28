"""Rules-v1 and oasdiff severity on EVERY contract change of the real API pilot (15 pairs), descriptive only.

Builds analysis records exactly like analysis/inputs.py (build_record + resolve_record, evidence from the local
git-ignored spec cache, checksum-verified), then applies the frozen rule classifier and severity mapping.
Writes runs/pilot-population-rules-severity-<UTC>/{predictions.jsonl.gz, metadata.json}. No gold labels exist.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "src"))

from api_sentinel.analysis.baselines import MAPPING  # noqa: E402
from api_sentinel.analysis.records import build_record  # noqa: E402
from api_sentinel.analysis.rules import RULESET_VERSION, classify, ruleset_fingerprint  # noqa: E402
from api_sentinel.dataset.evidence import load_pair_specs, load_raw, resolve_record  # noqa: E402
from api_sentinel.dataset.store import read_jsonl_gz  # noqa: E402
from api_sentinel.experiments.provenance import git_info, iso, utc_now  # noqa: E402

PILOT = ROOT / "data/real/pilot/v0.1"


def main() -> int:
    started = utc_now()
    out = Path(__file__).resolve().parents[1] / "runs" / f"pilot-population-rules-severity-{started.strftime('%Y%m%dT%H%M%SZ')}"
    out.mkdir(parents=True, exist_ok=False)
    rows, inputs = [], {}
    for prov_path in sorted((PILOT / "provenance").glob("*.json")):
        prov = json.loads(prov_path.read_text())
        pair = prov["pair_id"]
        cand_file = PILOT / prov["normalization"]["candidate_file"]
        inputs[pair] = hashlib.sha256(cand_file.read_bytes()).hexdigest()
        cands = [c for c in read_jsonl_gz(cand_file) if c["candidate_scope"] == "contract"]
        base, rev = load_pair_specs(PILOT, prov)
        raw = load_raw(PILOT, prov)
        levels = [f.get("level") for f in raw]
        for c in cands:
            try:
                resolved = resolve_record(c, raw, base, rev)
                ev_error = None
            except Exception as exc:  # evidence is best effort, as in the dataset pipeline
                resolved, ev_error = None, exc.__class__.__name__
            rec = build_record(c, prov, resolved)
            r = classify(rec)
            lv = max(levels[int(rid.rsplit("#r", 1)[1])] for rid in c["raw_finding_ids"])
            sev = {1: "INFO", 2: "WARN", 3: "ERR"}[lv]
            rows.append({
                "change_id": c["candidate_id"], "pair_id": pair, "api_identity": c["api_identity"],
                "rule_id": c["rule_id"], "change_type": c["change_type"], "direction": rec["direction"],
                "n_affected_operations": rec["n_affected_operations"],
                "needs_manual_review": c["needs_manual_review"], "evidence_error": ev_error,
                "evidence_missing": rec["missing"],
                "rules": {"label": r["prediction"], "rule": r.get("rule"), "confidence": r.get("confidence"),
                          "abstain_reason": r.get("abstain_reason")},
                "severity": {"oasdiff_level": sev, "label": MAPPING[sev]},
            })
        print(f"  {pair}: {len(cands)} contract changes", flush=True)
    with gzip.open(out / "predictions.jsonl.gz", "wt") as fh:
        for r in rows:
            fh.write(json.dumps(r, sort_keys=True) + "\n")
    meta = {"run_id": out.name, "started_at": iso(started), "finished_at": iso(utc_now()),
            "n_pairs": len(inputs), "n_contract_changes": len(rows), "candidate_files_sha256": inputs,
            "rules": {"version": RULESET_VERSION, "sha256": ruleset_fingerprint()},
            "severity": {"mapping": MAPPING, "aggregation": "max_level over the change's raw findings"},
            "rules_labels": dict(Counter(r["rules"]["label"] for r in rows)),
            "severity_labels": dict(Counter(r["severity"]["label"] for r in rows)),
            "evidence_errors": sum(1 for r in rows if r["evidence_error"]),
            "git": git_info(ROOT), "note": "Descriptive only; no gold labels exist for the pilot."}
    (out / "metadata.json").write_text(json.dumps(meta, indent=2, default=str) + "\n")
    print(json.dumps({k: meta[k] for k in ("run_id", "n_pairs", "n_contract_changes", "rules_labels",
                                           "severity_labels", "evidence_errors")}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
