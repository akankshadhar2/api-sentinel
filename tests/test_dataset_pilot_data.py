"""Integrity checks over the COMMITTED pilot dataset (data/real/pilot/v0.1). Offline; no specs needed."""

import csv
import gzip
import json
from collections import Counter
from pathlib import Path

import pytest
import yaml

from api_sentinel.dataset.models import (
    ANNOTATION_FIELDS, AnnotationRow, CollectionLogRow, PilotConfig, ProvenanceManifest, RawFindingRef,
    SemanticChange, Selection,
)
from api_sentinel.dataset.pipeline import output_pair_id
from api_sentinel.dataset.store import read_jsonl_gz, sha256_bytes, sha256_file
from conftest import REPO_ROOT

ROOT = REPO_ROOT / "data" / "real" / "pilot" / "v0.1"
pytestmark = pytest.mark.skipif(not (ROOT / "COLLECTION_LOG.csv").exists(), reason="pilot data not generated")

ALLOWED_EXCLUSIONS = {"identical_bytes", "semantically_identical", "no_findings", "metadata_only",
                      "oasdiff_failed", "invalid_or_unfetchable_spec"}


def log_rows():
    return list(csv.DictReader((ROOT / "COLLECTION_LOG.csv").open()))


def manifests():
    return {p.stem: json.loads(p.read_text()) for p in sorted((ROOT / "provenance").glob("*.json"))}


def candidates(pair_id):
    return read_jsonl_gz(ROOT / "candidate_changes" / f"{pair_id}.jsonl.gz")


# ----------------------------------------------------------------------------- provenance

def test_config_and_selection_validate():
    cfg = PilotConfig.model_validate(yaml.safe_load((ROOT / "sources.yaml").read_text()))
    sel = Selection.model_validate_json((ROOT / "selection.json").read_text())
    assert {s.identity for s in cfg.sources} == {i.identity for i in sel.identities}
    assert len({s.vendor for s in cfg.sources}) == len(cfg.sources)  # one identity per vendor in the pilot


def test_every_manifest_validates_and_matches_its_files():
    for pair_id, m in manifests().items():
        ProvenanceManifest.model_validate(m)
        assert m["pair_id"] == pair_id and m["split_group"] == m["vendor"]
        raw_gz = (ROOT / m["oasdiff"]["raw_output_file"]).read_bytes()
        assert sha256_bytes(raw_gz) == m["oasdiff"]["raw_output_gz_sha256"]
        assert sha256_bytes(gzip.decompress(raw_gz)) == m["oasdiff"]["raw_output_sha256"]
        assert m["oasdiff"]["version"] == "1.39.0" and m["license"]["spdx"] in {"MIT", "Apache-2.0"}
        for side in ("base", "revision"):
            v = m[side]
            assert len(v["commit_sha"]) == 40 and v["source_url"].startswith("https://github.com/")
            assert v["validation"]["analyzed"]["structural"] == "passed"
        assert m["base"]["canonical_sha256"] != m["revision"]["canonical_sha256"]
        assert m["base"]["commit_date"] <= m["revision"]["commit_date"]


def test_preprocessing_is_recorded_and_pinned():
    cfg = yaml.safe_load((ROOT / "sources.yaml").read_text())
    pins = {"@redocly/cli": cfg["tools"]["redocly_cli"], "swagger2openapi": cfg["tools"]["swagger2openapi"]}
    for m in manifests().values():
        for side in ("base", "revision"):
            for step in m[side]["preprocessing"]:
                assert step["tool_version"] == pins[step["tool"]]
                assert not any(part.startswith("/") for part in step["command"]), "no absolute paths in provenance"
        if m["api_identity"] == "netlify-api":
            assert m["base"]["validation"]["original"]["spec_version"] == "2.0"   # Swagger original preserved
            assert m["base"]["spec_version"].startswith("3.")                     # converted for diffing


# ----------------------------------------------------------------------------- raw findings & mapping

def test_raw_findings_preserved_and_fully_indexed():
    for pair_id, m in manifests().items():
        raw = json.loads(gzip.decompress((ROOT / m["oasdiff"]["raw_output_file"]).read_bytes()))
        index = read_jsonl_gz(ROOT / "raw_findings" / f"{pair_id}.index.jsonl.gz")
        assert len(raw) == len(index) == m["oasdiff"]["n_findings"]
        for i, (f, row) in enumerate(zip(raw, index)):
            RawFindingRef.model_validate(row)
            assert row["index"] == i and row["rule_id"] == f["id"] and row["fingerprint"] == f.get("fingerprint")


