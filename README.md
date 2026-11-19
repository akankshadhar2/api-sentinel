# API Sentinel

API Sentinel analyzes changes between two versions of an OpenAPI specification. It finds
potentially breaking changes, explains how they affect existing clients, and (planned)
generates regression tests.

## Status

| Component | State |
|---|---|
| Experiment framework: reproducible runs, metrics, error analysis | Implemented (`src/api_sentinel/experiments/`) |
| oasdiff-severity reference baseline | Implemented |
| LLM-only classification baseline (Claude) | Implemented |
| oasdiff runner, custom rules, change normalization | Planned |
| Structured-rules (diff-only) baseline, LLM impact reasoning | Planned |
| Regression-test generation, demo | Planned |

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # add ANTHROPIC_API_KEY only if you run LLM experiments
pytest                 # offline; no API key needed
```

## Running experiments

```bash
python -m api_sentinel.experiments run experiments/configs/oasdiff_severity_baseline.yaml
python -m api_sentinel.experiments reproduce results/<experiment_id> --strict
python -m api_sentinel.experiments rescore results/<experiment_id>
```

The bundled `sample` dataset (`data/sample/v0.1/`) is **synthetic**, hand-written test data
for smoke tests and demos. Its numbers are not research results.

Each run writes `results/<experiment_id>/` containing `config.yaml`, `metadata.json`,
`predictions.jsonl`, `metrics.json` and `error_analysis.csv`.
See [docs/reproducibility.md](docs/reproducibility.md) for what is recorded, how
reproduction works, and its limits. See [data/README.md](data/README.md) for the
dataset format.

## Repository layout

```
src/api_sentinel/experiments/   experiment runner, metrics, provenance, CLI
src/api_sentinel/prompts/       versioned prompt templates (<template>/<version>.yaml)
experiments/configs/            experiment configs
data/                           labeled datasets (<name>/<version>/<split>.jsonl)
results/                        experiment outputs (committed; results/_scratch is ignored)
docs/                           documentation
tests/                          unit and integration tests
```
