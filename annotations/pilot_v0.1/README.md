# Annotation sample: real-pilot v0.1

**No gold labels exist yet.** Every annotation field is empty. The sample was drawn by `src/api_sentinel/dataset/sampling.py` from
the 2,318 contract-scope candidates in `data/real/pilot/v0.1/candidate_changes/`. Design and counts:
`docs/PILOT_REPORT.md` §12. Labeling rules: `docs/ANNOTATION_GUIDELINES.md`.

| File | Audience | Contents |
|---|---|---|
| `assignments/annotator_A.{jsonl,csv}`, `assignments/annotator_B.{jsonl,csv}` | **Annotators** | 105 rows each: 30 shared + 75 own, shuffled. Overlap rows are not marked. |
| `calibration.jsonl` | **Annotators** | 10 practice rows from outside the sample; never gold |
| `representative.jsonl` | Owner / annotator-safe | The 150 **API-balanced** stratified records (annotator view, blank labels; see `docs/SAMPLING_METHODOLOGY.md`) |
| `targeted_review.jsonl` | Owner / annotator-safe | The 30 purposive difficult or uncertain records (annotator view, blank labels) |
| `combined_annotation.csv` | **Owner only** | All 180 rows plus a `sample_set` column. Do not give it to annotators. |
| `adjudication_template.csv` | Adjudicator | The 30 double-annotated rows: columns for both annotators' labels and the adjudicated label |
| `sampling_frame.jsonl` | **Owner only (hidden)** | All 2,318 eligible records: stratum, inclusion probability, design weight, oasdiff severity, review flags, sample set, assignment |
| `sampling_manifest.json` | Owner | Seed, full config, sampler code SHA-256, input file checksums, allocations, counts, double-annotation IDs |
| `sampling_config.yaml` | Owner | Seed and quotas (also configures the audit) |
| `resolved_evidence.jsonl` | Owner | Evidence resolved against both specs for the 190 annotator-facing records (`docs/EVIDENCE_REVIEW.md`). It is merged into the annotator files as `evidence.resolved`. |

`annotator_A` and `annotator_B` are placeholders. Record which person is which outside these files.

Reproduce (offline):

```bash
bash scripts/dataset/prepare_annotation.sh
# or step by step:
PYTHONPATH=src .venv/bin/python -m api_sentinel.dataset sample        --root data/real/pilot/v0.1
PYTHONPATH=src .venv/bin/python -m api_sentinel.dataset evidence      --root data/real/pilot/v0.1   # needs the spec cache
PYTHONPATH=src .venv/bin/python -m api_sentinel.dataset check-sample
```

The same pilot data, config and seed give byte-identical files. The test suite checks the committed files against a fresh run.
A changed config or sampler code is refused (exit 2) unless `--force` is passed. Re-drawing after annotation has started would
invalidate the assignments, so don't.
