"""Experiment runner, impact-memory experiment, CLI and demo smoke tests (offline, fake or scripted LLM)."""

import json
import os
import subprocess
import sys

import pytest
import yaml
from ws3_helpers import REPO_ROOT, ROUND1, ROUND2, ScriptedLLM

from api_sentinel.agent.cli import main as cli_main
from api_sentinel.agent.experiment import load_config, resolve_config, run_experiment
from api_sentinel.agent.impact_memory import label_metrics, precedent_section, run_impact_memory
from api_sentinel.experiments.config import ConfigError

OFFLINE = REPO_ROOT / "experiments" / "configs" / "agent" / "offline.yaml"
CONFIGS = sorted((REPO_ROOT / "experiments" / "configs" / "agent").glob("*.yaml"))


def offline_cfg(tmp_path, **overrides):
    raw = yaml.safe_load(OFFLINE.read_text())
    raw["output"]["results_dir"] = str(tmp_path / "results")
    raw["benchmark"]["path"] = str(REPO_ROOT / "benchmark" / "v0.1")
    raw.update(overrides)
    return resolve_config(raw)


@pytest.mark.parametrize("path", CONFIGS, ids=lambda p: p.name)
def test_every_committed_config_resolves(path):
    cfg = load_config(path)
    assert cfg["experiment"]["name"]


def test_config_errors_are_reported():
    with pytest.raises(ConfigError):
        resolve_config({"experiment": {"name": "x"}})                       # no model
    with pytest.raises(ConfigError):
        resolve_config({"experiment": {"name": "x"}, "model": {"provider": "fake", "name": "f"}, "mode": "nope"})
    with pytest.raises(ConfigError):
        resolve_config({"experiment": {"name": "x"}, "model": {"provider": "fake", "name": "f"},
                        "conditions": [{"name": "a", "memory": True}]})
    with pytest.raises(ConfigError):
        resolve_config({"experiment": {"name": "x"}, "model": {"provider": "fake", "name": "f", "api_key": "s"}})
    with pytest.raises(ConfigError):
        resolve_config({"experiment": {"name": "x"}, "model": {"provider": "fake", "name": "f"},
                        "llm": {"replay_misses": "skip"}})


def test_scripted_run_writes_every_condition_and_shows_the_feedback_gain(tmp_path):
    cfg = offline_cfg(tmp_path, benchmark={"path": str(REPO_ROOT / "benchmark" / "v0.1"),
                                           "cases": ["users-email-removed"]},
                      generation={"max_attempts": 1})
    # baseline: ROUND1; feedback: ROUND1 then ROUND2; memory: ROUND1; memory_feedback: ROUND1 then ROUND2
    llm = ScriptedLLM([ROUND1, ROUND1, ROUND2, ROUND1, ROUND1, ROUND2])
    run_dir = run_experiment(cfg, root=REPO_ROOT, client=llm, log=lambda _m: None)
    for name in ("baseline", "feedback", "memory", "memory_feedback"):
        m = json.loads((run_dir / name / "metrics.json").read_text())
        assert m["regression_detection"]["recall"] == 1.0
        assert (run_dir / name / "changes.jsonl").is_file()
    base = json.loads((run_dir / "baseline" / "metrics.json").read_text())
    fb = json.loads((run_dir / "feedback" / "metrics.json").read_text())
    assert base["validity"]["inconclusive_rate"] > 0 and fb["validity"]["inconclusive_rate"] == 0
    assert fb["agent"]["tests_recovered_by_feedback"] == 1
    assert (run_dir / "memory" / "memory.sqlite").is_file()
    # memory is seeded with the whole benchmark even though only one case runs, so retrieval finds neighbors
    mem = json.loads((run_dir / "memory" / "metrics.json").read_text())["agent"]
    assert mem["memory_hit_rate"] == 1.0
    meta_mem = json.loads((run_dir / "metadata.json").read_text())["conditions"]["memory"]["memory"]
    assert meta_mem["seed"]["changes"] == 23
    md = (run_dir / "comparison.md").read_text()
    assert "McNemar" in md and "memory_feedback" in md
    meta = json.loads((run_dir / "metadata.json").read_text())
    assert meta["benchmark"]["n_tasks"] == 1 and meta["prompt"]["template"] == "test_generation/v1"

    from api_sentinel.agent.report import build_report
    out = build_report(run_dir)
    md = (out / "results.md").read_text(encoding="utf-8")
    assert "| Seeded regressions detected (TP / positives) | 1 / 1 | 1 / 1 | 1 / 1 | 1 / 1 |" in md
    # round 1 of every condition saw ROUND1 (1 regression, 1 compatible, 1 wrong about V1); round 2 only with feedback
    assert "| baseline | 1 | 3 | 1 | 1 | 0 | 1 | 0 | 0 | 2 (0.667) |" in md
    assert "| feedback | 2 | 3 | 1 | 2 | 0 | 0 | 0 | 0 | 3 (1.000) |" in md
    assert "| baseline | 2 |" not in md
    assert (out / "figure.svg").read_text().startswith("<svg") and (out / "per_change.csv").is_file()


