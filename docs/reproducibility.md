# Reproducing experiments

Each experiment run writes a self-contained directory under `results/`. That directory
holds everything needed to re-run the experiment, check its inputs, and re-derive its metrics.

## Quick start

```bash
# 1. Set up (Python 3.11+; tested with 3.11 and 3.13)
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. Offline run: no API key, no cost
python -m api_sentinel.experiments run experiments/configs/oasdiff_severity_baseline.yaml

# 3. Reproduce it from its results directory
python -m api_sentinel.experiments reproduce results/<experiment_id> --strict

# 4. Re-derive its metrics from the saved predictions (no model calls)
python -m api_sentinel.experiments rescore results/<experiment_id>
```

`sentinel-exp` is installed as a shortcut for `python -m api_sentinel.experiments`.

## LLM experiments

```bash
cp .env.example .env          # then set ANTHROPIC_API_KEY in .env (git-ignored)
python -m api_sentinel.experiments run experiments/configs/llm_only_classifier.yaml
```

This makes one paid API request per example. To check that the pipeline works without
cost, run `experiments/configs/llm_only_classifier_offline.yaml`. It uses a
deterministic fake provider and writes to the git-ignored `results/_scratch/`. Its
labels are not meaningful.

### OpenAI

Providers are `anthropic`, `openai` and `fake`. OpenAI uses the official SDK (`openai`, pinned in
`requirements.txt`) through Chat Completions with **strict** JSON-schema structured output. The same prompts, output
schemas and validation are used for every provider.

```bash
cp .env.example .env          # then set OPENAI_API_KEY in .env (git-ignored)
python -m api_sentinel.experiments run experiments/configs/change_analysis_llm_compat_dev_openai.yaml \
    --set model.name=<openai-model-id> --set dataset.limit=4
python -m api_sentinel.experiments inspect results/change_analysis_dev_openai/<run> \
    --usd-per-mtok-input <price> --usd-per-mtok-output <price>
```

How the OpenAI config fields map:

| Config field | OpenAI behavior |
|---|---|
| `model.name` | Must be set explicitly. The shipped configs carry a placeholder and refuse to run without it. Prefer a dated snapshot ID; `metadata.json` records the model that actually answered. |
| `model.effort` | Maps to `reasoning_effort`. Keep it `null` for models without reasoning support. |
| `model.temperature` | Sent only when non-null. |
| `model.max_tokens` | Maps to `max_completion_tokens`. This includes reasoning tokens. |
| `model.fallbacks` | Must be `null`. Server-side fallbacks are an Anthropic feature. |

**Recorded per prediction:** input, output, cached and reasoning tokens; latency; request ID; response model.

**Error handling:**
- Authentication, permission, unknown-model, invalid-request and `insufficient_quota` errors abort the run before more requests are sent.
- Rate limits, timeouts, connection errors, 5xx responses and context-length overflows are recorded per record, and count toward
  `max_consecutive_errors`.
- Refusals and truncated outputs become abstentions.

`OPENAI_API_KEY` is redacted from every results file.

Configs: `experiments/configs/change_analysis_llm_{compat,impact,hybrid,ablation}_dev_openai.yaml`.
`inspect` summarizes a run:
- validity and validation errors;
- whether evidence references are valid;
- the prediction next to the rule baseline (descriptive only);
- impact details;
- tokens, latency, and an approximate cost from the prices you pass. No prices are hard-coded.

Override any config value from the command line, for example for ablations or seed sweeps:

```bash
python -m api_sentinel.experiments run experiments/configs/llm_only_classifier.yaml \
    --set model.effort=low --set experiment.seed=21
```

Overrides are applied before the config is saved, so `config.yaml` in the results directory
always reflects exactly what ran.

## What each results directory contains

`results/<name>-<UTC timestamp>-<config hash prefix>/`

