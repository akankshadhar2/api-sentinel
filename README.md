# API Sentinel

API Sentinel analyzes changes between two versions of an OpenAPI specification:

1. Detect semantic API changes.
2. Classify each one as `BREAKING`, `POTENTIALLY_BREAKING` or `NON_BREAKING`.
3. Explain the impact on existing clients.
4. Generate structured regression tests with an LLM, validate them, run them against V1 and V2 services, and report
   behavioral evidence of breaks (Workstream 2, [docs/TEST_GENERATION.md](docs/TEST_GENERATION.md)).
5. Coordinate steps 1–4 with an agent that retrieves verified past cases from a SQLite memory and feeds execution
   results back to the LLM (Workstream 3, [docs/AGENT_MEMORY.md](docs/AGENT_MEMORY.md)).

Workstream 1 (steps 1–3) is complete, including its final evaluation ([Final results](#final-results-workstream-1)).
This branch (`feature/agent-memory`) integrates all three workstreams: it merges Workstream 2's branch unchanged and
adds Workstream 3 (`src/api_sentinel/agent/`, `src/api_sentinel/memory/`, `demo/app.py`).

**Quick demo (offline, free):** `python demo/app.py users-email-removed` (see [Demo](#demo-workstream-3)).
**Workstream 3 research write-up:** [README_WS3.md](README_WS3.md).

> **Human annotation was intentionally omitted** (team decision). Accuracy is reported only on the 23-case synthetic
> benchmark, whose labels are provisional. Real API results are descriptive. Rule outputs, LLM outputs and oasdiff
> severity are never treated as ground truth.

## Status

Workstream 1 rows were checked on `feature/akanksha-change-analysis`, Workstream 2 rows on
`feature/sriya-test-generation`; both are merged unchanged into `feature/agent-memory`. `main` is still the initial
commit.

| Workflow step | Status | Where |
|---|---|---|
| Compare two OpenAPI specs (oasdiff 1.39.0, pinned) | **Implemented** | `src/api_sentinel/dataset/oasdiff_runner.py`, `preprocess.py`, `specs.py` |
| Normalize raw findings into semantic changes (shared-schema grouping, evidence resolution) | **Implemented** | `src/api_sentinel/dataset/normalize.py`, `evidence.py` |
| Real-world pilot dataset with provenance (6 APIs, 15 version pairs, 2,318 contract changes) | **Implemented** | `data/real/pilot/v0.1/`, `docs/PILOT_REPORT.md` |
| Annotation sample (150 representative + 30 targeted), guidelines and gold pipeline | **Implemented; annotation intentionally skipped** (gold-label evaluation therefore not run) | `annotations/pilot_v0.1/`, `docs/ANNOTATION_GUIDELINES.md` |
| Rule-based classifier (55 documented rules) | **Implemented** | `src/api_sentinel/analysis/rules.py`, `docs/CHANGE_ANALYSIS_RULES.md` |
| oasdiff severity reference baseline | **Implemented** | `src/api_sentinel/analysis/baselines.py` |
| LLM compatibility classifier and LLM impact reasoner (evidence-grounded, strictly validated JSON) | **Implemented.** Checked on 30 dev records and 7 fixtures with OpenAI `gpt-4.1-2025-04-14`; the impact prompt is frozen at `impact_reasoning/v3` (amendment A2). | `src/api_sentinel/analysis/predictors.py`, `llm_outputs.py`, `src/api_sentinel/prompts/` |
| Hybrid rules + LLM, no-evidence ablation | **Implemented**; not run against a live model (their planned evaluation needs human gold) | `analysis/predictors.py` |
| Experiment runner: reproduce, rescore, compare, inspect; design-weighted evaluation | **Implemented** | `src/api_sentinel/experiments/` |
| "Two specs in, report out" command, with a hand-off for test generation | **Implemented** (`analyze`); checked with Workstream 2's code on 5 benchmark pairs | `src/api_sentinel/analysis/analyze.py` |
| Final annotation-free evaluation (synthetic benchmark + real API pilot) | **Complete** | `results/final_annotation_free/annotation-free-eval-20261128T2000Z/` |
| Controlled benchmark: 23 V1/V2 FastAPI mock-service pairs, seeded changes, reference tests | **Implemented** (Workstream 2); labels provisional | `benchmark/v0.1/` |
| LLM regression-test generation, validation, V1/V2 execution, verdicts, test-quality metrics | **Implemented** (Workstream 2) | `src/api_sentinel/test_generation/`, `docs/TEST_GENERATION.md` |
| SQLite retrieval memory (reviewed changes, impacts, verified tests; leave-one-pair-out retrieval) | **Implemented** (Workstream 3); retrieval quality evaluated | `src/api_sentinel/memory/`, `results/agent/retrieval/` |
| Agent: tool orchestration, execution feedback (V1 only), memory on/off experiments, impact-memory experiment | **Implemented** (Workstream 3); live gpt-4.1 runs need an API key | `src/api_sentinel/agent/`, `experiments/configs/agent/`, `docs/AGENT_MEMORY.md` |
| Interface / demo | **Implemented:** end-to-end CLI demo (`demo/app.py`) plus the `analyze` command | `demo/` |

LLM providers: `openai`, `anthropic` and an offline `fake` provider for tests.

## Final results (Workstream 1)

Full write-up: [`results/final_annotation_free/annotation-free-eval-20261128T2000Z/FINAL_EXPERIMENT_SUMMARY.md`](results/final_annotation_free/annotation-free-eval-20261128T2000Z/FINAL_EXPERIMENT_SUMMARY.md). Model `gpt-4.1-2025-04-14`,
prompt `impact_reasoning/v3`, rules-v1; all frozen, commit `13319e1`.

**Synthetic benchmark** (23 cases, one seeded change each, provisional labels; end-to-end through oasdiff):

| Method | Accuracy [95% CI] | Macro-F1 [95% CI] | Coverage |
|---|---|---|---|
| rules-v1 | 0.913 [0.783, 1.0] | 0.944 [0.837, 1.0] | 0.957 |
| oasdiff severity | 0.783 [0.609, 0.957] | 0.719 [0.511, 0.903] | 1.0 |
| LLM impact v3 | 0.783 [0.609, 0.957] | 0.813 [0.603, 0.949] | 0.957 |
| LLM v3 with rules fallback | 0.826 [0.652, 0.957] | 0.832 [0.624, 0.963] | 1.0 |

No difference is statistically supported at n = 23 (exact McNemar, rules vs LLM p = 0.45). The LLM's main error
pattern: response-side BREAKING changes rated POTENTIALLY_BREAKING.

**Real API pilot** (6 APIs, 15 version pairs, 2,318 contract changes; **descriptive only, no gold labels**):
- Rules and oasdiff severity on all 2,318 changes: agreement 0.614 (κ 0.43).
- LLM v3 on the 210 sampled records: 203 accepted, 7 rejected by the validator, 0 refused or failed.
- Agreement with rules 0.739 (κ 0.56). Every LLM BREAKING output rests on direct specification evidence (12/12).
- The LLM is more cautious than the rules (NB→PB 47, B→PB 6, never the reverse). Agreement is not accuracy.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env     # add OPENAI_API_KEY (or ANTHROPIC_API_KEY) only for live LLM runs
python -m pytest -q      # 593 tests, fully offline, no API key needed (+4 opt-in live tests)
```

On Windows: activate with `.venv\Scripts\Activate.ps1`, set `$env:PYTHONUTF8 = "1"` (files are UTF-8), and keep LF
line endings (`git config core.autocrlf false` before checkout). Two `tests/test_dataset_sampling.py` tests compare
files byte for byte and fail on Windows only (CRLF output); everything else passes there.

## Demo (Workstream 3)

```bash
export PYTHONPATH=src PYTHONUTF8=1
python demo/app.py --list                                   # sample inputs (demo/sample_inputs.json)
python demo/app.py users-email-removed                      # offline: recorded run if present, else fake LLM
python demo/app.py users-email-removed --provider openai    # live gpt-4.1 (PAID, ~$0.01-0.05; OPENAI_API_KEY in .env)
python demo/app.py users-email-removed --provider openai --no-memory --no-feedback   # Workstream 2 alone
```

One spec pair goes through the whole system: Workstream 1's detected changes and impact assessment (committed
hand-off) → memory retrieval from other APIs → Workstream 2 test generation and validation → execution on the V1 and
V2 mock services → execution feedback → verdict. Output: `report.md`, `trace.json`, `changes.jsonl` and
`memory.sqlite` in `results/_scratch/demo/<pair>-<UTC>/`. Full tutorial, expected outputs, costs and troubleshooting:
[docs/AGENT_MEMORY.md](docs/AGENT_MEMORY.md).

```bash
# Workstream 3 experiments
python -m api_sentinel.agent retrieval-eval --k 3                                    # retrieval quality (free)
python -m api_sentinel.agent run experiments/configs/agent/offline.yaml              # plumbing check (free)
python -m api_sentinel.agent run experiments/configs/agent/gpt41_benchmark.yaml      # memory x feedback (PAID)
python -m api_sentinel.agent run experiments/configs/agent/gpt41_end_to_end.yaml     # WS1 -> WS2 -> WS3 (PAID)
python -m api_sentinel.agent impact-memory experiments/configs/agent/gpt41_impact_memory.yaml   # (PAID)
bash scripts/experiments/run_agent.sh                                                # all of them
```

Also required:
- **To rebuild the pilot dataset:** `oasdiff` 1.39.0, an authenticated `gh` CLI, and Node.js with `npx`.
- **To resolve evidence:** the git-ignored spec cache (`data/real/pilot/v0.1/specs/`).

## Common commands

```bash
export PYTHONPATH=src

# Analyze any two OpenAPI 3 specs (JSON or YAML): rules + oasdiff severity, offline and free
python -m api_sentinel.analysis analyze old.yaml new.yaml --out results/_scratch/analyze/my-pair
# ... plus the LLM impact reasoner (PAID: one request per contract change, capped by --max-llm-calls)
python -m api_sentinel.analysis analyze old.yaml new.yaml --llm impact --provider openai --model gpt-4.1-2025-04-14 \
    --prompt-version v3   # the frozen prompt (amendment A2) and the default; shown explicitly for clarity
# Output: report.md, results.jsonl, and changes.jsonl / impacts.jsonl / handoff.json for test generation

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

# Final annotation-free evaluation: see results/final_annotation_free/annotation-free-eval-20261128T2000Z/REPRODUCE.md
# (The gold-label path, build-gold + scripts/experiments/run_final_eval.sh, needs human labels and was not used.)
```

Each run writes `results/<run>/` containing `config.yaml`, `metadata.json`, `predictions.jsonl`, `metrics.json` and
`error_analysis.csv`. `metadata.json` holds full provenance: git commit, dataset hash, prompt fingerprint, model,
tokens and latency.

The `data/sample/v0.1/` dataset is **synthetic** smoke-test data; its numbers are not research results.

## Data splits

| Split | Records | Use |
|---|---|---|
| `data/analysis/pilot_v0.1/dev.jsonl` | 30 | Development and debugging only |
| `data/analysis/pilot_v0.1/eval_unlabeled.jsonl` | 180 | Held out for a gold evaluation that was not run. Used **unlabeled** in the final annotation-free evaluation, so the LLM has now seen these records. |

## Documentation

| Topic | Document |
|---|---|
| Change-analysis design and approaches | [docs/CHANGE_ANALYSIS.md](docs/CHANGE_ANALYSIS.md), [docs/CHANGE_ANALYSIS_RULES.md](docs/CHANGE_ANALYSIS_RULES.md) |
| Research questions, metrics, leakage controls | [docs/EXPERIMENT_METHODOLOGY.md](docs/EXPERIMENT_METHODOLOGY.md) |
| Frozen methodology and amendments (A1: impact prompt v2; A2: impact prompt v3) | [docs/METHODOLOGY_FREEZE.md](docs/METHODOLOGY_FREEZE.md) |
| Sampling and weighting | [docs/SAMPLING_METHODOLOGY.md](docs/SAMPLING_METHODOLOGY.md) |
| Dataset pilot and evidence quality | [docs/PILOT_REPORT.md](docs/PILOT_REPORT.md), [docs/EVIDENCE_REVIEW.md](docs/EVIDENCE_REVIEW.md), [docs/SEMANTIC_CHANGE_AUDIT.md](docs/SEMANTIC_CHANGE_AUDIT.md) |
| Annotation | [docs/ANNOTATION_GUIDELINES.md](docs/ANNOTATION_GUIDELINES.md) |
| Reproducibility, providers, CLI | [docs/reproducibility.md](docs/reproducibility.md) |
| Regression-test generation, benchmark, metrics (Workstream 2) | [docs/TEST_GENERATION.md](docs/TEST_GENERATION.md), [benchmark/v0.1/README.md](benchmark/v0.1/README.md) |
| Agent, retrieval memory, execution feedback, demo tutorial (Workstream 3) | [docs/AGENT_MEMORY.md](docs/AGENT_MEMORY.md) |
| Open research-quality items | [docs/RESEARCH_QUALITY_AUDIT.md](docs/RESEARCH_QUALITY_AUDIT.md) |
| oasdiff behavior, shared schemas (draft) | [docs/OASDIFF.md](docs/OASDIFF.md), [docs/SCHEMAS.md](docs/SCHEMAS.md) |
| Dataset source research | [docs/DATASET_RESEARCH.md](docs/DATASET_RESEARCH.md) |
| Dataset format | [data/README.md](data/README.md) |

## Repository layout

```
src/api_sentinel/dataset/       spec collection, oasdiff, normalization, evidence resolution, sampling
src/api_sentinel/analysis/      analysis records, rules, baselines, LLM predictors, output validation, gold pipeline
src/api_sentinel/experiments/   runner, providers (OpenAI/Anthropic/fake), metrics, survey statistics, compare, inspect
src/api_sentinel/test_generation/  LLM test generation, validation, V1/V2 execution, verdicts, metrics (Workstream 2)
src/api_sentinel/memory/        SQLite memory, features, retrieval, seeding, retrieval evaluation (Workstream 3)
src/api_sentinel/agent/         agent workflow, execution feedback, record/replay, experiments, CLI (Workstream 3)
benchmark/v0.1/                 controlled V1/V2 FastAPI mock services with seeded changes (Workstream 2)
demo/                           runnable end-to-end demo (app.py) and sample inputs (Workstream 3)
results/agent/                  Workstream 3 results (retrieval evaluation; LLM runs and cassettes when run)
src/api_sentinel/prompts/       versioned prompt templates (<template>/<version>.yaml; never edited once published)
src/api_sentinel/schemas/       shared data contracts (draft, under team review)
experiments/configs/            experiment configs (dev, offline, final evaluation)
data/                           sample (synthetic), real pilot dataset, analysis splits
annotations/pilot_v0.1/         annotation sample, assignments, sampling frame
results/                        experiment outputs (committed; results/_scratch is ignored)
results/final_annotation_free/  final WS1 evaluation package (summary, metrics, tables, figures, manifest)
scripts/                        dataset and experiment pipelines
docs/                           documentation
tests/                          unit and integration tests (offline)
```

## Team workstreams

| Workstream | Scope | Status |
|---|---|---|
| 1. API change analysis and LLM impact reasoning | Everything listed as implemented above, plus the final evaluation | **Complete** |
| 2. Regression-test generation and execution (Sriya) | Benchmark, LLM test generation, validation, V1/V2 execution, metrics | Implemented; merged here unchanged |
| 3. Retrieval memory, agent and execution feedback (Amitha) | SQLite memory, retrieval, agent workflow, execution feedback, memory on/off experiments, demo | Implemented; live gpt-4.1 runs pending an API key |
