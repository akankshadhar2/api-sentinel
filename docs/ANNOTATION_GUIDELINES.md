# Annotation guidelines: pilot v0.1

> **Status:** draft v0.3 for the pilot annotation round (v0.3: resolved evidence and the separate `disposition` field). Owner: Akanksha. To be revised after calibration (§9).
> **Your input:** `annotations/pilot_v0.1/assignments/annotator_<X>.{jsonl,csv}`, one row per semantic change.
> **No row has a gold label.** Every annotation field starts empty and is filled by a human only.

## 1. What you are labeling

Each row is one **semantic change** between a *base* and a *revision* OpenAPI spec of the same API. The change can cover
**several raw oasdiff findings** when one declaration is reached from several operations. For example, one property removed from
`#/components/schemas/Pet` affects every operation that returns a `Pet`. You label the **underlying change once**.

The question to answer:

> **Can a client written correctly against the base spec fail, or violate the revised contract, when it talks to a
> server that implements the revision?**

### What each row shows you

| Field | Meaning |
|---|---|
| `candidate_id`, `pair_id`, `api_identity`, `vendor` | Identifiers |
| `change_type` | Taxonomy value from a deterministic rule map. It is `null` when not inferable, and **it is a description, not a verdict**. |
| `direction` | `request`, `response`, or `null` (endpoint-level or other) |
| `change_description` | Up to 3 distinct tool messages describing the change (`n_distinct_descriptions` gives the total) |
| `affected_operations` | The first 20 `METHOD path` entries (`n_affected_operations` gives the total) |
| `evidence.resolved` | Before/after evidence resolved against both specs: JSON pointers, values with `$ref`s resolved, parent schema, operation context, the structural difference (§5) |
| `evidence.tool_extraction` | The original extraction made during normalization. It may be shortened or a bare `$ref`, so prefer `resolved`. |
| `manual_spec_lookup_required`, `manual_lookup_reasons` | `true` when the evidence could not be reliably extracted: find the element in the specs yourself |
| `base_spec`, `revision_spec` | Git ref, commit SHA and a GitHub URL pinned to that commit. **These are the authoritative sources.** |

### What you deliberately do not see

- the oasdiff severity (INFO/WARN/ERR) and rule ID;
- any model or classifier prediction;
- the tool's normalization confidence and review flags;
- whether a row is from the representative or the targeted sample, or is also given to another annotator.

This avoids anchoring. Do not look these up in `sampling_frame.jsonl`, `candidate_changes/` or the audit files, and do not
use any LLM.

## 2. Labels and criteria

| Label | Criterion: assign it when… | Typical examples |
|---|---|---|
| `BREAKING` | **Some** client that follows the base contract **will** fail or violate the revised contract, **without any extra assumption** about how it is written | Endpoint or operation removed; a new **required** request parameter or property; a request enum value removed; a request constraint tightened (shorter `maxLength`, narrower pattern); an incompatible property type change; a response property the base contract **required** removed; a security requirement or scope added |
| `POTENTIALLY_BREAKING` | Failure **depends on how the client is written or used**, and the spec does not settle it | A new **response** enum value (breaks exhaustive switches or closed enums); a new response status code; a response property becoming optional or nullable; a changed default; `allOf`/`anyOf`/`oneOf` restructuring whose effect depends on the deserializer; an optional response property removed |
| `NON_BREAKING` | Every client that follows the base contract keeps working, **under the standard assumptions in §3** | New endpoint; new **optional** request parameter or property; new optional response property; a request constraint relaxed; a request enum value added; a description-only change |

### Telling BREAKING from POTENTIALLY_BREAKING

Ask two questions in order:

1. **Is there a concrete request or response, valid under the base spec, that the revision rejects, or that a
   base-conforming client must mis-handle?** If yes, **and** the failure needs no assumption beyond §3, the label is `BREAKING`.
   Example: base `limit` accepts 1–1000 and the revision 1–100, so `limit=500` is now rejected.
2. **Does the failure need a specific (if common) client behavior that the spec does not require?** Examples are an exhaustive
   switch, strict deserialization, or treating an optional field as always present. If yes, the label is `POTENTIALLY_BREAKING`.
   **Name that behavior** in `affected_client_behavior`.

**Direction matters.** Removing an enum value is usually `BREAKING` in a *request* and `NON_BREAKING` in a *response*.
Adding one is `NON_BREAKING` in a request and `POTENTIALLY_BREAKING` in a response.

**Judge the contract, not intent or rollout.** "It's still beta" or "the changelog says non-breaking" does not
change the label. Note such context in `ambiguity_notes`.

## 3. Missing client context: standard assumptions

You never know the real clients. Assume a client that:

- (A1) sends only what the base spec defines and marks valid;
- (A2) **ignores unknown response properties** (the common tolerant-reader default);
- (A3) does **not** assume an optional response property is present;
- (A4) **may** use closed enums and exhaustive handling of response status codes and enum values. This is why those cases are
  `POTENTIALLY_BREAKING`, not `NON_BREAKING`.

