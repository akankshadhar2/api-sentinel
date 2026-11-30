import pytest
import yaml

from api_sentinel.experiments.config import (
    ConfigError, apply_overrides, config_hash, dump_config, load_config, resolve_config,
)
from conftest import REPO_ROOT, base_config, fake_llm_config


def test_defaults_are_filled_in():
    cfg = resolve_config(base_config())
    assert cfg["method"]["labels"] == ["BREAKING", "POTENTIALLY_BREAKING", "NON_BREAKING"]
    assert cfg["output"]["results_dir"] == "results"
    assert cfg["model"] is None


def test_model_defaults_are_explicit():
    cfg = resolve_config(fake_llm_config())
    assert cfg["model"]["effort"] == "medium"
    assert cfg["model"]["temperature"] is None
    assert cfg["model"]["max_tokens"] == 4096


@pytest.mark.parametrize("key", ["api_key", "ANTHROPIC_API_KEY", "secret", "auth_token", "password"])
def test_credential_keys_rejected(key):
    cfg = fake_llm_config()
    cfg["model"][key] = "whatever"
    with pytest.raises(ConfigError, match="credential-like"):
        resolve_config(cfg)


def test_max_tokens_is_not_mistaken_for_a_secret():
    cfg = fake_llm_config()
    cfg["model"]["max_tokens"] = 100
    assert resolve_config(cfg)["model"]["max_tokens"] == 100


def test_temperature_rejected_for_anthropic():
    cfg = fake_llm_config()
    cfg["model"].update(provider="anthropic", temperature=0.0)
    with pytest.raises(ConfigError, match="temperature"):
        resolve_config(cfg)


def test_missing_required_fields():
    cfg = base_config()
    del cfg["dataset"]["split"]
    with pytest.raises(ConfigError, match="dataset.split"):
        resolve_config(cfg)


def test_seed_must_be_int():
    cfg = base_config()
    cfg["experiment"]["seed"] = "7"
    with pytest.raises(ConfigError, match="seed"):
        resolve_config(cfg)


def test_overrides_parse_yaml_values():
    cfg = apply_overrides(fake_llm_config(), ["model.effort=low", "experiment.seed=99", "dataset.limit=null"])
    assert cfg["model"]["effort"] == "low"
    assert cfg["experiment"]["seed"] == 99
    assert cfg["dataset"]["limit"] is None


def test_hash_ignores_output_but_not_settings():
    a = resolve_config(base_config())
    b = resolve_config(base_config(output={"results_dir": "elsewhere"}))
    c = resolve_config(base_config(experiment={"name": "test-exp", "seed": 8}))
    assert config_hash(a) == config_hash(b)
    assert config_hash(a) != config_hash(c)


def test_resolved_config_round_trips(tmp_path):
    cfg = resolve_config(fake_llm_config())
    dump_config(cfg, tmp_path / "config.yaml")
    assert load_config(tmp_path / "config.yaml") == cfg


@pytest.mark.parametrize("path", sorted((REPO_ROOT / "experiments" / "configs").glob("*.yaml")))
def test_shipped_configs_are_valid(path):
    load_config(path)
    assert "api_key" not in yaml.safe_dump(yaml.safe_load(path.read_text())).lower()
