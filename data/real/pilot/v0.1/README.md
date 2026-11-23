# Real-world pilot dataset v0.1

Six API identities from six vendor families, with historical OpenAPI version pairs collected at pinned commits.
Results and limitations: `docs/PILOT_REPORT.md`. Labeling: `docs/ANNOTATION_GUIDELINES.md`.

**No gold labels yet.** `annotations/annotation_template.*` is the full unlabeled pool (2,318 contract-scope rows; it
includes review flags, so it is **not** annotator-facing). The annotation sample is in `annotations/pilot_v0.1/` at the repo root.

## Layout

| Path | Committed | Contents |
|---|---|---|
| `sources.yaml` | yes | Sources, selection rules, pinned tool versions, expected licenses |
| `selection.json` | yes | **Frozen** candidate versions: tag or month, commit SHA, git object SHA, commit date |
| `COLLECTION_LOG.csv` | yes | Every examined pair, `included` or `excluded` with a reason |
| `provenance/<pair_id>.json` | yes | Full provenance: revisions, URLs, SHA-256 checksums, preprocessing, validation, license evidence, oasdiff command and run |
| `raw_findings/<pair_id>.oasdiff.json.gz` | yes | **Verbatim** oasdiff stdout, gzip-compressed (deterministic). `provenance.oasdiff.raw_output_sha256` is the SHA-256 of the *uncompressed* bytes. |
| `raw_findings/<pair_id>.index.jsonl.gz` | yes | One row per raw finding: `raw_finding_id = <pair_id>#rNNNN` (its index in the oasdiff array), rule, level, operation, fingerprint |
| `candidate_changes/<pair_id>.jsonl.gz` | yes | Semantic candidate changes. Each maps to its raw finding IDs and affected operations, with evidence, grouping confidence and review flags. |
| `annotations/annotation_template.{jsonl,csv}` | yes | Contract-scope candidates with **empty** annotation fields (oasdiff severity hidden) |
| `oasdiff_checks.json` | yes | `oasdiff checks changelog --format json` from the pinned binary (used for direction and taxonomy) |
| `stats.json` | yes | Counts and distributions |
| `audit/` | yes | Semantic-change audit selection (`docs/SEMANTIC_CHANGE_AUDIT.md`): 57 records with **empty** audit columns |
| `specs/` | **no** (git-ignored, ≈136 MB) | Fetched specs, DigitalOcean source tarballs and extracted sources, bundled and converted files. Re-created by `collect`. |

## Reproduce

Requirements: the authenticated GitHub CLI (`gh auth login`), oasdiff **1.39.0**, Node.js with `npx` (for the pinned
`@redocly/cli@1.0.0-beta.104` and `swagger2openapi@7.0.8`), and Python with this repo's requirements.

```bash
bash scripts/dataset/run_pilot.sh            # collect + report from the frozen selection.json
# equivalent:
PYTHONPATH=src python -m api_sentinel.dataset collect --root data/real/pilot/v0.1
PYTHONPATH=src python -m api_sentinel.dataset report  --root data/real/pilot/v0.1
```

- **Reruns are idempotent.** Unchanged outputs are left untouched; differing outputs are refused (exit code 2) unless `--force`.
- **Fetches use commit SHAs**, so they are immutable. Cached specs are re-verified against their SHA-256 checksums.
- `PYTHONPATH=src python -m api_sentinel.dataset verify` re-checks every compressed output against the checksums in provenance (offline).
- `discover` re-queries GitHub and **would change `selection.json`** if new releases exist. Run it only to start a new dataset version.

## Reading the data

```python
import gzip, json
rows = [json.loads(l) for l in gzip.open("candidate_changes/<pair_id>.jsonl.gz", "rt")]
raw  = json.loads(gzip.decompress(open("raw_findings/<pair_id>.oasdiff.json.gz", "rb").read()))
# raw[int(rid.split("#r")[1])] is the original finding for raw_finding_id `rid`
```

**Licenses:** Stripe, GitHub, Twilio, Xero and Netlify specs are MIT; DigitalOcean is Apache-2.0. The evidence
(LICENSE path and blob SHA at the revision commit) is in each provenance manifest. Spec files are not
redistributed here; they are fetched from the original repositories.
