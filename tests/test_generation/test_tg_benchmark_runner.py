import json
import shutil

import pytest
from tg_helpers import BENCHMARK, REPO_ROOT, ScriptedClient, llm_test

from api_sentinel.test_generation import TestOutcome
from api_sentinel.test_generation.benchmark import check_specs, load_benchmark
from api_sentinel.test_generation.evaluation import compute_metrics
from api_sentinel.test_generation.pipeline import verify_on_case
from api_sentinel.test_generation.runner import resolve_config, run_benchmark
from api_sentinel.test_generation.validator import validate

CASES = load_benchmark(BENCHMARK)
REFERENCE = [(c, r) for c in CASES for r in c.reference_tests()]


def test_benchmark_shape():
    assert len(CASES) >= 20
    seeded = [ch.seeded_regression for c in CASES for ch in c.changes]
    assert sum(seeded) >= 10 and len(seeded) - sum(seeded) >= 5
    for c in CASES:
        assert c.reference_tests(), c.case_id


def test_committed_specs_match_implementations():
    assert check_specs(CASES) == []


@pytest.mark.parametrize("case, ref", REFERENCE, ids=[r.test.test_id for _, r in REFERENCE])
def test_reference_test_validates_and_gives_expected_outcome(case, ref):
    report = validate(ref.test, case.load_spec("v1"), case.change(ref.test.change_id).record)
    assert report.valid, report.errors
    assert verify_on_case(ref.test, case).outcome is ref.expected_outcome


def test_every_seeded_regression_has_a_detecting_reference_test():
    for c in CASES:
        for ch in c.changes:
            outcomes = {r.expected_outcome for r in c.reference_tests() if r.test.change_id == ch.record.change_id}
            assert (TestOutcome.CONFIRMED_REGRESSION in outcomes) == ch.seeded_regression, ch.record.change_id


@pytest.fixture
def project(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname='tmp'\n")
    shutil.copytree(BENCHMARK, tmp_path / "benchmark" / "v0.1",
                    ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path


def test_reference_run_writes_results(project):
    cfg = resolve_config({"experiment": {"name": "ref"}, "method": {"type": "reference"},
                          "output": {"results_dir": "out"}})
    run_dir = run_benchmark(cfg, root=project, log=lambda _: None)
    for name in ("config.yaml", "metadata.json", "changes.jsonl", "metrics.json", "error_analysis.csv"):
        assert (run_dir / name).is_file(), name
    m = json.loads((run_dir / "metrics.json").read_text())
    assert m["regression_detection"]["recall"] == 1.0 and m["regression_detection"]["fp"] == 0
    meta = json.loads((run_dir / "metadata.json").read_text())
    assert meta["benchmark"]["n_changes"] == len(CASES)


def test_llm_run_with_scripted_client(project):
    cfg = resolve_config({"experiment": {"name": "llm"}, "method": {"type": "llm"},
                          "model": {"provider": "fake", "name": "x"},
                          "benchmark": {"cases": ["users-email-removed", "users-nickname-added"]},
                          "generation": {"min_tests": 1, "max_attempts": 1},
                          "output": {"results_dir": "out"}})
    nickname_test = llm_test(assertions=[{"kind": "status_equals", "value_json": "200", "values": None,
                                          "pointer": None, "type": None, "name": None, "contract": True}],
                             predicted_v2={"outcome": "pass", "failing_assertions": [], "explanation": "x"})
    client = ScriptedClient([{"tests": [llm_test()]}, {"tests": [nickname_test]}])
    run_dir = run_benchmark(cfg, root=project, client=client, log=lambda _: None)
    m = json.loads((run_dir / "metrics.json").read_text())
    assert m["regression_detection"]["tp"] == 1 and m["regression_detection"]["tn"] == 1
    assert m["validity"]["first_attempt_valid_rate"] == 1.0 and m["cost"]["llm_calls"] == 2


def test_config_validation():
    from api_sentinel.experiments.config import ConfigError

    with pytest.raises(ConfigError):
        resolve_config({"experiment": {"name": "x"}, "method": {"type": "llm"}})
    with pytest.raises(ConfigError):
        resolve_config({"experiment": {"name": "x"}, "method": {"type": "reference"}, "api_key": "s"})
    with pytest.raises(ValueError):
        resolve_config({"experiment": {"name": "x"}, "model": {"provider": "fake", "name": "f"},
                        "generation": {"bogus": 1}})


def _row(seeded, outcomes, category="compatibility"):
    return {"case_id": "c", "change_id": f"c#{id(outcomes)}", "change_type": "x", "gold_label": "BREAKING",
            "seeded_regression": seeded, "generation": None,
            "verdicts": [{"outcome": o, "test": {"category": category,
                                                 "predicted_v2": {"outcome": "fail"}}} for o in outcomes]}


def test_metrics_confusion_and_rates():
    rows = [_row(True, ["CONFIRMED_REGRESSION", "COMPATIBLE"]),   # TP
            _row(True, ["INCONCLUSIVE", "INVALID_TEST"]),          # FN (no conclusive evidence)
            _row(False, ["CONFIRMED_REGRESSION"]),                 # FP
            _row(False, ["BEHAVIOR_CHANGED", "COMPATIBLE"])]       # TN
    m = compute_metrics(rows)
    rd = m["regression_detection"]
    assert (rd["tp"], rd["fn"], rd["fp"], rd["tn"]) == (1, 1, 1, 1)
    assert rd["recall"] == 0.5 and rd["precision"] == 0.5 and rd["false_positive_tests"] == 1
    assert m["validity"]["valid_rate"] == round(6 / 7, 4)
    assert m["coverage"]["change_coverage"] == 0.75
    # predicted "fail": correct for regression + behavior change, wrong for the two COMPATIBLE results
    assert m["prediction"]["v2_outcome_accuracy"] == 0.6


@pytest.mark.parametrize("path", sorted((REPO_ROOT / "experiments" / "configs" / "test_generation").glob("*.yaml")),
                         ids=lambda p: p.name)
def test_shipped_test_generation_configs_are_valid(path):
    from api_sentinel.test_generation.runner import load_config

    load_config(path)
