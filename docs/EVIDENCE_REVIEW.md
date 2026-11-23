# Evidence-quality review: pilot v0.1

> **Date:** 2026-11-21. **Scope:** the 108 `identical_before_after` records from `docs/SEMANTIC_CHANGE_AUDIT.md`, and the
> evidence shown to annotators for all 190 annotator-facing records (150 representative, 30 targeted, 10 calibration).
> **Every number is MEASURED by `python -m api_sentinel.dataset evidence`.** These are automated resolutions; **no manual
> verification has been done**. No record was excluded, no label was assigned, and the dataset and the 180-record sample were
> not changed. The selection is guarded by a test that freezes the ID lists and their order.

## Method

`src/api_sentinel/dataset/evidence.py` reads the git-ignored spec cache. Each base and revision file is checked against
`analyzed_sha256` in the provenance manifest first, and the run aborts on a mismatch. For each record it:

1. **Takes the original raw finding.** This is the representative member for grouped records, read from `raw_findings/<pair>.oasdiff.json.gz`.
2. **Re-locates the changed element in both specs and builds a JSON pointer.** The pointer is checked by object identity
   against the located node, so it is never guessed. The locator handles:
   - operations, responses, media types, parameters, security, body roots and `components/schemas`;
   - schema-property paths via the pilot's own `locate_property`;
   - oasdiff's `allOf[#/components/schemas/X]` notation, which normalization did not handle (§3).
3. **Resolves local `$ref`s on both sides and compares the definitions** with a structural, cycle-safe diff. A swapped
   reference (`pagination` → `pages_pagination`) is reported as a change even when both targets are structurally identical.
4. **Checks that the reported change is visible at that element**, which depends on the rule:
   - enum and scope rules: the reported value is among the added or removed values;
   - optionality rules: the parent's `required` list changed;
   - additions and removals: the element exists on one side only;
   - other rules: at least one structural difference.

The original evidence in `candidate_changes/` is **unchanged** (tested). Resolved evidence is written separately:

| File | Contents |
|---|---|
| `data/real/pilot/v0.1/audit/identical_evidence_investigation.{jsonl,csv}` | 108 rows: raw finding, original values, resolution, differences, outcome |
| `data/real/pilot/v0.1/audit/evidence_resolution_summary.json` | All counts below |
| `annotations/pilot_v0.1/resolved_evidence.jsonl` | Resolved evidence for the 190 annotator-facing records |

## 1. The 108 identical before/after records

| | Records |
|---|---|
| **Bare `$ref` (both values the same `{"$ref": …}`)** | **19** |
| — references successfully resolved on both sides | **19** |
| — referenced definitions **differ** | **19** |
| — referenced definitions unchanged | 0 |
| — unresolved or ambiguous references | 0 |
| **Other identical extracted values** | **89** |
| — the stored value had been **truncated** (the `…(truncated)` marker; same 600-char prefix on both sides) | **81**. All differ in full (the change lies past the cut-off). |
| — full, untruncated values that are identical | **8** |

**Outcome per record** (no record was excluded):

| Outcome | n | Meaning |
|---|---|---|
| `extraction_incomplete` | **100** | The stored evidence hid the change (19 bare `$ref` + 81 truncated). Resolved or full values show it, and in all 100 the reported value is visible. Example: Stripe `api_version` enum, `added_values: ["2026-08-26.dahlia", "2026-09-30.endive"]`. |
| `values_genuinely_unchanged` | **6** | `became-optional`/`became-required` rules: the property definition really is identical, and the change is the parent schema's `required` list, which the resolver confirms. |
| `needs_manual_investigation` | **2** | `digitalocean-api-v2--2026-09--2026-10#c-c6bb4a29bc4f` and `#c-f15b04669cfa`: "removed the request property `droplet_ids`", but the property is present, unchanged, in both specs at the relocated pointer. Neither record is in the annotation sample. |

