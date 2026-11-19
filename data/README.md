# Data

## Layout

```
data/<dataset_name>/<version>/<split>.jsonl
```

Experiment configs refer to a dataset by `name`, `version` and `split`. Each run records
the split file's SHA-256 in `metadata.json`. `reproduce` refuses to run if the file has
changed since, so **never edit a published version in place**. Copy it to a new version
directory (`v0.1` → `v0.2`) and update the configs instead.

## Record format

One JSON object per line: a normalized change record plus a gold label.

| Field | Required | Description |
|---|---|---|
| `change_id` | yes | Unique within the split |
| `gold_label` | yes | One of the config's `method.labels` (default `BREAKING`, `POTENTIALLY_BREAKING`, `NON_BREAKING`) |
| `pair_id` | no | Which old/new spec pair the change came from |
| `operation` | no | `{"method": ..., "path": ...}` |
| `location` | no | Where in the operation (`section`, `status`, `json_pointer`, ...) |
| `change_type`, `direction` | no | Normalized taxonomy; used for error breakdowns |
| `before`, `after` | no | The changed element in the old and new spec |
| `message` | no | Human-readable description from the diff tool |
| `tool_severity` | no | oasdiff's level (`ERR`/`WARN`/`INFO`); used **only** by the `oasdiff_severity` baseline and never shown to the LLM |
| `rule_id`, `source` | no | Which oasdiff check or custom rule produced it |

Only `operation`, `location`, `change_type`, `direction`, `before`, `after` and `message`
are included in LLM prompts (see `PROMPT_FIELDS` in `src/api_sentinel/experiments/prompts.py`).

## Datasets

### `sample/v0.1`: synthetic, for smoke tests and demos only

Twelve `test` and four `dev` records, hand-written to cover common change types in a toy pet-store
API. They are **not** collected from real APIs and must not be reported as research
results. Labels follow standard backward-compatibility rules for HTTP JSON APIs. A few
`tool_severity` values intentionally disagree with the gold label (for example, a new response enum
value is `INFO` in oasdiff but `POTENTIALLY_BREAKING` for clients with exhaustive
switches), so the baselines are not trivially perfect.

### Real datasets

To be added by the dataset owner, along with the source, collection and preprocessing steps,
and licensing for each.
