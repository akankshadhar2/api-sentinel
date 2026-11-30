"""Draft shared schemas (src/api_sentinel/schemas): compatibility and validation rules."""

import json

import pytest
from pydantic import ValidationError

from api_sentinel.experiments.prompts import PROMPT_FIELDS
from api_sentinel.experiments.runner import CONTEXT_FIELDS
from api_sentinel.schemas import ChangeRecord, ChangeType, LabeledChangeRecord, SpecPair
from conftest import REPO_ROOT

SAMPLE_FILES = sorted((REPO_ROOT / "data" / "sample" / "v0.1").glob("*.jsonl"))


def _minimal(**overrides):
    rec = {
        "change_id": "pair-a#abc123", "pair_id": "pair-a", "source": "oasdiff",
        "rule_id": "api-path-removed-without-deprecation", "change_type": "endpoint_removed",
        "direction": "global",
    }
    rec.update(overrides)
    return rec


@pytest.mark.parametrize("path", SAMPLE_FILES, ids=lambda p: p.name)
def test_existing_sample_dataset_validates_and_round_trips(path):
    for line in path.read_text().splitlines():
        raw = json.loads(line)
        rec = LabeledChangeRecord.model_validate(raw)
        assert rec.model_dump(mode="json", exclude_unset=True) == raw


def test_schema_covers_fields_the_runner_and_prompts_read():
    fields = set(LabeledChangeRecord.model_fields)
    assert set(CONTEXT_FIELDS) <= fields
    assert set(PROMPT_FIELDS) <= fields
    assert {"change_id", "gold_label", "tool_severity"} <= fields


def test_unlabeled_record_rejects_gold_label():
    with pytest.raises(ValidationError):
        ChangeRecord.model_validate(_minimal(gold_label="BREAKING"))


@pytest.mark.parametrize("change_id", ["pair-b#abc", "pair-a-abc", "pair-a#", "#abc"])
def test_change_id_must_be_prefixed_by_pair_id(change_id):
    with pytest.raises(ValidationError):
        ChangeRecord.model_validate(_minimal(change_id=change_id))


def test_custom_rules_must_be_namespaced():
    ChangeRecord.model_validate(_minimal(source="custom", rule_id="custom:default-value-changed"))
    with pytest.raises(ValidationError):
        ChangeRecord.model_validate(_minimal(source="custom", rule_id="default-value-changed"))
    with pytest.raises(ValidationError):
        ChangeRecord.model_validate(_minimal(source="oasdiff", rule_id="custom:x"))


def test_unknown_change_type_and_extra_fields_rejected():
    with pytest.raises(ValidationError):
        ChangeRecord.model_validate(_minimal(change_type="endpoint_vanished"))
    with pytest.raises(ValidationError):
        ChangeRecord.model_validate(_minimal(severity="ERR"))  # typo of tool_severity


def test_taxonomy_keeps_every_v0_1_change_type():
    used = {json.loads(line)["change_type"] for p in SAMPLE_FILES for line in p.read_text().splitlines()}
    assert used <= {c.value for c in ChangeType}


@pytest.mark.parametrize("bad", ["/abs/base.yaml", "../base.yaml", "a/../b.yaml", "a\\b.yaml"])
def test_spec_pair_paths_must_be_repo_relative(bad):
    with pytest.raises(ValidationError):
        SpecPair(pair_id="p", base_path=bad, revision_path="r.yaml")


def test_spec_pair_for_each_fixture_validates():
    specs = REPO_ROOT / "tests" / "fixtures" / "specs"
    for d in sorted(p for p in specs.iterdir() if p.is_dir()):
        SpecPair(
            pair_id=d.name,
            base_path=f"tests/fixtures/specs/{d.name}/base.yaml",
            revision_path=f"tests/fixtures/specs/{d.name}/revision.yaml",
        )
