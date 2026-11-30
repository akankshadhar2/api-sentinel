"""experiment.max_consecutive_errors: stopping, resetting, and saving partial results."""

import json

import pytest
import yaml

from api_sentinel.experiments import predictors
from api_sentinel.experiments.cli import main
from api_sentinel.experiments.config import ConfigError, resolve_config
from api_sentinel.experiments.llm import LLMError, LLMResponse
from api_sentinel.experiments.runner import (
    ExperimentError, ExperimentStopped, reproduce, rescore, run_experiment,
)
from conftest import base_config, fake_llm_config, read_jsonl

QUIET = lambda *_: None  # noqa: E731
N_EXAMPLES = 12  # sample/v0.1 test split


class ScriptedClient:
    """Plays back one outcome per request: ok | rate_limit | api_error | connection | bad_json | bad_label | refusal."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = 0

    def complete(self, system, user, schema):
        outcome = self.script[self.calls] if self.calls < len(self.script) else self.script[-1]
        self.calls += 1
        if outcome == "rate_limit":
            raise LLMError("RateLimitError after 2 retries: slow down", kind="rate_limit")
        if outcome == "api_error":
            raise LLMError("APIStatusError 529: overloaded", kind="api_error")
        if outcome == "connection":
            raise LLMError("APIConnectionError: reset", kind="connection_error")
        text, stop = {
            "ok": ('{"label": "BREAKING", "confidence": 0.9, "rationale": "r"}', "end_turn"),
            "bad_json": ("not json", "end_turn"),
            "bad_label": ('{"label": "MAYBE", "confidence": 0.5, "rationale": "r"}', "end_turn"),
            "refusal": ("", "refusal"),
        }[outcome]
        return LLMResponse(
            text=text, model="scripted", input_tokens=10, output_tokens=5, cache_read_input_tokens=0,
            cache_creation_input_tokens=0, latency_s=0.0, stop_reason=stop, fallback_used=False, request_id=None,
        )


def scripted(monkeypatch, script):
    client = ScriptedClient(script)
    monkeypatch.setattr(predictors, "make_client", lambda model_cfg, seed: client)
    return client


def llm_cfg(max_errors=5):
    cfg = fake_llm_config()
    cfg["experiment"]["max_consecutive_errors"] = max_errors
    return resolve_config(cfg)


def only_run_dir(project):
    (out,) = (project / "results").iterdir()
    return out


# --- config -----------------------------------------------------------------------------

def test_default_is_five():
    assert resolve_config(base_config())["experiment"]["max_consecutive_errors"] == 5


@pytest.mark.parametrize("bad", [0, -1, "5", 2.5, True])
def test_invalid_values_rejected(bad):
    cfg = base_config()
    cfg["experiment"]["max_consecutive_errors"] = bad
    with pytest.raises(ConfigError, match="max_consecutive_errors"):
        resolve_config(cfg)


def test_null_is_allowed():
    cfg = base_config()
    cfg["experiment"]["max_consecutive_errors"] = None
    assert resolve_config(cfg)["experiment"]["max_consecutive_errors"] is None


# --- stopping ---------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["rate_limit", "api_error", "connection", "bad_json", "bad_label", "refusal"])
def test_each_counted_error_kind_stops_the_run(project, monkeypatch, kind):
    client = scripted(monkeypatch, [kind])
    with pytest.raises(ExperimentStopped):
        run_experiment(llm_cfg(3), project, log=QUIET)
    assert client.calls == 3  # no requests after the threshold
    assert len(read_jsonl(only_run_dir(project) / "predictions.jsonl")) == 3


def test_stop_records_termination_and_is_not_completed(project, monkeypatch):
    scripted(monkeypatch, ["ok", "ok", "rate_limit", "bad_json", "api_error"])
    with pytest.raises(ExperimentStopped) as excinfo:
        run_experiment(llm_cfg(3), project, log=QUIET)

    out = only_run_dir(project)
    assert excinfo.value.out_dir == out
    meta = json.loads((out / "metadata.json").read_text())
    assert meta["status"] == "stopped"
    assert meta["metrics"] is None
    t = meta["termination"]
    assert t["reason"] == "max_consecutive_errors"
    assert t["max_consecutive_errors"] == 3
    assert t["examples_processed"] == 5 and t["examples_total"] == N_EXAMPLES
    assert [e["error_kind"] for e in t["consecutive_errors"]] == ["rate_limit", "invalid_response", "api_error"]
    assert t["stopped_after_change_id"] == read_jsonl(out / "predictions.jsonl")[-1]["change_id"]
    assert meta["timing"]["completed_at"] and meta["usage"]["n_examples"] == 5


# --- partial results --------------------------------------------------------------------

def test_partial_predictions_are_preserved(project, monkeypatch):
    scripted(monkeypatch, ["ok", "ok", "ok", "ok", "rate_limit"])
    with pytest.raises(ExperimentStopped):
        run_experiment(llm_cfg(2), project, log=QUIET)
    out = only_run_dir(project)
    rows = read_jsonl(out / "predictions.jsonl")
    assert len(rows) == 6
    assert [r["predicted_label"] for r in rows[:4]] == ["BREAKING"] * 4
    assert all(r["error"] is None and r["usage"]["input_tokens"] == 10 for r in rows[:4])
    assert [r["error_kind"] for r in rows[4:]] == ["rate_limit", "rate_limit"]
    assert (out / "config.yaml").is_file()


def test_stopped_run_cannot_pass_as_completed(project, monkeypatch):
    scripted(monkeypatch, ["api_error"])
    with pytest.raises(ExperimentStopped):
        run_experiment(llm_cfg(2), project, log=QUIET)
    out = only_run_dir(project)
    # No metrics files to mistake for results...
    assert not (out / "metrics.json").exists()
    assert not (out / "error_analysis.csv").exists()
    # ...and the tools that consume results refuse it, naming the reason.
    with pytest.raises(ExperimentError, match=r"status 'stopped'.*max_consecutive_errors"):
        rescore(out)
    with pytest.raises(ExperimentError, match="status 'stopped'"):
        reproduce(out, project, log=QUIET)


# --- resetting --------------------------------------------------------------------------

def test_valid_response_resets_the_counter(project, monkeypatch):
    # Two errors, then a success, repeated: never three in a row, so the run completes.
    scripted(monkeypatch, ["rate_limit", "bad_json", "ok"] * 4)
    out = run_experiment(llm_cfg(3), project, log=QUIET)
    meta = json.loads((out / "metadata.json").read_text())
    assert meta["status"] == "completed" and meta["termination"] is None
    assert len(read_jsonl(out / "predictions.jsonl")) == N_EXAMPLES
    assert (out / "metrics.json").is_file()


def test_errors_after_a_reset_count_from_zero(project, monkeypatch):
    scripted(monkeypatch, ["api_error", "api_error", "ok", "api_error", "api_error", "api_error"])
    with pytest.raises(ExperimentStopped) as excinfo:
        run_experiment(llm_cfg(3), project, log=QUIET)
    t = excinfo.value.termination
    assert t["examples_processed"] == 6
    assert len(t["consecutive_errors"]) == 3  # only the streak after the reset


def test_uncounted_errors_never_stop_a_run(project):
    # oasdiff baseline with no tool_severity anywhere: every row is an `unmapped_input`
    # data error, which is recorded but is not an API or model failure.
    split = project / "data" / "sample" / "v0.1" / "test.jsonl"
    rows = read_jsonl(split)
    for r in rows:
        r.pop("tool_severity")
    split.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    cfg = base_config()
    cfg["experiment"]["max_consecutive_errors"] = 2
    out = run_experiment(resolve_config(cfg), project, log=QUIET)
    preds = read_jsonl(out / "predictions.jsonl")
    assert json.loads((out / "metadata.json").read_text())["status"] == "completed"
    assert len(preds) == N_EXAMPLES and {p["error_kind"] for p in preds} == {"unmapped_input"}


def test_null_disables_the_stop(project, monkeypatch):
    scripted(monkeypatch, ["rate_limit"])
    out = run_experiment(llm_cfg(None), project, log=QUIET)
    meta = json.loads((out / "metadata.json").read_text())
    assert meta["status"] == "completed" and meta["metrics"]["n_abstained"] == N_EXAMPLES


# --- unchanged behaviour & CLI ----------------------------------------------------------

def test_successful_run_unchanged_apart_from_new_null_fields(project):
    out = run_experiment(resolve_config(base_config()), project, log=QUIET)
    meta = json.loads((out / "metadata.json").read_text())
    assert meta["status"] == "completed" and meta["termination"] is None
    assert all(p["error_kind"] is None for p in read_jsonl(out / "predictions.jsonl"))
    assert rescore(out)["match"]


def test_cli_exit_code_for_stopped_run(project, monkeypatch, capsys):
    monkeypatch.chdir(project)
    scripted(monkeypatch, ["rate_limit"])
    cfg_path = project / "cfg.yaml"
    cfg_path.write_text(yaml.safe_dump(fake_llm_config()))
    assert main(["run", str(cfg_path), "--set", "experiment.max_consecutive_errors=2"]) == 3
    err = capsys.readouterr().err
    assert "stopped after 2/12 examples" in err and "no metrics" in err
    assert main(["rescore", str(only_run_dir(project))]) == 1