| File | Contents |
|---|---|
| `config.yaml` | The **resolved** config: your YAML plus every default and `--set` override. Re-running it reproduces the run even if code defaults change later. |
| `metadata.json` | Provenance (see below) and a summary of the headline metrics. |
| `predictions.jsonl` | One line per example: gold and predicted labels, confidence, rationale, error (if any), latency, token usage, the model that answered, and the raw model output. |
| `metrics.json` | Per-class and macro precision/recall/F1; binary P/R/F1 for `positive_label`; accuracy; a confusion matrix (with an abstain column); seeded bootstrap confidence intervals; and error rates by `change_type` and `direction`. |
| `error_analysis.csv` | One row per misclassified or abstained example, tagged `missed_breaking`, `false_breaking`, `severity_confusion` or `abstained`. |

### `metadata.json` fields

| Field | What it records |
|---|---|
| `experiment_id`, `name`, `description` | Identity of the run |
| `config_sha256` | Hash of every config field that affects results (`output` excluded) |
| `seed` | Seeds Python's `random`, the `dataset.limit` subsample, the bootstrap, and the fake provider |
| `dataset` | Name, version, split, path, **SHA-256 of the split file**, and the number of examples |
| `method` | Method type plus its fixed parameters (e.g. the oasdiff mapping or the LLM output schema) |
| `model` | Provider, requested model ID, `response_models` (the IDs the API actually reported), and all settings: `max_tokens`, `effort`, `temperature`, `fallbacks`, `max_retries`, `timeout_s` |
| `prompt` | Template name, version, path, **SHA-256**, and the full system and user template text |
| `git` | Commit hash, branch, `dirty` flag and the list of uncommitted files (`results/` is ignored) |
| `environment` | Python version, platform, and versions of `anthropic`, `pyyaml` and `api-sentinel` |
| `timing` | `started_at`, `completed_at` (UTC, ISO 8601), `duration_s` |
| `usage` | Total input, output and cache tokens; model calls; errors; fallback count; latency mean/p50/p95/max |
| `metrics` | Headline metrics (accuracy, macro-F1, binary P/R/F1, abstentions) |
| `status`, `error` | `running` → `completed`, `failed` (with the exception message), or `stopped` (see below) |
| `termination` | `null` unless the run stopped early: the reason, threshold, the consecutive errors (change ID, kind, message), examples processed out of total, and the last change ID |
| `reproduced_from`, `reproduction` | Present on reproductions: the original ID, metric deltas, and prediction agreement |

## Unlabeled (inference-only) runs

Set `dataset.labeled: false` for a split without gold labels, such as the change-analysis dev subset
(`docs/CHANGE_ANALYSIS.md`). Such a split must not contain any `gold_label`; the loader refuses it. The run writes all
five artifacts, but:
- `gold_label` and `correct` are null;
- `metrics.json` is `{"evaluated": false, ...}` with prediction counts only, and no accuracy, precision, recall or F1;
- `error_analysis.csv` has only its header.

Prediction rows also carry `details`, method-specific structured output such as the rule that fired, evidence
references, validation errors and prompt fingerprints. It is null for the original baselines.

## Development vs final evaluation (`experiment.stage`)

- **`development` (default).** A run refuses any record marked `split_role: eval_heldout`, so held-out records can't be used for
  exploration.
- **`final_evaluation`.** Requires labeled data, only held-out records, and a git repository with **no uncommitted
  changes**, so the recorded commit pins the exact code, rules and prompts.

## Design-weighted metrics (`evaluation.weights`)

`evaluation.weights: {field: design_weight, stratum_field: variance_stratum, population_field: variance_stratum_N, sample_field: variance_stratum_n}` adds design-weighted metrics to `metrics.json`, alongside the unchanged unweighted metrics:
- for accuracy, a linearized design-based variance with FPC and a t interval;
- for the other metrics, Rao–Wu bootstrap intervals;
- Kish n_eff and per-API results.

Weights and design sizes are validated before any prediction. Each prediction row stores its `sampling` weight, variance
stratum and N/n, so `rescore` reproduces the weighted metrics exactly. `compare` adds a weighted paired test for
weighted runs. Methods: `docs/METHODOLOGY_FREEZE.md` §5.
Use it only on the API-balanced representative set (`docs/SAMPLING_METHODOLOGY.md`).

