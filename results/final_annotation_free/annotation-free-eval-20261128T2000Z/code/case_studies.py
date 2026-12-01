"""Deterministic pilot case studies: the first record (by change_id) of each agreement/disagreement category in
../records/pilot_disagreements.jsonl (written by evaluate.py). Writes ../records/pilot_case_studies.jsonl.
Categories are agreement patterns, not errors: the pilot has no gold labels."""
import json
from collections import defaultdict
from pathlib import Path

E = Path(__file__).resolve().parents[1]
by = defaultdict(list)
for line in open(E / "records/pilot_disagreements.jsonl"):
    r = json.loads(line)
    by[r["category"]].append(r)
keys = ("category", "change_id", "sample_set", "rule_id", "change_type", "rules", "rules_rule", "severity", "llm",
        "llm_confidence", "llm_status", "llm_error", "llm_what_changed", "llm_missing_context",
        "fb_direct_affects_all", "fb_inferred_depends")
cases = [{k: sorted(v, key=lambda x: x["change_id"])[0].get(k) for k in keys} for _, v in sorted(by.items())]
(E / "records/pilot_case_studies.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases))
print(len(cases), "case studies:", [c["category"] for c in cases])