def test_semantic_changes_partition_raw_findings():
    for pair_id, m in manifests().items():
        index_ids = [r["raw_finding_id"] for r in read_jsonl_gz(ROOT / "raw_findings" / f"{pair_id}.index.jsonl.gz")]
        cs = candidates(pair_id)
        assert len(cs) == m["normalization"]["n_semantic_changes"]
        mapped = [rid for c in cs for rid in c["raw_finding_ids"]]
        assert Counter(mapped) == Counter(index_ids), f"{pair_id}: every raw finding in exactly one candidate"
        for c in cs:
            SemanticChange.model_validate(c)
            assert [o["raw_finding_id"] for o in c["affected_operations"]] == c["raw_finding_ids"]
            assert c["candidate_id"].startswith(pair_id + "#c-")
            if len(c["raw_finding_ids"]) > 1:
                assert c["evidence"]["shared_declaration"]["component"], "groups need a shared declaration"


def test_candidate_ids_unique_across_dataset():
    ids = [c["candidate_id"] for pair_id in manifests() for c in candidates(pair_id)]
    assert len(ids) == len(set(ids))


# ----------------------------------------------------------------------------- collection log

def test_collection_log_is_consistent_with_outputs():
    rows = log_rows()
    for r in rows:
        CollectionLogRow.model_validate({k: (None if v == "" and k.startswith("n_") else
                                             int(v) if k.startswith("n_") else v) for k, v in r.items()})
    included = {r["pair_id"] for r in rows if r["status"] == "included"}
    assert included == set(manifests())
    assert len({r["pair_id"] for r in rows}) == len(rows), "no duplicate log rows"
    for r in rows:
        if r["status"] == "excluded":
            assert r["reason"] in ALLOWED_EXCLUSIONS and r["pair_id"] not in manifests()
        else:
            m = manifests()[r["pair_id"]]
            assert int(r["n_raw_findings"]) == m["oasdiff"]["n_findings"]
            assert int(r["n_semantic_changes"]) == m["normalization"]["n_semantic_changes"]
    for d in ("provenance", "raw_findings", "candidate_changes"):
        for p in (ROOT / d).iterdir():
            assert output_pair_id(p.name) in included, f"orphan output {p}"


def test_selection_limits_respected():
    cfg = PilotConfig.model_validate(yaml.safe_load((ROOT / "sources.yaml").read_text()))
    rows = log_rows()
    for s in cfg.sources:
        mine = [r for r in rows if r["api_identity"] == s.identity]
        assert len(mine) <= s.max_candidates
        assert sum(r["status"] == "included" for r in mine) <= s.max_included


def test_output_pair_id_handles_dotted_versions():
    assert output_pair_id("twilio-api-v2010--2.10.0--2.11.0.jsonl.gz") == "twilio-api-v2010--2.10.0--2.11.0"
    assert output_pair_id("x--1.2.3--1.2.4.oasdiff.json.gz") == "x--1.2.3--1.2.4"
    assert output_pair_id("x--1.2.3--1.2.4.json") == "x--1.2.3--1.2.4"


# ----------------------------------------------------------------------------- annotation template

def test_annotation_template_is_unlabeled_and_blind():
    rows = [json.loads(line) for line in (ROOT / "annotations" / "annotation_template.jsonl").read_text().splitlines()]
    contract = [c for pair_id in manifests() for c in candidates(pair_id) if c["candidate_scope"] == "contract"]
    assert len(rows) == len(contract) and {r["candidate_id"] for r in rows} == {c["candidate_id"] for c in contract}
    for r in rows:
        AnnotationRow.model_validate(r)
        assert r["gold_label"] is None and r["confidence"] is None and r["review_status"] == "unreviewed"
        assert all(r[f] in ("", None) for f in ANNOTATION_FIELDS), "no prefilled annotations"
        assert not any("oasdiff_level" in k or "severity" in k for k in r), "annotators are blind to oasdiff severity"
    with (ROOT / "annotations" / "annotation_template.csv").open() as fh:
        assert sum(1 for _ in csv.DictReader(fh)) == len(rows)


def test_specs_are_not_committed():
    ignored = (REPO_ROOT / ".gitignore").read_text()
    assert "data/real/**/specs/" in ignored
