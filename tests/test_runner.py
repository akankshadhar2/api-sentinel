import csv
import json

import pytest
import yaml

from api_sentinel.experiments.cli import main
from api_sentinel.experiments.config import load_config, resolve_config
from api_sentinel.experiments.prompts import PROMPT_FIELDS, load_prompt
from api_sentinel.experiments.runner import ARTIFACTS, ExperimentError, reproduce, rescore, run_experiment
from conftest import base_config, fake_llm_config, read_jsonl

QUIET = lambda *_: None  # noqa: E731


def run(cfg: dict, project, **kw):
    return run_experiment(resolve_config(cfg), project, log=QUIET, **kw)


def test_writes_all_artifacts_with_required_metadata(project):
    out = run(fake_llm_config(), project)
    assert sorted(p.name for p in out.iterdir()) == sorted(ARTIFACTS)

    meta = json.loads((out / "metadata.json").read_text())
    assert meta["status"] == "completed"
    assert meta["experiment_id"] == out.name
    assert meta["seed"] == 7
    assert meta["dataset"]["version"] == "v0.1" and meta["dataset"]["split"] == "test"
    assert len(meta["dataset"]["sha256"]) == 64
    assert meta["model"]["provider"] == "fake"
    assert meta["model"]["response_models"] == ["fake/offline"]
    assert meta["model"]["settings"]["temperature"] is None
    assert meta["model"]["settings"]["effort"] == "medium"
    assert meta["prompt"]["template"] == "classify_breaking" and meta["prompt"]["version"] == "v1"
    assert len(meta["prompt"]["sha256"]) == 64 and "$change_json" in meta["prompt"]["user"]
    assert "commit" in meta["git"]  # None here: the fixture project is not a git repo
    assert meta["timing"]["started_at"] and meta["timing"]["completed_at"]
    assert meta["usage"]["tokens"]["input"] > 0 and meta["usage"]["latency_s"]["p95"] >= 0
    assert set(meta["metrics"]) >= {"accuracy", "macro_f1", "binary_f1"}

    saved_cfg = load_config(out / "config.yaml")
    assert saved_cfg == resolve_config(fake_llm_config())


def test_predictions_and_error_analysis_are_consistent(project):
    out = run(base_config(), project)
    preds = read_jsonl(out / "predictions.jsonl")
    assert len(preds) == 12
    wrong = [p for p in preds if not p["correct"]]
    with open(out / "error_analysis.csv") as fh:
        rows = list(csv.DictReader(fh))
    assert {r["change_id"] for r in rows} == {p["change_id"] for p in wrong}
    metrics = json.loads((out / "metrics.json").read_text())
    assert metrics["n"] == 12
    assert metrics["accuracy"] == pytest.approx(1 - len(wrong) / 12)
    assert "by_change_type" in metrics["breakdown"]


@pytest.mark.parametrize("cfg_factory", [base_config, fake_llm_config])
def test_reproduce_is_identical_for_deterministic_methods(project, cfg_factory):
    orig = run(cfg_factory(), project)
    new, cmp = reproduce(orig, project, log=QUIET)
    assert new != orig
    assert cmp["identical"], cmp
    assert cmp["prediction_agreement"] == 1.0
    meta = json.loads((new / "metadata.json").read_text())
    assert meta["reproduced_from"] == orig.name
    assert meta["reproduction"]["identical"] is True


def test_reproduce_refuses_changed_dataset(project):
    orig = run(base_config(), project)
    split = project / "data" / "sample" / "v0.1" / "test.jsonl"
    split.write_text(split.read_text().replace('"gold_label": "NON_BREAKING"', '"gold_label": "BREAKING"', 1))
    with pytest.raises(ExperimentError, match="dataset changed"):
        reproduce(orig, project, log=QUIET)
    _, cmp = reproduce(orig, project, allow_mismatch=True, log=QUIET)
    assert cmp["input_mismatches"]


def test_reproduce_refuses_edited_prompt(project):
    orig = run(fake_llm_config(), project)
    meta_path = orig / "metadata.json"
    meta = json.loads(meta_path.read_text())
    meta["prompt"]["sha256"] = "0" * 64  # simulate the template being edited since the run
    meta_path.write_text(json.dumps(meta))
    with pytest.raises(ExperimentError, match="prompt classify_breaking/v1 was edited"):
        reproduce(orig, project, log=QUIET)


def test_rescore_detects_tampering(project):
    out = run(base_config(), project)
    assert rescore(out)["match"]
    metrics = json.loads((out / "metrics.json").read_text())
    metrics["accuracy"] = 0.99
    (out / "metrics.json").write_text(json.dumps(metrics))
    assert not rescore(out)["match"]


def test_limit_subsample_is_seeded(project):
    def ids(seed):
        cfg = base_config(experiment={"name": "x", "seed": seed})
        cfg["dataset"]["limit"] = 5
        return [p["change_id"] for p in read_jsonl(run(cfg, project) / "predictions.jsonl")]
    assert ids(1) == ids(1)
    assert ids(1) != ids(2)
    assert len(ids(1)) == 5


