"""Semantic-change normalization: grouping, stable IDs, raw-finding mapping (offline, synthetic specs)."""

import copy
import json

import pytest

from api_sentinel.dataset.normalize import (
    _split_path, analyze_finding, locate_property, main_message, normalize_pair, raw_finding_id,
)
from api_sentinel.dataset.specs import canonical_sha256, duplicate_status, load_spec
from api_sentinel.dataset.taxonomy import RULES, load_catalog, map_change_type
from api_sentinel.schemas import ChangeType
from conftest import REPO_ROOT

FIX = REPO_ROOT / "tests" / "fixtures"
CATALOG = load_catalog(str(FIX / "oasdiff" / "1.39.0" / "checks-changelog.json"))


def fixture_pair(name):
    d = FIX / "specs" / name
    findings = json.loads((FIX / "oasdiff" / "1.39.0" / f"{name}.changelog.json").read_text())
    return findings, load_spec(d / "base.yaml"), load_spec(d / "revision.yaml")


def run(name, findings=None):
    f, b, r = fixture_pair(name)
    return normalize_pair(name, "test", "petstore", findings if findings is not None else f, b, r, CATALOG)


# ----------------------------------------------------------------------------- grouping

def test_shared_component_fanout_is_grouped_with_evidence():
    raw, changes = run("response-property-removed")
    assert len(raw) == 2 and len(changes) == 1
    c = changes[0]
    assert c["grouping"]["method"] == "shared_component" and c["grouping"]["confidence"] == "high"
    assert c["evidence"]["shared_declaration"] == {"component": "schemas/Pet", "relative_path": "tag", "args": []}
    assert c["evidence"]["base_value"] == {"type": "string"} and c["evidence"]["revision_value"] is None
    assert {o["path"] for o in c["affected_operations"]} == {"/pets", "/pets/{petId}"}
    assert not c["needs_manual_review"]


def test_request_and_response_enum_removals_are_not_merged():
    _, changes = run("enum-value-removed")
    by_rule = {c["rule_id"]: c for c in changes}
    assert len(changes) == 2
    assert len(by_rule["response-property-enum-value-removed"]["raw_finding_ids"]) == 2  # shared Pet.status
    assert len(by_rule["request-parameter-enum-value-removed"]["raw_finding_ids"]) == 1   # inline parameter
    assert by_rule["response-property-enum-value-removed"]["evidence"]["shared_declaration"]["args"] == ["pending"]


def test_same_rule_different_components_stay_separate():
    findings, base, rev = fixture_pair("response-property-removed")
    base, rev = copy.deepcopy(base), copy.deepcopy(rev)
    # Give /pets/{petId} its OWN inline schema with a `tag` property, removed in the revision.
    inline = {"type": "object", "properties": {"id": {"type": "string"}, "tag": {"type": "string"}}}
    base["paths"]["/pets/{petId}"]["get"]["responses"]["200"]["content"]["application/json"]["schema"] = inline
    rev_inline = {"type": "object", "properties": {"id": {"type": "string"}}}
    rev["paths"]["/pets/{petId}"]["get"]["responses"]["200"]["content"]["application/json"]["schema"] = rev_inline
    _, changes = normalize_pair("p", "v", "i", findings, base, rev, CATALOG)
    assert len(changes) == 2, "an inline declaration must not be merged with the component declaration"
    inline_change = next(c for c in changes if c["grouping"]["method"] == "singleton")
    component_change = next(c for c in changes if c["grouping"]["method"] == "single_named_component")
    assert component_change["evidence"]["shared_declaration"]["component"] == "schemas/Pet"
    # Both declarations were RESOLVED and are provably different, so neither is an "unverified" look-alike.
    assert inline_change["grouping"]["confidence"] == "high"
    assert "possible_shared_fanout_unverified" not in inline_change["review_reasons"]


def test_lookalike_text_alone_never_merges():
    # Two findings with identical text on different operations, but unresolvable locations -> 2 changes, flagged.
    f = {"id": "response-optional-property-removed", "level": 1, "operation": "GET", "path": "/nope",
         "text": "removed the optional property `ghost` from the response with the `200` status", "fingerprint": "a" * 12}
    g = dict(f, path="/nope2", fingerprint="b" * 12)
    _, base, rev = fixture_pair("response-property-removed")
    _, changes = normalize_pair("p", "v", "i", [f, g], base, rev, CATALOG)
    assert len(changes) == 2
    assert all("possible_shared_fanout_unverified" in c["review_reasons"] for c in changes)
    assert all("location_not_resolved_in_specs" in c["review_reasons"] for c in changes)
    assert all(c["grouping"]["confidence"] == "low" for c in changes)


def test_endpoint_level_findings_are_not_flagged_as_fanout():
    f = {"id": "endpoint-added", "level": 1, "operation": "POST", "path": "/a", "text": "endpoint added"}
    g = dict(f, path="/b")
    _, base, rev = fixture_pair("endpoint-added")
    _, changes = normalize_pair("p", "v", "i", [f, g], base, rev, CATALOG)
    assert all("possible_shared_fanout_unverified" not in c["review_reasons"] for c in changes)


def test_metadata_findings_are_kept_with_metadata_scope():
    f = {"id": "api-version-changed", "level": 1, "text": "api version changed from `1` to `2`"}
    _, base, rev = fixture_pair("endpoint-added")
    _, changes = normalize_pair("p", "v", "i", [f], base, rev, CATALOG)
    assert changes[0]["candidate_scope"] == "metadata"