def test_handoff_mode_evaluates_per_spec_pair(tmp_path):
    cfg = offline_cfg(tmp_path, mode="handoff",
                      handoff={"root": "results/final_annotation_free/annotation-free-eval-20261128T2000Z/runs/"
                                       "synthetic-e2e-analyze-v3-20261128T195708Z", "use_impacts": True},
                      benchmark={"path": "benchmark/v0.1", "cases": ["users-email-removed", "users-nickname-added"]},
                      conditions=[{"name": "baseline", "memory": False, "feedback": False}],
                      generation={"max_attempts": 1, "include_impact": True})
    run_dir = run_experiment(cfg, root=REPO_ROOT, client=ScriptedLLM([ROUND1, {"tests": []}]), log=lambda _m: None)
    rows = [json.loads(line) for line in (run_dir / "baseline" / "changes.jsonl").read_text().splitlines()]
    assert [r["change_id"] for r in rows] == ["users-email-removed", "users-nickname-added"]
    assert json.loads((run_dir / "baseline" / "metrics.json").read_text())["unit"] == "pair"
    assert rows[0]["seeded_regression"] is True and rows[1]["seeded_regression"] is False


def test_fake_offline_run_completes(tmp_path):
    cfg = offline_cfg(tmp_path, benchmark={"path": "benchmark/v0.1", "cases": ["items-delete-removed"]})
    run_dir = run_experiment(cfg, root=REPO_ROOT, log=lambda _m: None)
    assert "NOT results" in (run_dir / "comparison.md").read_text()


def test_impact_memory_with_fake_llm(tmp_path):
    cfg = offline_cfg(tmp_path, benchmark={"path": "benchmark/v0.1",
                                           "cases": ["users-email-removed", "users-nickname-added"]})
    run_dir = run_impact_memory(cfg, root=REPO_ROOT, log=lambda _m: None)
    m = json.loads((run_dir / "metrics.json").read_text())
    assert m["no_memory"]["n"] == m["memory"]["n"] == 2 and "mcnemar" in m
    rows = [json.loads(line) for line in (run_dir / "predictions.jsonl").read_text().splitlines()]
    for r in rows:
        assert all(p["change_id"].split("#")[0] != r["change_id"].split("#")[0] for p in r["precedents"])


def test_label_metrics_and_precedent_text():
    m = label_metrics(["BREAKING", "NON_BREAKING"], ["BREAKING", None])
    assert m["accuracy"] == 0.5 and m["coverage"] == 0.5
    assert precedent_section([]) == ""


def test_cli_retrieval_eval_and_memory_build(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    assert cli_main(["retrieval-eval", "--k", "3"]) == 0
    assert '"family"' in capsys.readouterr().out
    out = tmp_path / "m.sqlite"
    assert cli_main(["memory-build", str(out)]) == 0 and out.is_file()
    assert cli_main(["memory-stats", str(out)]) == 0
    assert cli_main(["memory-stats", str(tmp_path / "missing.sqlite")]) == 2


def test_demo_smoke(tmp_path):
    env = {**os.environ, "PYTHONUTF8": "1"}
    ok = subprocess.run([sys.executable, str(REPO_ROOT / "demo" / "app.py"), "users-email-removed",
                         "--provider", "fake", "--out", str(tmp_path)], capture_output=True, text=True, env=env,
                        cwd=REPO_ROOT, timeout=300)
    assert ok.returncode == 0, ok.stderr
    assert "Change analysis (Workstream 1)" in ok.stdout and "Memory hit" in ok.stdout
    assert "placeholder model" in ok.stdout
    (report,) = tmp_path.glob("users-email-removed-*/report.md")
    assert "Verdict" in report.read_text()
    bad = subprocess.run([sys.executable, str(REPO_ROOT / "demo" / "app.py"), "no-such-pair"],
                         capture_output=True, text=True, env=env, cwd=REPO_ROOT, timeout=120)
    assert bad.returncode == 2 and "unknown pair" in bad.stderr
    # default mode replays the committed gpt-4.1 recording: real tests, no API key, verdict checked against truth
    recorded = subprocess.run([sys.executable, str(REPO_ROOT / "demo" / "app.py"), "users-email-removed",
                               "--out", str(tmp_path / "recorded")], capture_output=True, text=True, env=env,
                              cwd=REPO_ROOT, timeout=300)
    assert recorded.returncode == 0, recorded.stderr
    assert "recorded gpt-4.1 responses" in recorded.stdout and "CONFIRMED_REGRESSION" in recorded.stdout
    assert "Assessment            correct" in recorded.stdout
    listing = subprocess.run([sys.executable, str(REPO_ROOT / "demo" / "app.py"), "--list"],
                             capture_output=True, text=True, env=env, cwd=REPO_ROOT, timeout=120)
    assert listing.returncode == 0 and "users-email-removed" in listing.stdout