**Cause of the identical values (measured from code and data):** the normalization stored values with `_short()`, which truncates
JSON beyond 600 characters. It also records the property node where it is *declared*, without following its own `$ref`. Both are
evidence-display limitations; grouping keys do not use stored values. Only 5 of the 108 are in the annotation sample (2
representative, 3 targeted).

## 2. Annotator-facing evidence (190 records)

Each annotator record now carries `evidence.resolved`, with no oasdiff severity, rule ID, prediction or normalization confidence (tested):
- per side: `status`, a verified JSON `pointer` (or `expected_pointer` where the element is absent), a size-bounded
  `value` with `$ref`s resolved two levels deep, the `parent` schema (title, pointer, whether the property is required in it),
  the declaring component, and the operation context (`operationId`, summary, deprecated);
- `difference`: the structural diff (enum values added or removed, `ref_changed`, changed constraints), or `element: added/removed`;
- `change_visible_at_location`;
- a note that DigitalOcean and Netlify pointers refer to the bundled or converted file.

The original tool extraction is kept under `evidence.tool_extraction`.

| Measured | Count |
|---|---|
| Records with resolved evidence | **190 / 190** |
| Side status: added (`not_found` / `present`) | 98 |
| Side status: removed (`present` / `not_found`) | 18 |
| Side status: modified (`present` / `present`) | 74 |
| Reported change visible at the located element | **190 / 190** |
| `manual_spec_lookup_required = true` | **0** |

**Before the fixes, the first resolver pass flagged 31 records** (13 representative, 16 targeted, 2 calibration). They fell into three groups:

| Group | Records | Cause | Fix |
|---|---|---|---|
| DigitalOcean `allOf[#/components/schemas/X]` paths | 7 | This notation was not handled | Added support for it |
| Stripe enum rules | 14 | The enum value (e.g. `blik`) also matched a property name | Enum rules now skip the value argument |
| DigitalOcean `allOf` member swaps | 10 | Targets are structurally identical, so no diff appeared | The resolver now reports `ref_changed` |

All three were limitations of the resolver itself, and after the fixes every record resolves. The **flag remains in the files**
(`manual_spec_lookup_required`, `manual_lookup_reasons`). It is set automatically whenever:
- the element cannot be located on either side;
- several locations match;
- the pointer cannot be verified;
- no difference is found;
- the reported value is not in the difference;
- or resolved evidence is missing.

Several of these records carry `location_not_resolved_in_specs` or `ambiguous_resolution` in `candidate_changes/`. The resolver
located them for *evidence*, but the v0.1 normalization, grouping and flags are **unchanged**. Feeding the resolver's locator back into
normalization is a candidate for the next dataset version.

## 3. Remaining annotation risks

1. **Automated resolution is not ground truth.** `change_visible_at_location = true` for "other" rules means only that *some*
   difference exists. For example, a Xero `became-not-read-only` record also shows description edits. Annotators must still read
   the diff and the specs.
2. **Grouped records are resolved from one representative finding.** The other operations in the group were grouped by
   normalization and not re-verified individually. The audit (`docs/SEMANTIC_CHANGE_AUDIT.md`) covers grouping correctness.
3. **DigitalOcean and Netlify pointers refer to processed files.** Annotators citing the original repo must map them.
4. **Large definitions are summarized.** Long descriptions, enums over 100 values and deep nesting are cut in `value`.
   `difference` lists at most 25 entries. For enum changes the added and removed values are always listed in full, up to 50.
5. **Only 108 of the 2,318 pool records were investigated.** Identical-value errors elsewhere in the pool are not quantified.
   The same truncation affects any long value, but the resolved evidence covers all 190 records annotators will see.
6. **The 2 `droplet_ids` records** remain unexplained (outside the sample). Inspect them manually before relying on
   DigitalOcean `request-property-removed` findings.

## Reproduce

```bash
PYTHONPATH=src .venv/bin/python -m api_sentinel.dataset evidence --root data/real/pilot/v0.1   # needs the spec cache
PYTHONPATH=src .venv/bin/python -m api_sentinel.dataset sample   --root data/real/pilot/v0.1   # merges resolved evidence
```
