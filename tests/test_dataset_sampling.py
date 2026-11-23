"""Annotation sampler, double-annotation assignments, semantic-change audit and integrity check (offline)."""

import copy
import csv
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

import pytest
import yaml

from api_sentinel.dataset import audit, sampling
from api_sentinel.dataset.sampling import ANNOTATION_BLANKS, HIDDEN_FIELDS, allocate, systematic
from api_sentinel.dataset.verify import verify
from conftest import REPO_ROOT

ROOT = REPO_ROOT / "data" / "real" / "pilot" / "v0.1"
ANN = REPO_ROOT / "annotations" / "pilot_v0.1"
CONFIG = ANN / "sampling_config.yaml"
ANNOTATOR_FACING = ["representative.jsonl", "targeted_review.jsonl", "calibration.jsonl",
                    "assignments/annotator_A.jsonl", "assignments/annotator_B.jsonl"]
ANNOTATOR_FACING_CSV = ["combined_annotation.csv", "assignments/annotator_A.csv", "assignments/annotator_B.csv"]


def quiet(*_a, **_k):
    pass


@pytest.fixture(scope="module")
def fresh(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("sample")
    sampling.run(ROOT, CONFIG, out, log=quiet)
    return out


def jl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def frame(d: Path = ANN) -> list[dict]:
    return jl(d / "sampling_frame.jsonl")


def manifest(d: Path = ANN) -> dict:
    return json.loads((d / "sampling_manifest.json").read_text())


# ----------------------------------------------------------------------------- determinism & reproducibility

def test_committed_outputs_are_reproduced_byte_for_byte(fresh):
    files = sorted(p.relative_to(fresh) for p in fresh.rglob("*") if p.is_file())
    assert len(files) == 11
    for rel in files:
        assert (ANN / rel).read_bytes() == (fresh / rel).read_bytes(), f"{rel} differs from a fresh run"


def test_rerun_is_deterministic_and_idempotent(fresh, tmp_path):
    sampling.run(ROOT, CONFIG, tmp_path, log=quiet)
    for p in fresh.rglob("*"):
        if p.is_file():
            assert (tmp_path / p.relative_to(fresh)).read_bytes() == p.read_bytes()
    outcomes = []
    sampling.run(ROOT, CONFIG, tmp_path, log=lambda m: outcomes.append(m.split()[0]))
    assert set(outcomes) == {"unchanged"}


def test_manifest_records_seed_config_and_input_checksums():
    m = manifest()
    cfg = yaml.safe_load(CONFIG.read_text())
    assert m["seed"] == cfg["seed"] and m["config"] == cfg
    assert m["sampler_version"] == sampling.SAMPLER_VERSION
    assert len(m["dataset"]["candidate_files_uncompressed_sha256"]) == 15
    _, _, checksums = sampling.load_dataset(ROOT)
    assert m["dataset"]["candidate_files_uncompressed_sha256"] == checksums


def test_different_seed_changes_selection(tmp_path):
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["seed"] = cfg["seed"] + 1
    alt = tmp_path / "sampling_config.yaml"
    alt.write_text(yaml.safe_dump(cfg))
    sampling.run(ROOT, alt, tmp_path / "out", log=quiet)
    a = {r["candidate_id"] for r in jl(ANN / "representative.jsonl")}
    b = {r["candidate_id"] for r in jl(tmp_path / "out" / "representative.jsonl")}
    assert len(b) == 150 and a != b


# ----------------------------------------------------------------------------- pool & exclusion

def test_frame_covers_all_contract_records_and_excludes_metadata():
    candidates, _, _ = sampling.load_dataset(ROOT)
    contract = {c["candidate_id"] for c in candidates if c["candidate_scope"] == "contract"}
    metadata = {c["candidate_id"] for c in candidates if c["candidate_scope"] == "metadata"}
    assert len(contract) == 2318 and len(metadata) == 246
    f = frame()
    assert {r["candidate_id"] for r in f} == contract and len(f) == len(contract)
    selected = {r["candidate_id"] for name in ("representative.jsonl", "targeted_review.jsonl")
                for r in jl(ANN / name)}
    assert not selected & metadata
    m = manifest()["pool"]
    assert m["n_eligible_contract_scope"] == 2318 and m["n_excluded_metadata_scope"] == 246


def test_metadata_records_are_still_in_the_dataset_archive():
    candidates, _, _ = sampling.load_dataset(ROOT)
    assert sum(c["candidate_scope"] == "metadata" for c in candidates) == 246


# ----------------------------------------------------------------------------- sizes, duplicates, separation

def test_sizes_no_duplicates_and_clean_separation():
    rep = [r["candidate_id"] for r in jl(ANN / "representative.jsonl")]
    tgt = [r["candidate_id"] for r in jl(ANN / "targeted_review.jsonl")]
    assert len(rep) == 150 == len(set(rep)) and len(tgt) == 30 == len(set(tgt))
    assert not set(rep) & set(tgt)
    f = {r["candidate_id"]: r for r in frame()}
    assert all(f[c]["sample_set"] == "representative" for c in rep)
    assert all(f[c]["sample_set"] == "targeted" and f[c]["design_weight"] is None for c in tgt)
    assert Counter(r["sample_set"] for r in f.values() if r["sample_set"]) == \
        {"representative": 150, "targeted": 30, "calibration": 10}
    with open(ANN / "combined_annotation.csv") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 180 == len({r["candidate_id"] for r in rows})
    assert Counter(r["sample_set"] for r in rows) == {"representative": 150, "targeted": 30}
    assert {r["candidate_id"] for r in rows if r["sample_set"] == "targeted"} == set(tgt)


def test_calibration_rows_are_outside_the_annotation_sample():
    cal = [r["candidate_id"] for r in jl(ANN / "calibration.jsonl")]
    selected = {r["candidate_id"] for n in ("representative.jsonl", "targeted_review.jsonl") for r in jl(ANN / n)}
    assert len(cal) == 10 == len(set(cal)) and not set(cal) & selected
    assert manifest()["calibration"]["candidate_ids"] == cal
    for a in ("annotator_A", "annotator_B"):
        assert not set(cal) & {r["candidate_id"] for r in jl(ANN / "assignments" / f"{a}.jsonl")}


def test_targeted_records_match_their_category():
    f = {r["candidate_id"]: r for r in frame()}
    cats = {c["name"]: c for c in yaml.safe_load(CONFIG.read_text())["targeted"]["categories"]}
    for cid in (r["candidate_id"] for r in jl(ANN / "targeted_review.jsonl")):
        row, cat = f[cid], cats[f[cid]["targeted_category"]]
        if "review_reason" in cat:
            assert cat["review_reason"] in row["review_reasons"]
        else:
            assert row["n_affected_operations"] >= cat["min_affected_operations"]


# ----------------------------------------------------------------------------- balancing & weights

def test_api_balance_and_pair_coverage():
    f = frame()
    n_api = Counter(r["api_identity"] for r in f)
    rep = [r for r in f if r["sample_set"] == "representative"]
    got = Counter(r["api_identity"] for r in rep)
    # Small identities are taken in full; the rest share the remainder equally.
    small = {a for a, n in n_api.items() if n < 150 / len(n_api)}
    for a in small:
        assert got[a] == n_api[a]
    big_share = (150 - sum(n_api[a] for a in small)) / (len(n_api) - len(small))
    for a in set(n_api) - small:
        assert abs(got[a] - big_share) <= 1
    assert max(got.values()) / 150 < 0.25, "no identity may dominate the representative sample"
    assert got["stripe-api"] / 150 < n_api["stripe-api"] / len(f), "Stripe must be down-weighted vs. its volume"
    pairs = Counter(r["pair_id"] for r in f)
    rep_pairs = Counter(r["pair_id"] for r in rep)
    assert set(rep_pairs) == set(pairs), "every pair is represented"


def test_inclusion_probabilities_and_weights_are_consistent():
    f = frame()
    by_stratum: dict[str, list[dict]] = {}
    for r in f:
        by_stratum.setdefault(r["stratum"], []).append(r)
    for s, rows in by_stratum.items():
        N, n = len(rows), sum(r["sample_set"] == "representative" for r in rows)
        assert all(r["stratum_N"] == N and r["stratum_n"] == n for r in rows), s
        assert all(r["inclusion_probability"] == pytest.approx(n / N) for r in rows), s
        sel = [r for r in rows if r["sample_set"] == "representative"]
        assert sum(r["design_weight"] for r in sel) == pytest.approx(N), s
        assert s == f"{rows[0]['pair_id']}|{rows[0]['oasdiff_severity']}"
    rep_weights = [r["design_weight"] for r in f if r["sample_set"] == "representative"]
    assert sum(rep_weights) == pytest.approx(len(f))  # weighted sample reproduces the pool size


def test_every_severity_stratum_with_room_is_sampled():
    alloc = manifest()["representative"]["allocation"]
    for pair, p in alloc["pair"].items():
        strata = {k: v for k, v in alloc["stratum"].items() if k.startswith(pair + "|")}
        if p["n"] >= len(strata):
            assert all(v["n"] >= 1 for v in strata.values()), pair


def test_allocate_and_systematic_units():
    assert allocate(150, {"a": 13, "b": 13, "c": 16, "d": 1562, "e": 518, "f": 196},
                    {k: 1.0 for k in "abcdef"}) == {"a": 13, "b": 13, "c": 16, "d": 36, "e": 36, "f": 36}
    assert allocate(5, {"x": 100, "y": 1}, {"x": 100.0, "y": 1.0}, minimum=1) == {"x": 4, "y": 1}
    recs = [{"i": i} for i in range(7)]
    hits = Counter()
    for s in range(7000):
        picked = systematic(recs, 3, random.Random(s))
        assert len({r["i"] for r in picked}) == 3
        hits.update(r["i"] for r in picked)
    assert all(abs(v / 7000 - 3 / 7) < 0.03 for v in hits.values())  # each unit: probability n/N


# ----------------------------------------------------------------------------- blinding & empty labels

def _keys(obj) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in _keys(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in _keys(v)}
    return set()


SPEC_CONTENT_KEYS = {"value", "differences", "before", "after"}  # subtrees quoting spec content verbatim


def _structural_keys(obj) -> set[str]:
    """Keys of the record structure, skipping quoted spec content (specs may have properties named e.g. `severity`)."""
    if isinstance(obj, dict):
        return set(obj) | {k for key, v in obj.items() if key not in SPEC_CONTENT_KEYS for k in _structural_keys(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in _structural_keys(v)}
    return set()


def test_annotator_files_hide_severity_predictions_and_normalization_confidence():
    f = {r["candidate_id"]: r for r in frame()}
    for name in ANNOTATOR_FACING:
        for r in jl(ANN / name):
            leaked = _structural_keys(r) & (HIDDEN_FIELDS | {"oasdiff_level", "oasdiff_severity", "level", "severity",
                                                             "raw_finding", "representative_raw_finding_id"})
            assert not leaked, (name, leaked)
            assert set(r) & set(ANNOTATION_BLANKS) == set(ANNOTATION_BLANKS)
            text = json.dumps(r)
            assert f'"{f[r["candidate_id"]]["rule_id"]}"' not in text, (name, "rule ID leaked")
            assert f[r["candidate_id"]]["oasdiff_severity"] not in json.dumps(
                {k: v for k, v in r.items() if k != "evidence"}), (name, "severity leaked")
    for name in ANNOTATOR_FACING_CSV:
        with open(ANN / name) as fh:
            header = next(csv.reader(fh))
        allowed_extra = {"sample_set"} if name == "combined_annotation.csv" else set()
        assert not (set(header) & HIDDEN_FIELDS) - allowed_extra, name
        text = (ANN / name).read_text()
        for token in ("oasdiff_severity", "needs_manual_review", "review_reasons", "grouping_confidence"):
            assert token not in text, (name, token)
    for name in ("assignments/annotator_A.csv", "assignments/annotator_B.csv"):
        with open(ANN / name) as fh:
            assert "sample_set" not in next(csv.reader(fh))


def test_all_gold_label_and_annotation_fields_are_empty():
    for name in ANNOTATOR_FACING:
        for r in jl(ANN / name):
            for k, v in ANNOTATION_BLANKS.items():
                assert r[k] == v, (name, r["candidate_id"], k)
    for name in ANNOTATOR_FACING_CSV:
        with open(ANN / name) as fh:
            for row in csv.DictReader(fh):
                assert row["gold_label"] == "" and row["rationale"] == "" and row["annotator"] == ""
                assert row["review_status"] == "unreviewed"
    with open(ANN / "adjudication_template.csv") as fh:
        for row in csv.DictReader(fh):
            assert all(v == "" for k, v in row.items()
                       if k not in ("candidate_id", "pair_id", "api_identity", "change_type"))
            assert {"annotator_A_disposition", "annotator_B_disposition", "adjudicated_disposition"} <= set(row)


# ----------------------------------------------------------------------------- double annotation

def test_double_annotation_assignments_are_independent_and_complete():
    m = manifest()
    double = m["double_annotation"]["candidate_ids"]
    assert len(double) == 30 == len(set(double))
    selected = {r["candidate_id"] for n in ("representative.jsonl", "targeted_review.jsonl") for r in jl(ANN / n)}
    assert set(double) <= selected
    a = [r["candidate_id"] for r in jl(ANN / "assignments" / "annotator_A.jsonl")]
    b = [r["candidate_id"] for r in jl(ANN / "assignments" / "annotator_B.jsonl")]
    assert len(a) == len(set(a)) and len(b) == len(set(b)), "no record twice in one annotator's assignment"
    assert set(a) & set(b) == set(double)
    assert set(a) | set(b) == selected
    assert len(a) == len(b) == 105
    # Overlap records are interleaved, not grouped at the start or end, and in a different order per annotator.
    pos_a = sorted(a.index(c) for c in double)
    assert pos_a[0] < 30 and pos_a[-1] > 75
    assert [c for c in a if c in set(double)] != [c for c in b if c in set(double)]
    with open(ANN / "adjudication_template.csv") as fh:
        adj = list(csv.DictReader(fh))
    assert sorted(r["candidate_id"] for r in adj) == sorted(double)
    f = {r["candidate_id"]: r for r in frame()}
    assert all(f[c]["double_annotation"] and f[c]["assigned_to"] == ["annotator_A", "annotator_B"] for c in double)


def test_double_annotation_spans_all_identities():
    f = {r["candidate_id"]: r for r in frame()}
    double = manifest()["double_annotation"]["candidate_ids"]
    rep_part = [c for c in double if f[c]["sample_set"] == "representative"]
    assert Counter(f[c]["api_identity"] for c in rep_part) == {a: 4 for a in {r["api_identity"] for r in f.values()}}


# ----------------------------------------------------------------------------- audit

def test_audit_selection_is_deterministic_unique_and_unverified(tmp_path):
    summary = audit.run(ROOT, CONFIG, tmp_path, log=quiet)
    committed = ROOT / "audit"
    for name in ("semantic_change_audit.jsonl", "semantic_change_audit.csv", "audit_summary.json"):
        assert (committed / name).read_bytes() == (tmp_path / name).read_bytes(), name
    rows = jl(tmp_path / "semantic_change_audit.jsonl")
    assert len(rows) == len({r["candidate_id"] for r in rows}) == summary["selected"]
    assert summary["manual_verification_done"] is False
    assert all(r[k] == "" for r in rows for k in audit.AUDIT_BLANKS)
    cats = set(summary["selected_by_category"])
    assert cats == {"shared_fanout", "uncertain_normalization", "multi_raw_grouped", "not_grouped",
                    "ambiguous_before_after", "ordinary_random"}


def test_before_after_flags_on_synthetic_records():
    base = {"change_type": "optional_property_added", "review_reasons": [],
            "evidence": {"revision_value": {"type": "string"}, "value_semantics": "x"}}
    assert audit.before_after_flags(base) == []  # base omitted after lookup -> not_found, as expected
    weird = copy.deepcopy(base)
    weird["evidence"]["base_value"] = {"type": "string"}
    assert audit.before_after_flags(weird) == ["addition_unexpected_sides", "identical_before_after"]
    unresolved = {"change_type": "property_type_changed", "review_reasons": ["ambiguous_resolution"], "evidence": {}}
    assert audit.before_after_flags(unresolved) == ["modification_missing_side", "ambiguous_resolution"]


# ----------------------------------------------------------------------------- integrity

def test_compressed_outputs_match_uncompressed_checksums():
    assert verify(ROOT, log=quiet) == []


# ----------------------------------------------------------------------------- frozen selection (evidence review must not change it)

FROZEN_ID_ORDER_SHA256 = {
    "representative.jsonl": "18261d30e5104f0e9434ec6759949ee7e48d980ef1a4c3f10a8a4b8501089d4c",
    "targeted_review.jsonl": "ab0d470901e8ce520acc1d10e9e5b21c600062c9ed2b060715bbd2d7f39b8d61",
    "calibration.jsonl": "d9d8c89a545f7e97129ab82a4df9ebe1b560d049e827547ce535ccdff82d6b2c",
    "assignments/annotator_A.jsonl": "e56f06cbf8e401a52b34eac237e21ab332108b7ca3a41e0e787294de08c97518",
    "assignments/annotator_B.jsonl": "755332719778cddb68905b8805dc3517322ab40ab9a007b4cd1d0a4563f16cec",
}


def test_selected_records_ids_and_order_are_frozen():
    for name, digest in FROZEN_ID_ORDER_SHA256.items():
        ids = "\n".join(r["candidate_id"] for r in jl(ANN / name))
        assert hashlib.sha256(ids.encode()).hexdigest() == digest, f"{name}: selection or order changed"
    double = "\n".join(manifest()["double_annotation"]["candidate_ids"])
    assert hashlib.sha256(double.encode()).hexdigest() == \
        "270f41e69a0fd87e26ee89bfd3d7e64bbf7a873a39f0333f82e41847a0887d6d"


def test_design_self_check_passes():
    checks = sampling.verify_design(ANN)
    assert all(ok for ok, _ in checks.values()), {k: v for k, v in checks.items() if not v[0]}


# ----------------------------------------------------------------------------- resolved evidence in annotator files

def test_every_annotator_record_has_resolved_evidence_or_a_manual_lookup_flag():
    resolved = sampling.load_resolved(ANN / "resolved_evidence.jsonl")
    assert len(resolved) == 190
    for name in ANNOTATOR_FACING:
        for r in jl(ANN / name):
            res = r["evidence"]["resolved"]
            assert "tool_extraction" in r["evidence"]
            if res is None:
                assert r["manual_spec_lookup_required"] and r["manual_lookup_reasons"]
                continue
            assert r["manual_spec_lookup_required"] == bool(r["manual_lookup_reasons"])
            for side in ("base", "revision"):
                assert res[side]["status"] in ("present", "not_found", "not_located", "ambiguous")
                if res[side]["status"] == "present" and res[side].get("pointer"):
                    assert res[side]["pointer"].startswith("#/")
            if not r["manual_spec_lookup_required"]:
                assert res["change_visible_at_location"] is True


def test_original_candidate_evidence_is_preserved():
    candidates, _, _ = sampling.load_dataset(ROOT)
    by_id = {c["candidate_id"]: c for c in candidates}
    for r in jl(ROOT / "audit" / "identical_evidence_investigation.jsonl"):
        e = by_id[r["candidate_id"]]["evidence"]
        assert r["original_base_value"] == e.get("base_value")
        assert r["original_revision_value"] == e.get("revision_value")


def test_identical_value_investigation_counts_are_consistent():
    rows = jl(ROOT / "audit" / "identical_evidence_investigation.jsonl")
    s = json.loads((ROOT / "audit" / "evidence_resolution_summary.json").read_text())
    inv = s["identical_before_after_investigation"]
    assert len(rows) == inv["n_records"] == 108
    assert inv["bare_ref"]["n"] + inv["other_identical_values"]["n"] == 108
    br = inv["bare_ref"]
    assert br["successfully_resolved"] + br["unresolved_or_ambiguous"] == br["n"]
    assert br["definitions_differ"] + br["definitions_unchanged"] == br["successfully_resolved"]
    assert sum(inv["outcome"].values()) == 108 and inv["excluded_records"] == 0
    assert set(inv["outcome"]) <= {"extraction_incomplete", "values_genuinely_unchanged", "needs_manual_investigation"}
    assert all(r["manual_investigation_done"] is False for r in rows)
    assert s["manual_verification_done"] is False


SPECS_CACHED = (ROOT / "specs").exists()


@pytest.mark.skipif(not SPECS_CACHED, reason="spec cache (git-ignored) not present")
def test_evidence_resolution_is_reproducible(tmp_path):
    from api_sentinel.dataset import evidence
    ann = tmp_path / "ann"
    ann.mkdir()
    (ann / "sampling_frame.jsonl").write_bytes((ANN / "sampling_frame.jsonl").read_bytes())
    evidence.run(ROOT, ann, tmp_path / "audit", log=quiet)
    assert (ann / "resolved_evidence.jsonl").read_bytes() == (ANN / "resolved_evidence.jsonl").read_bytes()
    for name in ("identical_evidence_investigation.jsonl", "evidence_resolution_summary.json"):
        assert (tmp_path / "audit" / name).read_bytes() == (ROOT / "audit" / name).read_bytes(), name


def test_differ_reports_ref_swaps_and_enum_values():
    from api_sentinel.dataset.evidence import Differ
    a = {"components": {"schemas": {"P": {"type": "object"}, "Q": {"type": "object"}}}}
    d = Differ(a, a).run({"allOf": [{"$ref": "#/components/schemas/P"}]}, {"allOf": [{"$ref": "#/components/schemas/Q"}]})
    assert d.diffs == [{"path": "/allOf/0", "kind": "ref_changed", "before": "#/components/schemas/P",
                        "after": "#/components/schemas/Q"}]
    base = {"components": {"schemas": {"S": {"enum": ["a", "b"]}}}}
    rev = {"components": {"schemas": {"S": {"enum": ["a", "b", "c"]}}}}
    d = Differ(base, rev).run({"$ref": "#/components/schemas/S"}, {"$ref": "#/components/schemas/S"})
    assert d.diffs[0]["added_values"] == ["c"] and d.diffs[0]["path"] == "/enum"


def test_locate_resolves_bare_refs_allof_ref_notation_and_parent_required():
    from api_sentinel.dataset.evidence import locate, resolve_record
    def doc(required, enum):
        return {"openapi": "3.0.0", "paths": {"/x": {"get": {"responses": {"200": {"content": {"application/json": {
            "schema": {"allOf": [{"$ref": "#/components/schemas/W"}]}}}}}}}},
            "components": {"schemas": {"W": {"type": "object", "required": required,
                                              "properties": {"s": {"$ref": "#/components/schemas/E"}}},
                                       "E": {"type": "string", "enum": enum}}}}
    base, rev = doc([], ["a"]), doc(["s"], ["a", "z"])
    f = {"operation": "GET", "path": "/x",
         "text": "added the new `z` enum value to the `allOf[#/components/schemas/W]/s` response property for the response status `200`"}
    loc = locate("response-property-enum-value-added", f, rev, "revision")
    assert loc["status"] == "present" and loc["pointer"] == "#/components/schemas/W/properties/s"
    c = {"candidate_id": "p#c-1", "rule_id": "response-property-enum-value-added", "raw_finding_ids": ["p#r0000"],
         "evidence": {}}
    res = resolve_record(c, [f], base, rev)
    assert res["change_visible_at_location"] is True and not res["manual_spec_lookup_required"]
    assert res["revision"]["value"]["resolved"]["enum"] == ["a", "z"]  # bare $ref resolved for the annotator
    f2 = dict(f, text="the response property `allOf[#/components/schemas/W]/s` became required for the status `200`")
    c2 = dict(c, rule_id="response-property-became-required")
    res2 = resolve_record(c2, [f2], base, rev)
    assert res2["difference"]["parent_required_change"]["required_in_revision"] is True