If the label would change under a different reasonable assumption:

1. label it under A1–A4;
2. write the alternative in `ambiguity_notes`, for example "BREAKING if clients use strict deserialization";
3. lower `confidence`.

Do **not** invent usage data, and do not label based on how popular the endpoint seems.

## 4. Citing evidence from both specifications

`evidence_base` and `evidence_revision` are **mandatory**. Open the pinned spec (`base_spec.source_url` and
`revision_spec.source_url`) and cite:

```
<JSON pointer or path> : <short quote or value>
e.g.  #/components/schemas/Charge/properties/status/enum : ["pending","succeeded","failed"]
      #/paths/~1v1~1charges/post/parameters/2 : {"name":"limit","in":"query","required":true}
```

- If the element **does not exist** on one side, write `absent: <the pointer where it would be>`.
- For DigitalOcean (multi-file source) and Netlify (Swagger 2.0, converted), cite the **original** file and path in the
  repo. The URL is pinned to the commit.
- Quote only enough to support the label (≤ 200 characters per field).
- Use `evidence.resolved` pointers to find the element quickly, then quote the spec. The evidence field is a convenience and may be incomplete (§5).

## 5. The `evidence` field

**`evidence.resolved`** (use this first) was built by re-locating the change in both pinned specs:

| Key | Meaning |
|---|---|
| `base` / `revision` → `status` | `present`: found (pointer verified). `not_found`: looked up and absent (`expected_pointer` says where it would be). `not_located` / `ambiguous`: could not be pinned down. |
| `pointer` | The JSON pointer **in the analyzed file**. For DigitalOcean (redocly bundle) and Netlify (OAS 3 conversion), find the same element in the original repo file (§4). |
| `value` | A size-bounded summary. Local `$ref`s are resolved under `resolved`, and very long text or lists are cut (`…(truncated)` / `…N more`). |
| `parent` | The containing schema, and `property_required_in_parent`, **which is decisive for optionality changes** |
| `operation` | `operationId`, summary and deprecated flag on that side |
| `difference` | Structural diff: `list_changed` (enum or scope `added_values` / `removed_values`), `changed`, `added`, `removed`, `ref_changed` (the schema reference was swapped), or `parent_required_change`. Or `element: added/removed`. |
| `change_visible_at_location` | The reported change was found at that element. For enum and scope rules this means the exact value; for other rules it means only that *some* difference exists. |

**Rules:**
- **`manual_spec_lookup_required = true`:** the tool could not reliably extract the evidence. Find the element yourself, cite it,
  and start `ambiguity_notes` with `EVIDENCE:`.
- **Resolved evidence is a convenience, not ground truth.** Always confirm it in the specs before citing it.
- `evidence.tool_extraction` is the original normalization output, kept for transparency. A bare `{"$ref": …}`
  or identical before/after values there are known display limitations (`docs/EVIDENCE_REVIEW.md`), not evidence that nothing changed.
- **The path notation in `change_description`:**
  - `anyOf[subschema #N: Title]` means the N-th branch (1-based) titled `Title`;
  - `allOf[#/components/schemas/X]` means the member that references `X`;
  - `X -> Y` inside a bracket means *base title -> revision title*;
  - `(shared schema: S, also at …)` means oasdiff itself saw the same schema elsewhere.

## 6. Shared-schema changes (many affected operations)

- **Label the declaration change once**, not per operation. `n_affected_operations` is reach, not severity. A change that
  is `NON_BREAKING` for one operation is `NON_BREAKING` for 500.
- If the declaration is used **in both requests and responses**, judge both directions. The label is the **worst case** over
  the affected operations. Write which side drives it in `rationale`.
- If some listed operations **do not** actually reach the declaration, or similar findings elsewhere clearly belong to the
  same change, keep the label for the declaration and describe the grouping problem in `ambiguity_notes`. Start the note with
  `GROUPING:`. **Do not split or merge rows yourself.**
- Cite the **component** in the evidence fields (e.g. `#/components/schemas/Account/properties/…`), plus one example operation.

## 7. Recording uncertainty

| Field | Content |
|---|---|
| `confidence` | `high`: the specs settle it. `medium`: it depends on one standard assumption, or the evidence was hard to locate. `low`: you are unsure between two labels. |
| `ambiguity_notes` | What made it hard: the competing label and the assumption that would flip it, and `GROUPING:` / `EVIDENCE:` problems with the tool output |
| `rationale` | 1–3 sentences: the reason **and** the assumption used (e.g. "A4: clients may switch exhaustively on `status`") |
| `affected_client_behavior` | What the client does that is affected, e.g. "deserializes `status` into a closed enum" |
| `failure_mode` | What goes wrong (e.g. "400 on a previously valid request", "deserialization error"), or `none` |

## 7a. Disposition (separate from the compatibility label)

The label set stays **exactly three**: `BREAKING`, `POTENTIALLY_BREAKING`, `NON_BREAKING`. Whether a row *gets* a label is a
separate decision, recorded in `disposition`:

