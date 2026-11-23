# Semantic-change quality audit: pilot v0.1

> **Status: selection done; manual inspection NOT done.** This document describes which records were selected for
> manual inspection and why. **No record has been manually verified yet.** Every `audit_*` column in the audit
> files is empty, and `audit_summary.json` records `"manual_verification_done": false`. The counts below are
> **measured** from the committed candidate files. Statements under "What to check" are hypotheses for the auditor, not findings.

## Files

| File | Contents |
|---|---|
| `data/real/pilot/v0.1/audit/semantic_change_audit.csv` | **57 rows**, one per selected record. Includes the record's automated fields (rule, change type, direction, severity, grouping, review reasons, before/after status, first 3 messages and 10 operations, full evidence) and empty audit columns. |
| `data/real/pilot/v0.1/audit/semantic_change_audit.jsonl` | The same rows as JSON. Nested evidence is easier to read here. |
| `data/real/pilot/v0.1/audit/audit_summary.json` | Population counts per category, selection counts, seed, input checksums |
| `src/api_sentinel/dataset/audit.py` | The selection code. Configuration is the `audit:` block of `annotations/pilot_v0.1/sampling_config.yaml`. |

The audit file is **for the dataset owner** and shows the oasdiff severity. It must not be given to annotators.

Reproduce (offline, read-only on the pilot data):

```bash
PYTHONPATH=src .venv/bin/python -m api_sentinel.dataset audit --root data/real/pilot/v0.1
```

## Audit columns to fill in

| Column | Values | Question |
|---|---|---|
| `audit_grouping_correct` | yes / no / unclear / n/a | Do all member findings come from one declaration, and are no same-declaration findings left outside the group? |
| `audit_before_after_correct` | yes / no / unclear / n/a | Do `base_status`/`revision_status` and the values match the two specs? |
| `audit_change_type_correct` | yes / no / unclear | Is the taxonomy value right (or right to be `null`)? |
| `audit_direction_correct` | yes / no / unclear | Request, response or other? |
| `audit_affected_operations_complete` | yes / no / unclear | Are the listed operations the ones that reach the declaration? |
| `audit_notes`, `auditor`, `audited_at` | free text | |

## Population (contract scope, n = 2,318; measured)

The 246 metadata-scope records are not audited. Categories overlap. A record can, for example, be both `shared_fanout` and
`uncertain_normalization`.

| Category | Definition | Records |
|---|---|---|
| `shared_fanout` | Grouping method `shared_component` with ≥ 2 distinct operations | **821** |
| `multi_raw_grouped` | ≥ 2 raw findings in one semantic change | **821** (the same records as `shared_fanout` in this data) |
| `not_grouped` | Grouping method `singleton` | **1,419** |
| `uncertain_normalization` | `needs_manual_review = true` | **857** |
| `ambiguous_before_after` | At least one before/after flag (below) | **330** |
| `ordinary` | `needs_manual_review = false` | **1,461** |

Fan-out size of the 821 shared-fan-out records, by distinct operations: 2–5: **605**; 6–20: **53**; 21–100: **13**; > 100: **150**.

Review reasons: `possible_shared_fanout_unverified` **776**, `location_not_resolved_in_specs` **214**,
`change_type_not_inferable` **205**, `ambiguous_resolution` **166**, `owner_disagrees_with_oasdiff_shared_schema` **1**.

**Before/after flags.** These are descriptive signals computed by `audit.before_after_flags`, not verified errors. Each side's status is
`present`, `not_found` (the tool looked it up in that version and did not find it), or `not_extracted` (the tool never located it).

| Flag | Rule | Records |
|---|---|---|
| `modification_missing_side` | A modification type (type/constraint/enum/optionality change) where either side is not `present` | **166** |
| `ambiguous_resolution` | The review reason of the same name | **166** |
| `identical_before_after` | Both sides `present` and the extracted values are equal | **108** |
| `addition_unexpected_sides` | An addition type where the status is not base `not_found` with revision `present` | **52** |
| `removal_unexpected_sides` | A removal type where the status is not base `present` with revision `not_found` | **6** |

## Sampling methodology

Seed `20261120` (from the config). Each record is selected **at most once**, in this category order:

1. **`shared_fanout`.** 3 records from each of the 4 fan-out bins (12).
2. **`uncertain_normalization`.** 3 per review reason, and the single `owner_disagrees` record (13).
3. **`multi_raw_grouped`.** 6 records independent of fan-out size.
4. **`not_grouped`.** 8 singletons.
5. **`ambiguous_before_after`.** 8 records, round-robin over the first flag of each record.
6. **`ordinary_random`.** A simple random sample of 10 unflagged records. This step is **not** balanced by API, so it reflects
   the unflagged pool, which Stripe dominates.

Steps 1–4 use a seeded order that alternates API identities and, within an identity, pairs. This keeps Stripe from
filling every category. Ordering uses SHA-256 of `(seed, purpose, candidate_id)`. A re-run with the same data, config and
seed gives byte-identical files (tested).

**Selected: 57 records.** By API: Stripe 21, DigitalOcean 19, GitHub 8, Netlify 4, Twilio 3, Xero 2.

## Representative examples (selected, not yet inspected)

The examples below are quoted from the selected records. The "what to check" column says what the auditor should verify. It
states no result.

| Audit ID | Record | Why selected | What to check |
|---|---|---|---|
| audit-010 | `stripe-api--2026-08--2026-09#c-94c294a81491`, optional response property added under `account/…/external_accounts/…`, **589 operations** | Fan-out > 100 | Whether all 589 operations reach the same declaration, and whether any look-alike singletons belong to it |
| audit-022 | `digitalocean-api-v2--2026-08--2026-09#c-0406c4875e2e`, enum value `CANDIDATE_MODEL_SOURCE_AGENT` added | The only `owner_disagrees_with_oasdiff_shared_schema` record | Our resolution says `schemas/apiListModelEvaluationRunsOutput`; oasdiff's message names the shared schema `apiCandidateModelSource`. Both extracted values are the same `$ref` to `apiCandidateModelSource`, so the enum itself sits one level deeper. Decide which declaration really owns the change. |
| audit-013 | `stripe-api--2026-08--2026-09#c-a25268191ed9`, response property type changed on a nested `anyOf` path | `ambiguous_resolution` | Both sides `not_extracted`. Locate the property by hand in both specs. |
| audit-016 | `digitalocean-api-v2--2026-08--2026-09#c-f7a8984ac176`, `response-body-all-of-added` | `change_type_not_inferable` | Which taxonomy value (if any) fits an `allOf` member added to a response body |
| audit-040 | `stripe-api--2026-09--2026-10#c-9397d2a9a5e3`, enum value added to request property `enabled_events/items` | `identical_before_after` | The extracted base and revision values are equal although oasdiff reports an added enum value. Check whether the extraction picked the wrong location. |
| audit-046 | `digitalocean-api-v2--2026-09--2026-10#c-c6bb4a29bc4f`, request property `droplet_ids` removed | `removal_unexpected_sides` | Both sides are `present`. Check whether the property still exists in the revision under another branch (`oneOf`/`anyOf`) or whether the revision lookup matched the wrong branch. |
| audit-043 | `digitalocean-api-v2--2026-08--2026-09#c-a4ee350a9b50`, optional response property added on an `allOf[#/components/…]` path | `addition_unexpected_sides` | Both sides `not_extracted`. The path uses the `allOf[#/components/schemas/…]` notation, which may be why resolution failed (unverified). Locate it by hand. |
| audit-033 | `github-rest-2026-03-10--2026-08--2026-09#c-6be990cced7c`, endpoint added | `not_grouped` | Baseline singleton. Confirm that endpoint-level findings are rightly not grouped. |

**Observation to verify (from 19 of the 108 `identical_before_after` records).** Both extracted values are the same bare
`{"$ref": …}`. The changed enum lives in the referenced component, which the evidence extractor does not dereference.
This is a property of the evidence field only; it does not affect grouping keys. Annotators are told to follow `$ref`s
(`docs/ANNOTATION_GUIDELINES.md` §5).

## Follow-up: identical before/after values (2026-11-21)

These were investigated automatically in `docs/EVIDENCE_REVIEW.md`:
- 100 of 108 were incomplete extraction (bare `$ref` or truncated values);
- 6 are genuinely unchanged property definitions whose parent `required` list changed;
- 2 need manual investigation.

This is still **not** a manual verification. The audit columns remain empty.

## After the audit

1. Fill in the audit columns.
2. Compute per-category error rates **with the 57-record sample sizes stated**.
3. Fix normalization issues in a **new dataset version**. Do not edit v0.1 candidate files in place.
4. Rows judged `no` for grouping are reported to annotators through `ambiguity_notes`. The annotation sample is not re-drawn.
