# Real-world dataset pilot v0.1: report

> **Date:** 2026-11-19. **Owner:** Akanksha. **Data:** `data/real/pilot/v0.1/`. **Code:** `src/api_sentinel/dataset/`.
> Every number below is **measured** from the generated artifacts (`stats.json`, provenance manifests, `COLLECTION_LOG.csv`),
> unless it is marked **ESTIMATE**. **No gold labels exist yet.**

## 1. Summary

| | Target | **Measured** |
|---|---|---|
| API identities / vendor families | 6 / 6 | **6 / 6** |
| Included version pairs | ≈12–15 | **15** (24 examined, 9 excluded) |
| Raw oasdiff findings | — | **157,353** |
| Semantic candidate changes | ≈100–150 | **2,564** (2,318 contract-scope + 246 metadata-only) |
| Grouped (shared-declaration) changes | — | **821**, covering 155,610 raw findings |
| Candidates flagged for manual review (contract scope) | — | **857** of 2,318 |

The pilot **met its pair and identity targets** but **overshot the candidate target about 15×**. The excess is concentrated in Stripe
(1,562 contract candidates, 67%) and DigitalOcean (518, 22%). Per the instructions, nothing was capped or discarded. §9 proposes a
sampling plan for annotation instead.

## 2. Sources collected

All licenses were verified through the GitHub license API **and** by recording the LICENSE blob at every revision commit
(provenance `license` block). Collection aborts if the SPDX ID differs from `expected_license`.

| Identity | Repo, file | Format | History rule | License (blob) |
|---|---|---|---|---|
| `stripe-api` | `stripe/openapi` `latest/openapi.spec3.json` (5.1 MB) | OAS 3 | Monthly snapshot* | MIT (`LICENSE` edf2d13) |
| `github-rest-2026-03-10` | `github/rest-api-description` `…/api.github.com.2026-03-10.json` (13.8 MB) | OAS 3.0 | Monthly snapshot | MIT (`LICENSE.md` b50625e) |
| `twilio-api-v2010` | `twilio/twilio-oai` `spec/json/twilio_api_v2010.json` (1.9 MB) | OAS 3 | Release tags | MIT (`LICENSE` ca16167) |
| `digitalocean-api-v2` | `digitalocean/openapi` `specification/` (2,909–3,524 files) | OAS 3, multi-file | Monthly snapshot | Apache-2.0 (`LICENSE` 261eeb9) |
| `xero-accounting` | `XeroAPI/Xero-OpenAPI` `xero_accounting.yaml` | OAS 3.0 | Release tags | MIT (`LICENSE` 8a2fc9e) |
| `netlify-api` | `netlify/open-api` `swagger.yml` | **Swagger 2.0** | Release tags | MIT (`LICENSE` 14f72c8) |

