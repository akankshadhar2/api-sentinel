# Shared data contracts (PROPOSAL)

> **Status: draft `0.1-draft`. Needs review by the whole team (Akanksha, Sriya, Amitha) before other modules depend on it.**
> Dataset owner: **Akanksha** (collection, annotation, QC, documentation).
> Code: `src/api_sentinel/schemas/` (Pydantic v2). Tests: `tests/test_schemas.py`.
> Author: change-analysis workstream (Akanksha).

These models define what the change-analysis pipeline produces, what the dataset workstream
labels, and what test generation consumes. They formalize the record convention already in
`data/README.md`. **Every existing record in `data/sample/v0.1` validates unchanged and
round-trips exactly**, and the experiment runner needs no changes.

## Data flow

```
SpecPair (base.yaml, revision.yaml)
   │  change analysis (oasdiff + custom rules → normalize)
   ▼
ChangeRecord[]            unlabeled, one per detected change
   │  dataset workstream adds gold_label
   ▼
LabeledChangeRecord[]     data/<name>/<version>/<split>.jsonl  →  experiment runner
   │
   ▼  (later) impact reasoning → test generation
```

## Models

### `SpecPair`: one base/revision comparison

| Field | Type | Notes |
|---|---|---|
| `pair_id` | slug | Stable and unique, e.g. `stripe-2024-06-20--2024-09-30`. Prefixes every `change_id`. |
| `base_path`, `revision_path` | str | Repo-relative POSIX paths (absolute paths and `..` are rejected) |
| `api_name`, `base_version`, `revision_version` | str? | |
| `source_url`, `license` | str? | Where the specs came from; SPDX license id |
| `notes` | str? | |

Proposed layout: `data/specs/<pair_id>/{base.yaml, revision.yaml, pair.yaml}`, where `pair.yaml` is this model.

### `Operation` and `Location`

| `Operation` | | `Location` (all optional) | |
|---|---|---|---|
| `method` | `GET`, `POST`, … (upper case) | `section` | `requestBody`, `response`, `parameter`, `security`, `path` |
| `path` | `/pets/{petId}` (as in the spec) | `status` | `"200"` |
| `operation_id` | str? | `media_type` | `application/json` |
| | | `parameter_in`, `parameter_name` | `query`, `limit` |
| | | `json_pointer` | `/properties/tag` |

`operation` is null for spec-wide changes such as global security.

### `ChangeRecord`: one detected change (unlabeled)

| Field | Type | Existing in v0.1? | Notes |
|---|---|---|---|
| `change_id` | str | ✓ | `<pair_id>#<suffix>`. See Change IDs below. |
| `pair_id` | slug | ✓ | |
| `source` | `oasdiff` \| `custom` | ✓ | |
| `rule_id` | str | ✓ | oasdiff check id, or `custom:<name>` (enforced) |
| `operation` | Operation? | ✓ | |
| `location` | Location | ✓ | Defaults to empty |
| `change_type` | ChangeType | ✓ | Taxonomy below |
| `direction` | `request` \| `response` \| `parameter` \| `security` \| `global` | ✓ | |
| `before`, `after` | JSON? | ✓ | The changed element in each spec, **when known**. oasdiff 1.39.0 never provides these (observed). |
| `message` | str? | ✓ | oasdiff's `text`. Currently the only place oasdiff names the property, parameter or status. |
| `tool_severity` | `ERR` \| `WARN` \| `INFO`? | ✓ | oasdiff's level (`3`/`2`/`1` in its JSON output; observed). Used only by the reference baseline and **never shown to the LLM**. |
| `id_scheme` | str? | new | `"v1"` for pipeline-generated IDs; null for hand-written ones |
| `oasdiff_fingerprint` | str? | new | oasdiff's 12-hex `fingerprint`. Part of the change-ID key for oasdiff findings (see below). |
| `attributes` | dict | new | Extra tool output kept for traceability |

Unknown fields are **rejected** (`extra="forbid"`), so a typo such as `severity` fails loudly.

### `LabeledChangeRecord`

`ChangeRecord` plus `gold_label`: `BREAKING` \| `POTENTIALLY_BREAKING` \| `NON_BREAKING`. This is one line of
`data/<name>/<version>/<split>.jsonl`. `ChangeRecord` rejects `gold_label`, so unlabeled and labeled
data can't be confused.

## ChangeType taxonomy (v1 draft)

Every value already used in `data/sample/v0.1` is kept (marked ✓), because published datasets are immutable.
`direction` says whether a property change is in a request or a response, so the property types
are not duplicated per direction.

| Group | Values |
|---|---|
| Endpoints | `endpoint_added` ✓, `endpoint_removed` ✓, `endpoint_deprecated` |
| Parameters | `optional_parameter_added` ✓, `required_parameter_added`, `parameter_removed`, `parameter_became_required`, `parameter_became_optional`, `parameter_type_changed` ✓ |
| Properties | `optional_property_added` ✓, `required_property_added` ✓, `property_removed` ✓, `property_became_required`, `property_became_optional`, `property_type_changed` ✓ |
| Enums | `enum_value_added` ✓, `enum_value_removed` |
| Constraints | `pattern_tightened` ✓, `pattern_changed`, `max_length_decreased` ✓, `constraint_tightened`, `constraint_relaxed`, `default_value_changed` ✓ |
| Responses | `response_status_added` ✓, `response_status_removed`, `media_type_added`, `media_type_removed` |
| Security | `security_scope_added` ✓, `security_scope_removed`, `security_requirement_added`, `security_requirement_removed` |
| Fallback | `other`: an oasdiff rule with no mapping yet. Always logged, never dropped. |

