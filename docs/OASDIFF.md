# oasdiff: observed behaviour (Phase 0 spike)

Everything here was **observed** with oasdiff **1.39.0** (Homebrew, pinned) on 2026-11-19,
unless it is marked *inferred* or *from the docs*. The raw outputs are committed in
`tests/fixtures/oasdiff/1.39.0/`, and `tests/test_oasdiff_fixtures.py` asserts the facts below.

## Setup

```bash
HOMEBREW_NO_AUTO_UPDATE=1 brew install oasdiff && brew pin oasdiff
oasdiff --version                           # -> "oasdiff version 1.39.0"
bash tests/fixtures/oasdiff/regenerate.sh   # refuses to run on any other version
```

Docker alternative (*from the docs*, not exercised here): `docker run --rm -v "$PWD":/specs:ro -w /specs tufin/oasdiff:<tag> changelog base.yaml revision.yaml --format json`.
Leave out `-t` when capturing JSON.

## Commands used

| Command | Output (fixture) |
|---|---|
| `oasdiff changelog base.yaml revision.yaml --format json` | JSON array of changes: `<pair>.changelog.json` |
| `oasdiff schema` | JSON Schema of the change objects: `schema.json` |
| `oasdiff checks changelog --format json` | All 784 rules with metadata: `checks-changelog.json` |

`changelog` reports all levels (`breaking` drops INFO, which we need as the non-breaking class).
**The exit code is 0 even when ERR changes are found**, unless `--fail-on` is passed. A non-zero exit
therefore means a real failure, such as an unparsable spec.

## Change object fields (from `oasdiff schema`, confirmed by the fixtures)

| Field | Type | Seen in fixtures? | Notes |
|---|---|---|---|
| `level` | int | always | **The only required field** |
| `id` | str | always | Rule ID, e.g. `request-parameter-became-required` |
| `text` | str | always | Rendered message. Localized with `--lang`. |
| `operation` | str | always | HTTP method, upper case |
| `operationId` | str | always | |
| `path` | str | always | Path template |
| `section` | str | always `"paths"` | The spec area. **Not** the same as our `Location.section`. |
| `fingerprint` | str | always | 12 hex characters (see below) |
| `baseSource` / `revisionSource` | `{file, line, column, endLine?, endColumn?}` | yes | One or both. `file` is the path as given on the command line. Line numbers move whenever the spec is edited. |
| `comment` | str | no | Explains a lowered level (*from the docs*: allOf, readOnly or writeOnly) |
| `disclaimers` | str[] | no | |
| `sharedSchema` | `{name, properties[], count?, cyclic?}` | not in the Phase 0 fixtures; **yes in the pilot** | Emitted when one shared-schema change reaches the **same operation** through several paths: oasdiff then reports a single finding for that operation, appends "(shared schema: `X`, also at `…` and N more)" to `text`, and lists the paths. Observed on 21,041 of 78,534 Stripe findings and 16 of 616 DigitalOcean findings (pilot v0.1, see docs/PILOT_REPORT.md). Across *different* operations it still emits one finding each. |
| `attributes` | object | no | Only filled from OpenAPI `x-` extensions named with `--attributes`. **Not** the change's values. |

`additionalProperties: false`, so the field list above is exhaustive for 1.39.0.

## Severity levels: **1 = INFO, 2 = WARN, 3 = ERR**

- **Observed:** 1 and 3 in the fixtures. 2 came from forcing `request-parameter-became-required` to `warn`
  with `--severity-levels`. The text format confirms each number:
  `error`, `warning` and `info` labels match 3, 2 and 1.
- **The `checks` listing uses words instead:** `"error"` (359 rules), `"warning"` (23) and `"info"` (402).
  An adapter has to handle both encodings.
- *From the docs:* a reported level can be **lower** than the rule's default (allOf without
  `--flatten-allof`, readOnly or writeOnly), with a `comment`. For every rule in our fixtures, the observed
  level equaled the default.

## Request vs. response enum removal (pair `enum-value-removed`)

Removing the same value (`pending`) from a request parameter and from a response property:

| Rule | Level | Why (our reading) |
|---|---|---|
| `request-parameter-enum-value-removed` | **3 (ERR)** | Clients that send `pending` are now rejected |
| `response-property-enum-value-removed` | **1 (INFO)** | Clients simply stop receiving `pending` |

oasdiff encodes direction in **separate rule IDs**, and the level follows. The checks metadata for both
rules is `kind: values`, `actions: [remove]`, `effect: narrows`. Only `direction` (`request` vs `response`)
and the level differ.

## Rule IDs observed per fixture pair

