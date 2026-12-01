# Synthetic benchmark records v0.1

The 23 controlled benchmark changes (`benchmark/v0.1/`) as **Workstream 1 analysis records**, in the same format as
`data/analysis/pilot_v0.1/*.jsonl`. They can be run through the rule classifier, the LLM classifier and the impact
reasoner without any case-specific handling.

| File | Contents |
|---|---|
| `records.jsonl` | 23 analysis records. **Unlabeled.** `split_role: synthetic`, `provenance: synthetic`, `vendor: synthetic` |
| `labels_provisional.jsonl` | Author-proposed `provisional_label` (pending Workstream 1 review; **not gold**) and `seeded_regression` (observed V2 behavior, verified by the reference tests) |
| `manifest.json` | Provenance, benchmark hash, counts |

**Keep separate.** Never mix these records into `data/analysis/pilot_v0.1/` or `annotations/pilot_v0.1/`, and always
report synthetic results separately from real-API results (see `docs/DATASET_RESEARCH.md`, "Synthetic suite").

## How the records are built

`python -m api_sentinel.test_generation export-records` uses Workstream 1's own code: each benchmark change becomes a
candidate plus one raw finding in oasdiff 1.39.0's exact message format, `dataset.evidence.resolve_record` resolves
the evidence against `benchmark/v0.1/cases/<case>/v1.json` / `v2.json`, and `analysis.records.build_record` builds the
record. A test fails if this export is stale.

- **Direction:** `parameter` → `request`, `request` → `request`, `response` → `response`, `security` / `global` → `null`
  (the same as oasdiff's checks catalog).
- **Change type:** `other` → `null`, matching the taxonomy's behavior for unmapped rules.
- **Evidence:** the resolver locates the element and confirms the change for 21 of 23 records. Two records have
  `element_not_located_in_either_spec`: `inventory-description-changed` (custom rule id) and
  `reports-api-key-required` (`api-security-anonymous-access-removed` has no locator in `dataset/evidence.py`, for real data too).

The records were aligned with a real oasdiff 1.39.0 run by Workstream 1: all 22 oasdiff-backed records match a real
finding exactly. See `benchmark/v0.1/README.md`, "Cross-check against a real oasdiff run", for details and the
incidental findings oasdiff also reports. Workstream 1's rules-v1 abstains on two records: the documentation-only
change and `api-security-anonymous-access-removed` (no rule for it yet).