def test_unique_ids_for_back_to_back_runs(project):
    a, b = run(base_config(), project), run(base_config(), project)
    assert a != b


def test_secrets_never_written(project, monkeypatch):
    secret = "sk-ant-api03-THIS-IS-A-TEST-SECRET-123456"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    split = project / "data" / "sample" / "v0.1" / "test.jsonl"
    rows = read_jsonl(split)
    rows[0]["message"] = f"leaked {secret}"  # a secret reaching the prompt/output path
    split.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    out = run(fake_llm_config(), project)
    for artifact in ARTIFACTS:
        assert secret not in (out / artifact).read_text(), artifact


def test_dotenv_loaded_but_not_recorded(project, monkeypatch):
    # setenv-then-delenv makes monkeypatch remove whatever load_dotenv sets, at teardown.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    (project / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-from-dotenv-abcdefgh\n")
    out = run(base_config(), project)
    for artifact in ARTIFACTS:
        assert "sk-ant-from-dotenv" not in (out / artifact).read_text()


def test_prompt_never_contains_gold_label_or_tool_severity():
    prompt = load_prompt("classify_breaking", "v1")
    record = {
        "change_id": "x", "gold_label": "SECRET_GOLD", "tool_severity": "SECRET_SEV",
        "change_type": "endpoint_removed", "message": "m",
    }
    system, user = prompt.render(record, ["A", "B"])
    assert "SECRET_GOLD" not in system + user and "SECRET_SEV" not in system + user
    assert "endpoint_removed" in user
    assert "gold_label" not in PROMPT_FIELDS and "tool_severity" not in PROMPT_FIELDS


def test_failed_run_is_recorded(project, monkeypatch):
    from api_sentinel.experiments import predictors

    def boom(self, record):
        raise RuntimeError("simulated crash")

    monkeypatch.setattr(predictors.OasdiffSeverityBaseline, "predict", boom)
    with pytest.raises(ExperimentError, match="simulated crash"):
        run(base_config(), project)
    (out,) = (project / "results").iterdir()
    meta = json.loads((out / "metadata.json").read_text())
    assert meta["status"] == "failed" and "simulated crash" in meta["error"]
    assert meta["timing"]["completed_at"]


def test_cli_run_and_reproduce(project, monkeypatch, capsys):
    monkeypatch.chdir(project)
    cfg_path = project / "cfg.yaml"
    cfg_path.write_text(yaml.safe_dump(base_config()))
    assert main(["run", str(cfg_path), "--set", "experiment.seed=3"]) == 0
    (out,) = (project / "results").iterdir()
    assert load_config(out / "config.yaml")["experiment"]["seed"] == 3
    assert main(["reproduce", str(out), "--strict"]) == 0
    assert main(["rescore", str(out)]) == 0
    assert "IDENTICAL" in capsys.readouterr().out


def test_cli_reports_config_errors(project, capsys):
    cfg_path = project / "cfg.yaml"
    cfg_path.write_text(yaml.safe_dump(base_config()))
    assert main(["run", str(cfg_path), "--set", "model.api_key=x"]) == 1
    assert "credential-like" in capsys.readouterr().err


def test_missing_credentials_create_no_results_dir(project, monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE",
                "ANTHROPIC_IDENTITY_TOKEN", "ANTHROPIC_IDENTITY_TOKEN_FILE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(project / "no-config"))
    cfg = fake_llm_config()
    cfg["model"]["provider"] = "anthropic"
    with pytest.raises(ExperimentError, match="No Anthropic credentials"):
        run(cfg, project)
    assert not (project / "results").exists()


def test_secret_in_free_text_config_field_is_redacted(project, monkeypatch):
    secret = "sk-ant-api03-PASTED-INTO-DESCRIPTION-999"
    cfg = base_config()
    cfg["experiment"]["description"] = f"oops {secret}"
    out = run(cfg, project)
    for artifact in ARTIFACTS:
        assert secret not in (out / artifact).read_text(), artifact


@pytest.mark.parametrize("n,q,expected", [(10, 0.5, 5), (12, 0.5, 6), (20, 0.95, 19), (1, 0.95, 1), (3, 0.5, 2)])
def test_latency_percentile_is_nearest_rank(n, q, expected):
    from api_sentinel.experiments.runner import _percentile
    assert _percentile([float(i) for i in range(1, n + 1)], q) == expected


def test_git_dirty_file_names_are_not_truncated(tmp_path):
    import subprocess
    from api_sentinel.experiments.provenance import git_info
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".hidden").write_text("a")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"], cwd=tmp_path, check=True)
    (tmp_path / ".hidden").write_text("b")  # " M .hidden": the leading space must survive parsing
    assert git_info(tmp_path)["dirty_files"] == [".hidden"]