| Pair | Rule ID(s) | Level |
|---|---|---|
| `endpoint-added` | `endpoint-added` | 1 |
| `endpoint-removed` | `api-path-removed-without-deprecation` | 3 |
| `param-optional-to-required` | `request-parameter-became-required` | 3 |
| `response-property-removed` | `response-optional-property-removed` ×2 | 1 |
| `enum-value-removed` | `request-parameter-enum-value-removed`, `response-property-enum-value-removed` ×2 | 3, 1 |

## The checks catalog (`checks-changelog.json`)

There are 784 rules with unique IDs, and each has machine-readable metadata. This makes it a good basis for
the taxonomy mapping (Phase 3):

| Field | Values (count) |
|---|---|
| `direction` | request 386, response 346, none 52 |
| `area` | schema 613, parameters 75, security 24, paths 22, responses 19, requestBody 13, headers 12, components 3, tags 2, info 1 |
| `kind` | constraints 340, structure 144, existence 84, type 73, values 55, lifecycle 44, requiredness 27, mutability 17 |
| `actions` | set 202, unset 195, add 150, remove 139, change 90, decrease 85, increase 82 |
| `effect` | narrows 307, widens 293, none 93, violation 34, incomparable 33, unknown 24 |

Other fields: `locations` (e.g. `paths.*.*.parameters.*.required:set`), `guards`, `generated` (180 rules) and `description`.

## Limitations that affect our design

1. **No structured values.** The output never contains the old or new value, the parameter name, the property
   path or the response status. Those appear **only inside `text`**, e.g.
   ``removed the optional property `items/tag` from the response with the `200` status``.
   `before`/`after` and the detailed `Location` fields have to come from our own spec lookups or from parsing
   `text`, and `text` changes with `--lang` and between oasdiff versions.
2. **The same rule can fire several times on one operation.** If two optional properties are removed from the
   same response, oasdiff gives two findings with the **same** `id`, `operation`, `path` and `section`.
   They differ only in `text`, `fingerprint` and source line. *(Observed in a scratch experiment, not a fixture.)*
3. **A shared schema fans out per operation.** Removing `Pet.tag` from `components` produced one finding for
   **each operation** that uses `Pet` (2 here). The property path is relative to each response (`items/tag`
   for an array response, `tag` for an object). No `sharedSchema` field was emitted in this two-operation fixture. The pilot showed it is emitted only for multiple paths within one operation (see the field table). Datasets need a policy
   on whether these count as one change or N.
4. **`section` is always `"paths"`** for operation-level changes, so it can't be used as our `Location.section`.
5. **Source line numbers are unstable.** An unrelated edit that shifted lines by 2 moved every
   `baseSource.line`. They must never be part of an ID.

## The fingerprint, and how it resolves the change-ID collision risk

*From the docs:* `fingerprint = SHA256("{id}:{operation}:{path}:{args}")[:12]`, where `args` are the values
the message is built from.

Observed:

| Test | Fingerprint |
|---|---|
| Re-running on the same files | identical (whole output byte-identical) |
| `--lang ru` (text fully translated) | **unchanged** |
| Unrelated edit to the base spec (lines shifted) | **unchanged** |
| Two same-rule findings on one operation (limitation 2) | **different** |

The fingerprint is the only **structured, language-independent** field that tells same-rule findings apart.
The proposed change-ID scheme in `docs/SCHEMAS.md` therefore includes it for oasdiff findings. Its stated
limits (*from the docs*): it changes when the base spec renames a path or property or reorders unnamed
`oneOf`/`anyOf` branches, and it may change in future oasdiff versions. The oasdiff version is pinned
per dataset version for that reason.

## Pilot v0.1 additions (observed on real specs)

- **`anyOf[subschema #N: Title]`** path segments: N is 1-based and refers to the side where the element exists. When the matched subschema differs between versions, oasdiff writes **`BASE -> REVISION`**, e.g. `anyOf[subschema #2: PlatformFee -> subschema #2: Application Fee]` (Stripe 2026-09 → 2026-10). The left part applies to the base, the right part to the revision.
- **`duplicate endpoint` failure:** oasdiff 1.39.0 refuses specs where two paths differ only in a path-parameter name (Xero Accounting: `/Accounts/{AccountID}/Attachments/{AttachmentID}` vs `…/{FileName}`). `--include-path-params` is required for that source (recorded in its provenance).
- **Scale:** a single monthly Stripe GA diff produced **78,534** findings, almost all fan-out of a few hundred component changes (oasdiff 8.7–15.1 s). The 14 MB GitHub spec takes about 3 s.
- **`api-version-changed`** is reported on every `info.version` bump, so version-only releases are not "no findings". The pilot excludes them as `metadata_only`.

