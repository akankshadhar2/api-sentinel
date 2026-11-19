import json
import shutil
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A throwaway project root with the sample dataset and no git repo."""
    (tmp_path / "pyproject.toml").write_text("[project]\nname='tmp'\n")
    shutil.copytree(REPO_ROOT / "data" / "sample", tmp_path / "data" / "sample")
    return tmp_path


def base_config(**overrides) -> dict:
    cfg = {
        "experiment": {"name": "test-exp", "seed": 7},
        "dataset": {"name": "sample", "version": "v0.1", "split": "test"},
        "method": {"type": "oasdiff_severity"},
        "evaluation": {"bootstrap_samples": 50},
    }
    for key, value in overrides.items():
        cfg[key] = value
    return cfg


def fake_llm_config() -> dict:
    return base_config(
        method={"type": "llm_classifier"},
        model={"provider": "fake", "name": "offline", "fallbacks": None},
        prompt={"template": "classify_breaking", "version": "v1"},
    )


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