# ----------------------------------------------------------------------------- oasdiff path notation

def test_shared_schema_suffix_is_not_parsed_as_arguments():
    text = ("added the new `x` enum value to the `a/b` response property for the response status `200` "
            "(shared schema: `tax_rate`, also at `c/d`, `e/f` and 6 more)")
    assert main_message(text).endswith("`200`")


def test_split_path_keeps_bracketed_titles_intact():
    assert _split_path("a/anyOf[subschema #2: Foo/Bar]/b") == ["a", "anyOf[subschema #2: Foo/Bar]", "b"]


def test_anyof_title_beats_shifted_index_and_base_revision_mapping():
    doc = {"components": {"schemas": {
        "Fee": {"title": "Application Fee", "type": "object", "properties": {"amount": {"type": "integer"}}},
        "Old": {"title": "PlatformFee", "type": "object", "properties": {"amount": {"type": "integer"}}},
    }}}
    root = {"type": "object", "properties": {"fee": {"anyOf": [{"type": "string"}, {"$ref": "#/components/schemas/Fee"}]}}}
    # Title matches at index 2 -> resolves to Fee
    loc = locate_property(doc, root, _split_path("fee/anyOf[subschema #2: Application Fee]/amount"))
    assert loc and loc[0] == "schemas/Fee" and loc[1] == ["amount"]
    # Shifted index (#1 is the string branch) but the title identifies the right branch
    loc = locate_property(doc, root, _split_path("fee/anyOf[subschema #1: Application Fee]/amount"))
    assert loc and loc[0] == "schemas/Fee"
    # "BASE -> REVISION" notation: right part applies to the revision, left part to the base
    seg = "fee/anyOf[subschema #2: PlatformFee -> subschema #2: Application Fee]/amount"
    assert locate_property(doc, root, _split_path(seg), side="revision")[0] == "schemas/Fee"
    assert locate_property(doc, root, _split_path(seg), side=None) is None  # side unknown -> refuse to guess


# ----------------------------------------------------------------------------- IDs and mapping

def test_ids_are_stable_across_runs_and_input_copies():
    _, a = run("enum-value-removed")
    _, b = run("enum-value-removed")
    assert [c["candidate_id"] for c in a] == [c["candidate_id"] for c in b]
    assert all(c["candidate_id"].startswith("enum-value-removed#c-") for c in a)
    assert raw_finding_id("p", 7) == "p#r0007"


def test_candidate_id_depends_on_pair_and_rule():
    f, b, r = fixture_pair("endpoint-removed")
    _, x = normalize_pair("pair-a", "v", "i", f, b, r, CATALOG)
    _, y = normalize_pair("pair-b", "v", "i", f, b, r, CATALOG)
    f2 = [dict(f[0], id="api-removed-without-deprecation")]
    _, z = normalize_pair("pair-a", "v", "i", f2, b, r, CATALOG)
    assert x[0]["candidate_id"] != y[0]["candidate_id"] and x[0]["candidate_id"] != z[0]["candidate_id"]


@pytest.mark.parametrize("name", ["endpoint-added", "endpoint-removed", "enum-value-removed",
                                  "param-optional-to-required", "response-property-removed"])
def test_every_raw_finding_maps_to_exactly_one_semantic_change(name):
    raw, changes = run(name)
    mapped = [rid for c in changes for rid in c["raw_finding_ids"]]
    assert sorted(mapped) == sorted(r["raw_finding_id"] for r in raw)
    for c in changes:
        assert [o["raw_finding_id"] for o in c["affected_operations"]] == c["raw_finding_ids"]


# ----------------------------------------------------------------------------- duplicates, taxonomy, loading

def test_duplicate_detection():
    assert duplicate_status({"object_sha": "a"}, {"object_sha": "a"}) == "identical_bytes"
    assert duplicate_status({"original_sha256": "x"}, {"original_sha256": "x"}) == "identical_bytes"
    assert duplicate_status({"canonical_sha256": "c", "original_sha256": "1"},
                            {"canonical_sha256": "c", "original_sha256": "2"}) == "semantically_identical"
    assert duplicate_status({"canonical_sha256": "c"}, {"canonical_sha256": "d"}) is None
    assert canonical_sha256({"a": 1, "b": [1, 2]}) == canonical_sha256({"b": [1, 2], "a": 1})


def test_taxonomy_targets_are_valid_change_types():
    valid = {c.value for c in ChangeType}
    assert {t for _, t in RULES} <= valid
    assert map_change_type("endpoint-added", CATALOG) == ("endpoint_added", "rule_id_pattern")
    assert map_change_type("api-operation-id-added", CATALOG) == (None, None)


def test_yaml_dates_stay_strings(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("openapi: 3.0.0\ninfo: {title: t, version: '1'}\nx-date: 2024-01-01\npaths: {}\n")
    assert load_spec(p)["x-date"] == "2024-01-01"


def test_analyze_finding_never_invents_values():
    f = {"id": "response-optional-property-removed", "level": 1, "operation": "GET", "path": "/pets",
         "text": "removed the optional property `items/doesnotexist` from the response with the `200` status"}
    _, base, rev = fixture_pair("response-property-removed")
    info = analyze_finding(f, base, rev, CATALOG)
    assert not info["resolved"] and "base_value" not in info["evidence"] and "revision_value" not in info["evidence"]
