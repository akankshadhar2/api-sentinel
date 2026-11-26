# API Sentinel

API Sentinel analyzes changes between two versions of an OpenAPI specification:

1. Detect semantic API changes.
2. Classify each one as `BREAKING`, `POTENTIALLY_BREAKING` or `NON_BREAKING`.
3. Explain the impact on existing clients.

4. Generate structured regression tests with an LLM, validate them, run them against V1 and V2 mock services, and
   report behavioral evidence of breaks (Workstream 2, [docs/TEST_GENERATION.md](docs/TEST_GENERATION.md)).

Retrieval memory and an end-to-end interface are planned but not implemented yet (see [Status](#status)).

> **No accuracy numbers exist yet.** Human gold labels for the evaluation sample have not been annotated. All current
> runs are development runs or pipeline checks. Rule outputs and oasdiff severity are never treated as ground truth.

## Status

Checked against the code and tests on `feature/akanksha-change-analysis`; `main` is still the initial commit.

| Workflow step | Status | Where |
|---|---|---|
| Compare two OpenAPI specs (oasdiff 1.39.0, pinned) | **Implemented** | `src/api_sentinel/dataset/oasdiff_runner.py`, `preprocess.py`, `specs.py` |
| Normalize raw findings into semantic changes (shared-schema grouping, evidence resolution) | **Implemented** | `src/api_sentinel/dataset/normalize.py`, `evidence.py` |
| Real-world pilot dataset with provenance (6 APIs, 15 version pairs, 2,318 contract changes) | **Implemented** | `data/real/pilot/v0.1/`, `docs/PILOT_REPORT.md` |
| Annotation sample (150 representative + 30 targeted), guidelines and gold pipeline | **Implemented; annotation not done** | `annotations/pilot_v0.1/`, `docs/ANNOTATION_GUIDELINES.md` |
| Rule-based classifier (55 documented rules) | **Implemented** | `src/api_sentinel/analysis/rules.py`, `docs/CHANGE_ANALYSIS_RULES.md` |
| oasdiff severity reference baseline | **Implemented** | `src/api_sentinel/analysis/baselines.py` |
| LLM compatibility classifier and LLM impact reasoner (evidence-grounded, strictly validated JSON) | **Implemented.** Checked on 4 dev records with OpenAI `gpt-4.1-2025-04-14`; the impact prompt is frozen at `impact_reasoning/v2`. | `src/api_sentinel/analysis/predictors.py`, `llm_outputs.py`, `src/api_sentinel/prompts/` |
| Hybrid rules + LLM, no-evidence ablation | **Implemented**; not run against a live model yet | `analysis/predictors.py` |
| Experiment runner: reproduce, rescore, compare, inspect; design-weighted evaluation | **Implemented** | `src/api_sentinel/experiments/` |
| "Two specs in, report out" command | **Missing.** The pieces work together in code, but there is no CLI. | — |
| Controlled benchmark: 23 V1/V2 FastAPI mock-service pairs, seeded changes, reference tests | **Implemented; labels need review** | `benchmark/v0.1/` |
| LLM regression-test generation, OpenAPI validation, V1/V2 execution (HTTPX/pytest), verdicts, test-quality metrics | **Implemented** (Workstream 2); no live gpt-4.1 run yet | `src/api_sentinel/test_generation/`, `docs/TEST_GENERATION.md` |
| Retrieval memory and agent orchestration | **Missing** (Workstream 3) | — |
| Interface / demo | **Missing** | — |

LLM providers: `openai`, `anthropic` and an offline `fake` provider for tests.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env     # add OPENAI_API_KEY (or ANTHROPIC_API_KEY) only for live LLM runs
python -m pytest -q      # 498 tests, fully offline, no API key needed
```

Also required:
- **To rebuild the pilot dataset:** `oasdiff` 1.39.0, an authenticated `gh` CLI, and Node.js with `npx`.
- **To resolve evidence:** the git-ignored spec cache (`data/real/pilot/v0.1/specs/`).

## Common commands

```bash
export PYTHONPATH=src

# Dataset integrity and annotation sample (offline)
python -m api_sentinel.dataset verify
python -m api_sentinel.dataset check-sample

# Offline development suite: all six approaches on 30 dev records, then a comparison
bash scripts/experiments/run_offline_dev.sh

# Real OpenAI run on a few dev records (paid), then review it
python -m api_sentinel.experiments run experiments/configs/change_analysis_llm_impact_dev_openai.yaml \
    --set model.name=gpt-4.1-2025-04-14 --set dataset.limit=4
python -m api_sentinel.experiments inspect results/change_analysis_dev_openai/<run>

# Reproduce or re-score a run; compare runs
python -m api_sentinel.experiments reproduce results/<run> --strict
python -m api_sentinel.experiments rescore results/<run>
python -m api_sentinel.experiments compare results/<run_a> results/<run_b>

# After annotation and adjudication only: build gold splits, then run the final evaluation
python -m api_sentinel.analysis build-gold      # refuses while any record is pending
bash scripts/experiments/run_final_eval.sh       # needs a clean, committed git tree
```

Each run writes `results/<run>/` containing `config.yaml`, `metadata.json`, `predictions.jsonl`, `metrics.json` and
`error_analysis.csv`. `metadata.json` holds full provenance: git commit, dataset hash, prompt fingerprint, model,
tokens and latency.

The `data/sample/v0.1/` dataset is **synthetic** smoke-test data; its numbers are not research results.

## Data splits

| Split | Records | Use |
|---|---|---|
| `data/analysis/pilot_v0.1/dev.jsonl` | 30 | Development and debugging only |
| `data/analysis/pilot_v0.1/eval_unlabeled.jsonl` | 180 | **Held out.** The runner refuses these records outside `experiment.stage: final_evaluation`. |

## Documentation

| Topic | Document |
|---|---|
| Change-analysis design and approaches | [docs/CHANGE_ANALYSIS.md](docs/CHANGE_ANALYSIS.md), [docs/CHANGE_ANALYSIS_RULES.md](docs/CHANGE_ANALYSIS_RULES.md) |
| Research questions, metrics, leakage controls | [docs/EXPERIMENT_METHODOLOGY.md](docs/EXPERIMENT_METHODOLOGY.md) |
| Frozen methodology and amendments (e.g. A1: impact prompt v2) | [docs/METHODOLOGY_FREEZE.md](docs/METHODOLOGY_FREEZE.md) |
| Sampling and weighting | [docs/SAMPLING_METHODOLOGY.md](docs/SAMPLING_METHODOLOGY.md) |
| Dataset pilot and evidence quality | [docs/PILOT_REPORT.md](docs/PILOT_REPORT.md), [docs/EVIDENCE_REVIEW.md](docs/EVIDENCE_REVIEW.md), [docs/SEMANTIC_CHANGE_AUDIT.md](docs/SEMANTIC_CHANGE_AUDIT.md) |
| Annotation | [docs/ANNOTATION_GUIDELINES.md](docs/ANNOTATION_GUIDELINES.md) |
| Reproducibility, providers, CLI | [docs/reproducibility.md](docs/reproducibility.md) |
| Open research-quality items | [docs/RESEARCH_QUALITY_AUDIT.md](docs/RESEARCH_QUALITY_AUDIT.md) |
| oasdiff behavior, shared schemas (draft) | [docs/OASDIFF.md](docs/OASDIFF.md), [docs/SCHEMAS.md](docs/SCHEMAS.md) |
| Dataset source research | [docs/DATASET_RESEARCH.md](docs/DATASET_RESEARCH.md) |
| Dataset format | [data/README.md](data/README.md) |
| Regression-test generation, benchmark, metrics (Workstream 2) | [docs/TEST_GENERATION.md](docs/TEST_GENERATION.md), [benchmark/v0.1/README.md](benchmark/v0.1/README.md) |

## Repository layout

```
src/api_sentinel/dataset/       spec collection, oasdiff, normalization, evidence resolution, sampling
src/api_sentinel/analysis/      analysis records, rules, baselines, LLM predictors, output validation, gold pipeline
src/api_sentinel/experiments/   runner, providers (OpenAI/Anthropic/fake), metrics, survey statistics, compare, inspect
src/api_sentinel/prompts/       versioned prompt templates (<template>/<version>.yaml; never edited once published)
src/api_sentinel/schemas/       shared data contracts (draft, under team review)
src/api_sentinel/test_generation/  LLM test generation, validation, V1/V2 execution, verdicts, metrics (Workstream 2)
benchmark/v0.1/                 controlled V1/V2 FastAPI mock services with seeded changes (Workstream 2)
experiments/configs/            experiment configs (dev, offline, final evaluation; test_generation/ for Workstream 2)
data/                           sample (synthetic), real pilot dataset, analysis splits
annotations/pilot_v0.1/         annotation sample, assignments, sampling frame
results/                        experiment outputs (committed; results/_scratch is ignored)
scripts/                        dataset and experiment pipelines
docs/                           documentation
tests/                          unit and integration tests (offline)
```

## Team workstreams

| Workstream | Scope | Status |
|---|---|---|
| 1. API change analysis and LLM impact reasoning | Everything listed as implemented above | In progress |
| 2. Regression-test generation and execution (Sriya) | Benchmark, LLM test generation, validation, V1/V2 execution, metrics | Implemented; live gpt-4.1 runs pending |
| 3. Retrieval memory and agent orchestration | Not started | — |