## Comparing runs

```bash
python -m api_sentinel.experiments compare results/<run_a> results/<run_b> [--out cmp.md]
python -m api_sentinel.experiments inspect results/<run> [--usd-per-mtok-input X --usd-per-mtok-output Y]
```

`compare` refuses runs that differ in dataset SHA-256, split, record IDs, labeled flag, stage or weighting. It reports each run's
provenance (method and version, model, prompt SHA-256, commit, dirty flag), pairwise prediction agreement, and, for labeled runs,
an exact McNemar test. Suites: `scripts/experiments/run_offline_dev.sh` and `scripts/experiments/run_final_eval.sh`.

## Stopping after consecutive errors

A rate limit or outage shouldn't quietly turn a whole LLM run into abstentions. Set
`experiment.max_consecutive_errors` (**default 5**; `null` disables it) and the run stops
after that many consecutive failed examples.

- **Counted**, by `error_kind` in `predictions.jsonl`: `rate_limit`, `api_error`
  (an API status error left after the SDK's own retries), `connection_error`, `refusal`, and
  `invalid_response` (unparseable JSON, a label outside `method.labels`, or output cut off
  at `max_tokens`).
- **Not counted:** data problems such as `unmapped_input` (the oasdiff baseline found no
  `tool_severity`). These are recorded but never stop a run.
- **Reset:** the count returns to zero after any example that gets a valid label.

A stopped run:

- keeps `config.yaml`, `metadata.json` and every prediction made so far in `predictions.jsonl`;
- gets `status: "stopped"` and a `termination` record in `metadata.json`;
- **gets no `metrics.json` or `error_analysis.csv`**, so partial numbers can't be reported by
  mistake;
- is rejected by `reproduce` and `rescore`, which name the reason;
- makes `run` exit with code **3** (1 = error, 2 = `--strict` mismatch).

Fix the cause (wait out the rate limit, raise `model.max_tokens`, ...) and run the config
again. Stopped runs are not resumed.

## How `reproduce` works

1. It loads `config.yaml` from the results directory.
2. It checks the inputs against what the original run recorded:
   - **The dataset file's SHA-256 must match.** If not, it refuses to run.
   - **The prompt template's SHA-256 must match.** If not, it refuses to run.
   - If the git commit differs, it prints a warning and the exact `git checkout` to run.
   - If the original run was made with uncommitted changes, it prints a warning.

   Pass `--allow-mismatch` to run anyway. The mismatches are then recorded in the new metadata.
3. It runs the config as a new experiment, with `reproduced_from` set.
4. It compares the two runs: metric deltas, prediction agreement, and an `identical` flag.
   With `--strict`, the exit code is 2 unless the runs are identical.

For an exact code match, check out the recorded commit first:

```bash
git checkout <metadata.git.commit>
python -m api_sentinel.experiments reproduce results/<experiment_id>
```

## Rules that keep runs reproducible

- **Commit before running experiments you will report.** Use `--require-clean` to make the
  runner refuse to start with uncommitted changes. Results from a dirty tree record
  `git.dirty: true` and cannot be traced to exact code.
- **Never edit a published dataset version or prompt version.** Copy it to a new version
  (`data/<name>/v0.2/`, `prompts/<template>/v2.yaml`) and point the config at it.
  `reproduce` detects in-place edits by their hash.
- **Commit the results directories you report.** Only `results/_scratch/` is git-ignored.
- **Never put secrets in configs.** The loader rejects credential-like keys (`api_key`,
  `secret`, `token`, ...). API keys come only from the environment or `.env`. Before any
  results file is written, the values of `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN`
  and anything shaped like `sk-ant-…` are replaced with `[REDACTED]`.

## Reproduction limits

| What | Reproducible? | Why |
|---|---|---|
| Deterministic methods (e.g. `oasdiff_severity`) | **Exactly**: identical predictions and metrics | No randomness besides the recorded seed |
| Metrics from saved predictions | **Exactly**, via `rescore` | The bootstrap is seeded from `experiment.seed` |
| LLM predictions (`provider: anthropic`) | **Approximately** | The API has no seed, and current Claude models reject `temperature`/`top_p`, so repeated calls can differ. Report variability over repeated runs (different `--set experiment.seed=` values or plain re-runs) rather than a single run. |
| Model version | Recorded, not guaranteed | `response_models` records the ID the API reported. Retired models can no longer be called. |
| Refusal fallbacks | Recorded | With `fallbacks: default`, a refused request may be answered by a different model. Each prediction's `usage.fallback_used` and `metadata.usage.n_fallbacks` show when this happened. Set `model.fallbacks: null` to forbid it. |
| Latency | Not reproducible | It depends on network and API load. It is recorded for cost and latency reporting, not for comparing runs. |
| Token usage | Approximately | It varies with output length and adaptive thinking. |

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ModuleNotFoundError: api_sentinel` on macOS / Python 3.13 | The repo or venv is in an iCloud-synced folder. See [Running on macOS with iCloud](#running-on-macos-with-icloud-drive) below. Quick workaround: `PYTHONPATH=src .venv/bin/python -m api_sentinel.experiments ...` |
| `Could not create the Anthropic client` / `AuthenticationError` | Set `ANTHROPIC_API_KEY` in `.env`. |
| `model.temperature must be null` | Current Claude models reject sampling parameters. Vary `model.effort` instead. |
| Many `truncated (stop_reason=max_tokens)` errors | Raise `model.max_tokens`. Adaptive thinking uses part of the output budget. |
| `Inputs differ from the original run` | The dataset or prompt was edited. Restore it with `git checkout <commit> -- <file>`, or rerun with `--allow-mismatch` and report it. |
| A run crashed midway | `metadata.json` has `status: failed` and the error. `predictions.jsonl` keeps every example completed before the crash. |
| `stopped: ... consecutive errors` (exit code 3) | Read `metadata.json` → `termination.consecutive_errors` for the kind. `rate_limit`: wait, or lower concurrency or usage elsewhere. `invalid_response` truncated: raise `model.max_tokens`. Then run the config again. |

## Running on macOS with iCloud Drive

**Symptom:** `ModuleNotFoundError: No module named 'api_sentinel'` outside pytest, even after
`pip install -e .`. `python -v` prints `Skipping hidden .pth file`.

**Root cause (observed):**

- The repository lives in `~/Documents`, which iCloud Drive syncs ("Desktop & Documents"). `~/Documents`
  carries the attribute `com.apple.file-provider-domain-id: com.apple.CloudDocs.iCloudDriveFileProvider/…`.
- iCloud sets the macOS `hidden` flag on **every dot-named item and everything under it**: all 8,978 files in
  `.venv/`, plus `.pytest_cache/`, `.idea/`, `.gitignore` and `.env.example`. Files under `src/`, `tests/`,
  `data/` and `docs/` are not hidden.
- Python 3.13's `site` module skips hidden `.pth` files, so the editable-install `.pth` and virtualenv's
  `_virtualenv.pth` are ignored.
- Clearing the flag with `chflags nohidden` works only until iCloud reapplies it.

**Reliable ways to run, best first:**

1. **Keep the repo or the venv outside iCloud-synced folders.** For example, clone to `~/dev/api-sentinel`,
   or create the venv outside `~/Documents` (`python3.13 -m venv ~/venvs/api-sentinel`) and install into it.
   This removes the cause. iCloud syncing a `.git` directory and a venv is also slow and risky in itself.
2. **Without changing anything:** use the source tree directly.
   ```bash
   PYTHONPATH=src .venv/bin/python -m api_sentinel.experiments --help
   .venv/bin/python -m pytest          # already works: pyproject sets pythonpath = ["src", "tests"]
   ```
   The `sentinel-exp` console script will not work in this setup. Use `python -m api_sentinel.experiments`.

## Adding a new method

Implement a class with `predict(record) -> dict` and `describe() -> dict` in
`src/api_sentinel/experiments/predictors.py`, then add it to `REGISTRY`. The runner,
metrics, provenance and reproduction then work for it unchanged. See the module
docstring for the expected return fields.