The taxonomy is **descriptive** (what changed), not a verdict. Whether a change breaks clients is the
classifier's job and the gold label's. For example, `enum_value_removed` breaks clients in a request
parameter but is usually safe in a response. The mapping from oasdiff rule IDs to these values will be a
versioned data file (`analysis/taxonomy/oasdiff_v1.yaml`, Phase 3), checked against the full
`oasdiff checks` list.

## Change IDs (scheme `v1`)

Gold labels are keyed by `change_id`, so **re-running the pipeline on the same spec pair must produce
the same IDs**. Otherwise labels would become detached from their changes.

```
change_id = f"{pair_id}#{sha256(canonical_json(key)).hexdigest()[:12]}"
key = {"scheme": "v1", "source", "rule_id",
       "method", "path",                       # from operation (null if absent)
       "discriminator": ...}                   # tells same-rule changes on one operation apart
discriminator = oasdiff_fingerprint            # source == "oasdiff"
              | {"location": {non-null Location fields}, "before", "after"}   # source == "custom"
canonical_json = json.dumps(key, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
```

**Why the oasdiff fingerprint is in the key** (revised after the Phase 0 spike; see `docs/OASDIFF.md`).
The first draft keyed oasdiff findings on rule, operation, location and before/after. But oasdiff 1.39.0
provides **no structured location or values**, so two removed properties on the same operation would have
received the **same ID**. This was observed. oasdiff's `fingerprint` is computed from the change's
underlying values, not its message, and it was observed to be:

- identical on re-runs;
- unchanged under `--lang ru`;
- unchanged after unrelated edits to the base spec;
- different for same-rule findings.

Its limits: it changes if the base spec renames or reorders things, and possibly across oasdiff versions.
That is why the **oasdiff version is pinned per dataset version** and recorded in provenance.

What is deliberately **not** in the key:

- **`message`:** it changes with `--lang` and between oasdiff versions.
- **`change_type` and `direction`:** fixing the taxonomy mapping must not change IDs.
- **`tool_severity`:** oasdiff levels can be overridden or lowered.
- **Source line numbers:** observed to shift with unrelated edits.
- **`operation_id`:** it is renamed more often than the path.

Rules:

- Two *identical* records collapse into one.
- Two *different* records with the same ID are an error, never silently merged.
- Hand-written records (such as `data/sample/v0.1`) keep their IDs, with `id_scheme: null`.
- Changing the scheme means `v2` **and** a new dataset version.

## Decisions for review

**Dataset owner (Akanksha), for team review.** Ownership of the dataset (collection, annotation, QC and documentation) moved
to Akanksha after this draft was written. These questions are now tracked in `docs/PILOT_REPORT.md`,
`docs/ANNOTATION_GUIDELINES.md` and `docs/DATASET_RESEARCH.md`, but changes to the **shared** models still need agreement from all three.
Pilot answers so far: three labels kept (1); real-pilot layout `data/real/pilot/v0.1/` with full provenance manifests (2);
the annotation fields live in dataset-specific models, not the shared ones (4); shared-schema fan-out is grouped into one
semantic change (5). See `docs/PILOT_REPORT.md` §10 for the proposed shared-schema changes.

1. **The label set.** Keep three classes, or collapse `POTENTIALLY_BREAKING`? Who writes the labeling guidelines?
2. **The spec-pair layout and `SpecPair` fields.** Is `data/specs/<pair_id>/` and `pair.yaml` acceptable? Are `source_url` and `license` enough provenance?
3. **The `change_id` stability rules.** Is it OK that a re-run on an *edited* spec pair produces new IDs, which then need relabeling?
4. **Annotation metadata.** Should `LabeledChangeRecord` carry an annotator, a confidence or a rationale?
5. **Shared-schema fan-out.** Removing one property from a `components` schema used by N operations gives
   **N findings**, one per operation (observed). Do we label each of them, or group them as one change?
   This affects class balance and metrics.

**Amitha (test generation):**

6. **Inputs.** Is `operation` + `location` + `before`/`after` enough to target a regression test? Which `Location` fields are missing?
7. **`before`/`after`.** oasdiff gives no structured values, only text. Which change types need real values for test generation? Those get extractors or custom rules first.
8. **The impact-assessment output** (planned for the LLM phase): agree on a `suggested_test_scenarios` shape early.

**Both:**

9. Should shared schemas live in `src/api_sentinel/schemas/`, with changes merged only after review by all three of us?
10. The schema version is `0.1-draft` until approved, then `1.0`.
11. **Pinning oasdiff per dataset version** (currently 1.39.0). Upgrading it may change fingerprints, and with
    them change IDs, so an upgrade means a new dataset version.

## Resolved by the Phase 0 spike

See `docs/OASDIFF.md` for the evidence.

- **Level mapping:** `1 = INFO`, `2 = WARN`, `3 = ERR` in changelog JSON. The checks listing uses `info`, `warning` and `error`.
- **JSON fields:** the full list comes from `oasdiff schema` (`additionalProperties: false`). Only `level` is required.
- **Direction:** request vs. response is encoded in **separate rule IDs**, with different levels. For example,
  enum value removal is ERR in a request parameter and INFO in a response property.
- **ID collisions:** confirmed for same-rule findings on one operation. Fixed by keying oasdiff findings on the fingerprint.