\* **Stripe rule change (measured):** a first discovery over the newest 41 release tags (v2562–v2602) found only **2 distinct**
`latest/` specs, because tags mostly update `preview/`. `latest/` is regenerated once per GA API version (commits named "Update OpenAPI for
2026-10-28.endive", etc.), so the monthly snapshot rule selects one GA version per month. Excluded variants: Stripe `preview/` and
`openapi/`; GitHub `descriptions-next/` and GHES files. No replacement sources were needed.

## 3. Pairs: included and excluded

Pairs were examined **newest first** per identity, until `max_included` were included (2 for Stripe, GitHub and DigitalOcean, because of
their large diffs; 3 for the others) or `max_candidates` were examined.

| Pair (base → revision) | Commits | Raw | Semantic | Contract | Grouped | Review | oasdiff s | Preproc. s |
|---|---|---|---|---|---|---|---|---|
| stripe 2026-08 → 2026-09 | 19be337→969d8c3 | 77,142 | 1,043 | 1,042 | 590 | 361 | 15.14 | — |
| stripe 2026-09 → 2026-10 | 969d8c3→51610f5 | 78,534 | 521 | 520 | 155 | 244 | 8.73 | — |
| github 2026-08 → 2026-09 | 92dc700→f0e3835 | 241 | 116 | 116 | 18 | 25 | 2.92 | — |
| github 2026-09 → 2026-10 | f0e3835→e85aa3d | 155 | 80 | 80 | 18 | 12 | 3.16 | — |
| digitalocean 2026-08 → 2026-09 | a000023→569464c | 616 | 549 | 311 | 10 | 407 | 0.88 | 4.47 |
| digitalocean 2026-09 → 2026-10 | 569464c→112b376 | 286 | 207 | 207 | 12 | 34 | 1.06 | 5.00 |
| twilio 2.6.9 → 2.7.0 | 69b05ab→591755b | 11 | 11 | 11 | 0 | 2 | 0.30 | — |
| twilio 2.8.1 → 2.8.2 | ef1d81e→5aa7f31 | 1 | 1 | 1 | 0 | 0 | 0.32 | — |
| twilio 2.10.0 → 2.11.0 | d977514→6891362 | 4 | 1 | 1 | 1 | 0 | 0.32 | — |
| xero 18.0.0 → 19.0.0 | b88556e→448060d | 289 | 13 | 12 | 12 | 9 | 0.26 | — |
| xero 19.1.0 → 20.0.0 | fd9d44b→c651a21 | 50 | 2 | 1 | 1 | 1 | 0.42 | — |
| xero 20.0.1 → 20.1.0 | 7e495a3→cad3832 | 7 | 4 | 3 | 3 | 1 | 0.25 | — |
| netlify v2.61.0 → v2.62.0 | 3928aef→3e0e36b | 4 | 4 | 3 | 0 | 1 | 0.10 | 1.71 |
| netlify v2.62.0 → v2.63.0 | 3e0e36b→04786d9 | 10 | 9 | 8 | 1 | 5 | 0.13 | 1.95 |
| netlify v2.63.0 → v2.63.1 | 04786d9→e79124a | 3 | 3 | 2 | 0 | 1 | 0.12 | 2.04 |

**Excluded (9), all logged with reasons:**

- `identical_bytes` (5): Twilio 2.7.0→2.7.1, 2.7.1→2.8.0, 2.8.0→2.8.1, 2.9.0→2.10.0, 2.11.0→2.11.1. The release did not touch `twilio_api_v2010.json`.
- `no_findings` (2): Twilio 2.8.2→2.8.3 and 2.8.3→2.9.0. The file changed, but oasdiff reports no API change (documentation only).
- `metadata_only` (2): Xero 19.0.0→19.1.0 and 20.0.0→20.0.1. The only finding is `api-version-changed`.

Twilio core v2010 changes rarely: 10 consecutive releases gave only 3 meaningful pairs, with 16 raw findings in total.

## 4. Distributions (contract scope, n = 2,318)

| oasdiff severity (**feature, not a label**) | n |
|---|---|
| INFO | 1,290 |
| ERR | 939 |
| WARN | 89 |

| Direction | n |
|---|---|
| response | 1,249 |
| request | 656 |
| other (endpoint/global) | 413 |

| Change type | n | Change type | n |
|---|---|---|---|
| enum_value_added | 1,030 | constraint_relaxed | 16 |
| optional_property_added | 428 | security_scope_added / removed | 12 / 12 |
| endpoint_added | 345 | response_status_removed | 9 |
| *(not inferable)* | 205 | enum_value_removed | 6 |
| property_type_changed | 59 | property_became_optional | 6 |
| constraint_tightened | 53 | media_type_added | 4 |
| property_removed | 35 | parameter_removed | 2 |
| response_status_added | 35 | property_became_required | 1 |
| endpoint_removed | 22 | | |
| optional_parameter_added | 20 | | |
| required_property_added | 18 | | |

The 205 changes with no inferable type come mostly from `response-body-all-of-added` / `-removed` (66 / 66, DigitalOcean) and `api-schema-removed` (22).
The deterministic rule-ID map covers **436 of oasdiff's 784** rules; unmapped rules get `change_type: null` and are flagged, never guessed.
The 246 metadata-scope candidates (`api-tag-added` 119, `api-tag-removed` 119, `api-version-changed` 8) are kept in
`candidate_changes/` but are **not** queued for annotation.

## 5. Shared-schema fan-out (core research finding)

- **821 grouped changes** account for **155,610 of 157,353** raw findings (98.9%). The group size median is 5 findings, and the largest is **1,420**.
- **Stripe:** 155,676 raw findings → 1,564 semantic changes (≈99.5 findings per change). The largest groups are single property additions
  to `schemas/card.wallet`, `schemas/dispute.intended_submission_method` and `schemas/payment_method_details_card.*`, each reported by oasdiff
  in **1,420 operations**.
- **Real examples:**
  - Twilio: `stir_verstat` added to `schemas/api.v2010.account.call`, in 4 operations, grouped into 1 change.
  - GitHub: new `access` value of `copilot-seat-details.plan_type`, in 2 operations.
  - Xero: `RoundingAmount` added to `schemas/Invoice`, in 14 findings.
- **Grouping rule:** same rule, same non-location arguments, and the element resolves (via `$ref`) to the **same declaring component and
  path**. Text similarity alone never merges findings. Unresolved look-alikes on different operations stay separate and are flagged
  `possible_shared_fanout_unverified` (776 contract candidates).
- **Independent cross-check:** oasdiff's own `sharedSchema` field (present on 21,041 Stripe findings) is compared with our `$ref`
  resolution. They disagreed **once** (`digitalocean-api-v2--2026-08--2026-09#c-0406c4875e2e`), and that change is flagged.

## 6. Validation and preprocessing issues (all resolved or documented)

| Issue | Handling |
|---|---|
| Xero: oasdiff refused **every** version ("duplicate endpoint: `/Accounts/{AccountID}/Attachments/{AttachmentID}` vs `…/{FileName}`") | `--include-path-params` for Xero only (the flag oasdiff suggests), recorded in `sources.yaml` and provenance |
| Xero YAML: unquoted dates parsed as `datetime` by PyYAML | JSON-compatible YAML loader (no implicit timestamps), so dates stay strings |
| Netlify: Swagger 2.0 | `swagger2openapi@7.0.8`. The original is preserved, and both are validated (`validation.original` = 2.0, analyzed = 3.x). |
| DigitalOcean: multi-file source | The tarball at the commit is preserved, `specification/` extracted, then bundled with **`@redocly/cli@1.0.0-beta.104`**, the version DigitalOcean's own lockfile pins |
| Validation | Structural (version field, info, paths, ≥1 operation) **plus** oasdiff successfully loading both specs. Full JSON-Schema validation was **not** performed. |
| oasdiff path notations found on real data | `anyOf[subschema #N: Title]` (1-based, title authoritative), `BASE -> REVISION` subschema mapping, and the `(shared schema: …)` text suffix. All handled and covered by tests. `docs/OASDIFF.md` updated. |
| **iCloud Drive** created conflict copies (`… 2.json`) of output files during reruns | Detected and removed by the stale-output check. **Recommendation: move the repository out of iCloud-synced `~/Documents`.** |

**Pipeline bugs found and fixed during the pilot** (reported for transparency):

- The first normalizer did not understand oasdiff's `anyOf` notation or the shared-schema suffix, so Stripe was left at 21,561 "semantic" changes.
- The look-alike flag fired on endpoint-level findings.
- A stale-output check split pair IDs on `.` and deleted current outputs. Only regenerated files were affected, and a regression test now covers it.

All final numbers come from the corrected pipeline.

## 7. Runtime (measured, MacBook, warm cache)

- oasdiff per pair: 0.10–15.14 s (the Stripe pairs take 8.7–15.1 s; everything else ≤ 3.2 s).
- Preprocessing per pair: DigitalOcean bundling 4.5–5.0 s; Netlify conversion 1.7–2.0 s.
- A full `collect` + `report` rerun with cached specs: **≈95–105 s** wall-clock, most of it Stripe normalization.
- `discover` (GitHub API, first run): ≈4 min. The initial spec downloads were not separately timed. The spec cache is ≈136 MB.

## 8. Limitations

1. **Imbalance:** Stripe and DigitalOcean dominate the candidates. The evaluation sample must be stratified per identity (§9).
2. **Monthly snapshots** (Stripe, GitHub, DigitalOcean) aggregate many commits into one pair. That is appropriate for "what a client sees month to
   month", but the pairs are larger than release-to-release diffs.
3. **Normalization depends on oasdiff's English message format** (`--lang en` is pinned) for argument extraction. Location
   evidence is resolved only for schema properties and parameters; other rules carry operation-level evidence only.
4. **Structural validation only.** There is no JSON-Schema validation of the vendor specs.
5. **No human labels yet.** Every label-dependent claim is pending.
6. **Contamination:** all six APIs are popular. Their specs are likely in LLM training data (relevant to the LLM baselines).

## 9. Annotation effort: ESTIMATE (no annotation has been done)

No rows have been annotated, so **no annotation time was measured**. Assumed per-row times are 1–2 min for unflagged rows and 3–6 min for
flagged rows.

| Pool | Rows | **ESTIMATED** time |
|---|---|---|
| All contract candidates | 2,318 (1,461 unflagged + 857 flagged) | ≈67–134 h: **not feasible** for one annotator before Dec 15 |
| Recommended pilot gold sample | **≈150–200** | ≈5–10 h |

**Recommended pilot sample.** This has since been implemented as a seeded sampler; see §12 for the measured selection.

- Stratify by **identity** (cap ≈25% per identity; include all Twilio, Xero and Netlify rows).
- Stratify by **oasdiff severity** and **direction**, and **include flagged rows** proportionally.
- Fix the sampling seed and record sampling weights.
- **Measure real minutes per row** on the first 30 rows. That replaces this estimate before committing to the full target.

## 10. Proposed shared-schema changes (documented only; shared schemas NOT modified)

The pilot used dataset-specific models (`src/api_sentinel/dataset/models.py`). For the shared `ChangeRecord` (`docs/SCHEMAS.md`),
I propose the following for review:

1. **Semantic changes span several operations:** add `raw_finding_ids: list` and `affected_operations: list`, alongside or replacing the single `operation`.
2. **Change-ID scheme v2** for semantic changes. The key is rule + shared declaration (component, path, arguments); for singletons, the oasdiff fingerprint.
   Scheme v1 (one ID per finding) remains valid for raw findings.
3. `oasdiff_fingerprint` → a list (one per member finding).
4. Add `candidate_scope` (`contract` | `metadata`), `grouping` (method, confidence) and `needs_manual_review` / `review_reasons`.
5. `change_type` must allow "not inferable" (map to `other` plus a flag). `direction` `other` should map to the shared `global`/`security` values.

## 11. Next steps toward 20–30 identities and 50–100 pairs

1. **Annotate the stratified pilot sample** (§12). Measure time per row and κ, then revise `docs/ANNOTATION_GUIDELINES.md`.
2. **Add identities from the verified source list** (`docs/DATASET_RESEARCH.md` §2a). Prefer release-tagged sources (Okta, after its license is confirmed; Docker
   (check OAS 3.2 support); Linode; Kratos; Box) and further **products** from Twilio and Xero as separate identities in the same split group.
3. **Cap per-pair candidate volume at sampling time, not collection time**, so that every raw finding stays preserved.
4. **Extend the taxonomy map** for `allOf`/`anyOf`/`oneOf` rules (the largest unmapped group).
5. **Move the repo out of iCloud** before scaling, since sync conflicts and hidden `.pth` files are recurring hazards.

## 12. Annotation preparation (added 2026-11-20)

**MEASURED** = counted from the generated files. **ESTIMATE** = an assumption, not yet measured. **No annotation has happened. No
gold labels exist.** The collected pilot data was **not** re-collected or modified. The sampler and audit only read it.

### 12.1 Integrity check (MEASURED)

`python -m api_sentinel.dataset verify` checks every included pair:
- the SHA-256 of each gzip file, and of its decompressed bytes, against the provenance manifest;
- that raw outputs, indexes and candidate files decompress cleanly;
- the row counts against provenance.

**All 15 pairs: ok.**

### 12.2 Annotation sample (MEASURED, seed 20261120)

Files are in `annotations/pilot_v0.1/`. Code: `src/api_sentinel/dataset/sampling.py`. Config: `annotations/pilot_v0.1/sampling_config.yaml`.

| Set | n | Design | Use |
|---|---|---|---|
| API-balanced stratified (file `representative.jsonl`) | **150** | Stratified, with design weights (below). API-balanced, **not** self-weighting. | Gold-standard evaluation. Unweighted results describe the API-balanced sample; design-weighted ones describe the pool. |
| Targeted | **30** | Purposive, from records not in the representative set | Stress-test difficult cases; **not** for population estimates |
| Calibration | **10** | From records outside both sets | Annotator practice only; never gold |
| Double annotation | **30** of the 180 | 24 representative (4 per API) + 6 targeted | κ and adjudication |

**API-balanced design** (full methodology and verification: `docs/SAMPLING_METHODOLOGY.md`):
1. Each API identity gets an equal share of 150, capped at its size (water-filling): Twilio 13, Netlify 13 and Xero 16 are
   taken in full, and the remaining 108 are split 36/36/36 among Stripe, DigitalOcean and GitHub.
2. Within an identity, the share is split across pairs in proportion to size, with at least one per pair.
3. Within a pair, the explicit strata are the hidden oasdiff severity (proportional, at least one per non-empty stratum when room allows).
4. Change type is an *implicit* stratum: a fractional-interval systematic sample over records sorted by change type, direction
   and rule. Each record's inclusion probability is exactly n_h/N_h, and its weight is N_h/n_h.

The weighted representative sample reproduces the pool's severity totals exactly (INFO 1,290 / ERR 939 / WARN 89).

| API | Pool | Representative | Targeted | Inclusion probability (representative) |
|---|---|---|---|---|
| stripe-api | 1,562 | 36 | 18 | 0.022–0.091 |
| digitalocean-api-v2 | 518 | 36 | 8 | 0.048–0.25 |
| github-rest-2026-03-10 | 196 | 36 | 4 | 0.14–0.20 |
| xero-accounting | 16 | 16 | 0 | 1 |
| netlify-api | 13 | 13 | 0 | 1 |
| twilio-api-v2010 | 13 | 13 | 0 | 1 |

Hidden severity, representative: INFO 114, ERR 28, WARN 8. Targeted: ERR 16, INFO 14.
Records flagged `needs_manual_review`: **49** of the representative set and **25** of the targeted set. The other 5 targeted records are
unflagged large fan-out changes (≥ 50 operations).

The targeted quotas, in priority order, were:

| Category | Records |
|---|---|
| `owner_disagrees_with_oasdiff_shared_schema` | 1 (the only one) |
| `ambiguous_resolution` | 6 |
| `location_not_resolved_in_specs` | 6 |
| `change_type_not_inferable` | 6 |
| `possible_shared_fanout_unverified` | 6 |
| large shared fan-out (≥ 50 operations) | 5 |

All targeted records come from Stripe, DigitalOcean and GitHub, because the three small identities are entirely in the
representative set.

**Blinding.** Annotator files carry no severity, rule ID, review flags, grouping confidence, sample set or
double-annotation marker (tested). The hidden fields live in `sampling_frame.jsonl` (all 2,318 eligible records, with stratum,
probability and weight). The 246 metadata-scope records are excluded from annotation and remain in `candidate_changes/`.

**Assignments.** `annotator_A` and `annotator_B` each get 105 rows: the 30 overlap rows plus 75 rows of their own, split
evenly by API. The order is shuffled per annotator, and no row appears twice in one assignment.

### 12.2a Evidence review (added 2026-11-21; MEASURED, `docs/EVIDENCE_REVIEW.md`)

- Of the 108 identical before/after records, 100 had incomplete extraction (19 bare `$ref`s, 81 values truncated at
  600 characters). In 6 the property was genuinely unchanged and the change is in the parent `required` list. 2 need manual
  investigation; both are outside the sample.
- All 190 annotator-facing records now carry resolved evidence: verified pointers, `$ref`s resolved, parent and operation
  context, and the structural diff. **0 need a manual spec lookup.** The selection is unchanged, guarded by frozen ID-order hashes.
- `NOT_A_CHANGE` is now a **disposition**, separate from the three labels (`docs/ANNOTATION_GUIDELINES.md` §7a).

### 12.3 Semantic-change audit

`docs/SEMANTIC_CHANGE_AUDIT.md`. **57 records** were selected across 6 categories. **Manual inspection has not been done.**

### 12.4 Effort (ESTIMATE, unchanged assumptions from §9)

| Work | Rows | **ESTIMATE** |
|---|---|---|
| Calibration (both annotators) | 10 × 2 | ≈1–2 h in total |
| Main round | 105 per annotator | ≈3.5–7 h per annotator |
| Adjudication | ≤ 30 | ≈1 h |
| Audit | 57 | ≈2–4 h |

These figures will be replaced by the measured `minutes_spent` after the round.

### 12.5 Known limitations

- 150 rows over 6 identities gives wide confidence intervals for per-identity results. The 30 overlap rows give a wide interval for κ.
- In the large identities, the representative set has 36 rows, and rare change types appear in the representative set by chance only. The targeted set does not fix that, because it is selected by normalization difficulty, not by change type.
- Weighted estimates apply to *this pool*, not to "APIs in general". The pool is itself shaped by our choice of identities and pairs.

## Reproduce

```bash
bash scripts/dataset/prepare_annotation.sh   # verify + audit + sample (offline; reads the pilot data only)
bash scripts/dataset/run_pilot.sh   # collect + report from the frozen selection.json (idempotent; move the repo out of iCloud first)
.venv/bin/python -m pytest -q tests/test_dataset_*.py
```