| `disposition` | When | `gold_label` |
|---|---|---|
| `labeled` | The row is a real contract change you could judge. **This covers almost every row.** | **Required**, one of the three labels |
| `not_a_change` | The two specs show **no difference** for this element, e.g. a tool artifact. This is an exclusion decision, **not** a fourth label. | **Must stay empty** |
| `insufficient_evidence` | You cannot locate or understand the element in the pinned specs even after a manual lookup | **Must stay empty** |

Never pick `not_a_change` or `insufficient_evidence` because the *label* is hard. Choose the best label with `confidence: low`.
For both exclusions, explain in `ambiguity_notes` (start with `NOT_A_CHANGE:` or `EVIDENCE:`) and cite what you checked in
`evidence_base` / `evidence_revision`.

**How excluded rows are handled:**
- **Adjudication:** disposition is adjudicated **first**. If the annotators disagree on disposition, the adjudicator decides it
  (`adjudicated_disposition`) before any label. A row adjudicated as excluded gets no gold label.
- **Agreement:** report agreement on disposition separately (counts plus percentage agreement). Compute κ on the label only over rows that **both**
  annotators marked `labeled`, and state that n.
- **Evaluation:** excluded rows are **removed from every compatibility-label metric**: accuracy, F1, confusion matrices and
  BREAKING recall. They are never counted as correct or incorrect predictions of any class.
- **Reporting:** report the number of excluded rows per disposition and sample set, and for the API-balanced sample their
  **design-weighted share** of the pool. That share estimates the pipeline's false-candidate rate, a normalization-quality metric. Design weights are **not** rescaled.
  Metrics over labeled rows are domain estimates over "real changes".
- **Dataset:** excluded rows stay in the dataset with their disposition. They are never deleted, and they feed the
  normalization fixes for the next dataset version.

Also fill in `minutes_spent` (whole minutes), `annotator` (your annotator ID, e.g. `annotator_A`) and `annotated_at` (ISO date),
and set `review_status` to `annotated`.

## 8. Allowed and forbidden sources

**Allowed:** the two pinned specs, this document, the vendor's public changelog or upgrade guide **as context only**, and
the HTTP/OpenAPI specifications.

**Forbidden:**
- oasdiff levels or the output of other tools;
- provider tooling verdicts (e.g. `BREAKING CHANGE:` commit messages, vendor CI);
- **any LLM** output;
- our classifiers' predictions;
- discussing a row with the other annotator before both of you have submitted.

## 9. Independent annotation and adjudication

**Files** (all in `annotations/pilot_v0.1/`):

| File | Who uses it |
|---|---|
| `calibration.jsonl` | Both annotators, before the main round (practice; never gold) |
| `assignments/annotator_A.*`, `assignments/annotator_B.*` | Each annotator works **only** in their own file (fill `disposition` first, then the label). Each has 105 rows, of which 30 are also in the other file. Overlap rows are shuffled in and not marked. |
| `adjudication_template.csv` | The adjudicator, after both annotators finish |
| `combined_annotation.csv`, `sampling_frame.jsonl`, `sampling_manifest.json` | The dataset owner only. They contain the sample-set marker or hidden fields. |

**Process:**

1. **Calibration (before the main round).** Both annotators independently label the 10 rows in `calibration.jsonl`. These are
   drawn from the pool **outside** the 180 sampled rows, so discussing them does not contaminate the overlap set. They then
   compare, discuss, and record any guideline changes here, with a version bump. Calibration labels are **never gold** and are
   **not** part of κ.
2. **Independent annotation.** Each annotator labels their file alone. They do not share files and do not discuss rows until both are finished.
3. **Agreement.** Report disposition agreement on the 30 overlap rows. Then compute Cohen's κ on the label (and percentage
   agreement) over the overlap rows both annotators marked `labeled`, reporting the API-balanced part (≤ 24) and the targeted
   part (≤ 6) separately. Report κ with its sample size. 30 rows give a wide confidence interval.
4. **Adjudication.** Copy both annotators' dispositions, labels, confidences and rationales into `adjudication_template.csv`, then set
   `disposition_agreement` and `label_agreement` to `yes` or `no`. Settle the disposition first (§7a). For
   every disagreement, the adjudicator (a third person if one is available, otherwise both annotators together, recorded as such) chooses
   `adjudicated_disposition` and, if `labeled`, `adjudicated_label`, writes `adjudication_rationale` and flags `guideline_change_needed`. **Both original labels are
   kept.** The adjudicated label becomes gold for overlap rows, and `review_status` becomes `adjudicated`.
5. **Single-annotated rows** (150) with `disposition = labeled` become gold with `review_status = annotated`. Single-annotated
   rows with an exclusion disposition are re-checked by the dataset owner before the exclusion is final. A low-confidence row may be sent to adjudication too.
6. **Time:** sum `minutes_spent` and report the median per row. This replaces the ESTIMATE in `docs/PILOT_REPORT.md` §9.
