"""Facts observed from oasdiff 1.39.0, pinned by the committed fixtures (see docs/OASDIFF.md).

These tests need no oasdiff binary. If the fixtures are regenerated with another oasdiff
version and the output format changes, these tests show exactly what changed.
"""

import json
import re

import pytest

from conftest import REPO_ROOT

VERSION = "1.39.0"
FIX = REPO_ROOT / "tests" / "fixtures" / "oasdiff" / VERSION
SPECS = REPO_ROOT / "tests" / "fixtures" / "specs"
PAIRS = sorted(p.name for p in SPECS.iterdir() if p.is_dir())

# What each spec pair is designed to produce: (rule id, level, method, path).
EXPECTED = {
    "endpoint-added": [("endpoint-added", 1, "POST", "/pets")],
    "endpoint-removed": [("api-path-removed-without-deprecation", 3, "GET", "/pets/{petId}")],
    "param-optional-to-required": [("request-parameter-became-required", 3, "GET", "/pets")],
    "response-property-removed": [
        ("response-optional-property-removed", 1, "GET", "/pets"),
        ("response-optional-property-removed", 1, "GET", "/pets/{petId}"),
    ],
    "enum-value-removed": [
        ("request-parameter-enum-value-removed", 3, "GET", "/pets"),
        ("response-property-enum-value-removed", 1, "GET", "/pets"),
        ("response-property-enum-value-removed", 1, "GET", "/pets/{petId}"),
    ],
}


def load(pair):
    return json.loads((FIX / f"{pair}.changelog.json").read_text())


def test_fixture_version():
    assert (FIX / "version.txt").read_text().strip() == f"oasdiff version {VERSION}"


def test_every_spec_pair_has_a_fixture():
    assert set(PAIRS) == set(EXPECTED)
    for pair in PAIRS:
        assert (FIX / f"{pair}.changelog.json").is_file()
        assert (FIX / f"{pair}.exit_code").read_text().strip() == "0"  # no --fail-on => exit 0 even with ERR


@pytest.mark.parametrize("pair", sorted(EXPECTED))
def test_expected_findings(pair):
    got = sorted((c["id"], c["level"], c["operation"], c["path"]) for c in load(pair))
    assert got == sorted(EXPECTED[pair])


@pytest.mark.parametrize("pair", sorted(EXPECTED))
def test_findings_conform_to_published_schema(pair):
    schema = json.loads((FIX / "schema.json").read_text())["$defs"]["Change"]
    allowed = set(schema["properties"])
    for c in load(pair):
        assert set(c) <= allowed, set(c) - allowed
        assert c["level"] in (1, 2, 3)
        assert re.fullmatch(r"[0-9a-f]{12}", c["fingerprint"])
        assert c["section"] == "paths"  # oasdiff's section is the spec area, not our Location.section


def test_fingerprints_unique_across_all_fixtures():
    fps = [c["fingerprint"] for pair in EXPECTED for c in load(pair)]
    assert len(fps) == len(set(fps))


def test_direction_specific_levels_for_enum_removal():
    by_rule = {c["id"]: c["level"] for c in load("enum-value-removed")}
    assert by_rule["request-parameter-enum-value-removed"] == 3   # ERR: clients may send the removed value
    assert by_rule["response-property-enum-value-removed"] == 1   # INFO: clients never receive it


def test_checks_listing_levels_use_words_not_numbers():
    checks = json.loads((FIX / "checks-changelog.json").read_text())
    assert len(checks) == 784 and len({c["id"] for c in checks}) == 784
    assert {c["level"] for c in checks} == {"error", "warning", "info"}
    by_id = {c["id"]: c for c in checks}
    for pair_findings in EXPECTED.values():
        for rule_id, level, *_ in pair_findings:
            word = {3: "error", 2: "warning", 1: "info"}[level]
            assert by_id[rule_id]["level"] == word  # default level == observed level for these rules


def test_fixtures_contain_no_absolute_paths():
    for f in FIX.glob("*.changelog.json"):
        assert "/Users/" not in f.read_text() and '"/private/' not in f.read_text()
