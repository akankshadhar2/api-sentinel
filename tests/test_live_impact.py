"""LIVE, PAID check of the impact reasoner through `analyze` (real OpenAI calls). Skipped by default.

Run it explicitly (about 4 requests, a few cents):
    API_SENTINEL_LIVE_LLM=1 python -m pytest -q tests/test_live_impact.py

Needs OPENAI_API_KEY in .env and oasdiff 1.39.0. Model and prompt can be overridden with
API_SENTINEL_LIVE_MODEL / API_SENTINEL_LIVE_PROMPT (default gpt-4.1-2025-04-14 / v3).
"""

import json
import os
import re

import pytest

from conftest import REPO_ROOT

LIVE = os.environ.get("API_SENTINEL_LIVE_LLM") == "1"
pytestmark = pytest.mark.skipif(not LIVE, reason="live LLM test; set API_SENTINEL_LIVE_LLM=1 to run (paid)")

MODEL = os.environ.get("API_SENTINEL_LIVE_MODEL", "gpt-4.1-2025-04-14")
PROMPT = os.environ.get("API_SENTINEL_LIVE_PROMPT", "v3")
SPECS = REPO_ROOT / "tests" / "fixtures" / "specs"
CASES = {  # fixture -> a label the LLM must be allowed to give (descriptive; the validator is the hard check)
    "endpoint-removed": "BREAKING",
    "param-optional-to-required": "BREAKING",
    "response-property-removed": "POTENTIALLY_BREAKING",
    "endpoint-added": "NON_BREAKING",
}


@pytest.mark.parametrize("fixture", sorted(CASES))
def test_live_impact_is_accepted(fixture, tmp_path):
    from api_sentinel.analysis.cli import main

    out = tmp_path / fixture
    code = main(["analyze", str(SPECS / fixture / "base.yaml"), str(SPECS / fixture / "revision.yaml"),
                 "--pair-id", fixture, "--llm", "impact", "--provider", "openai", "--model", MODEL,
                 "--prompt-version", PROMPT, "--out", str(out)])
    assert code == 0
    s = json.loads((out / "summary.json").read_text())
    assert s["llm"]["n_calls"] >= 1 and s["llm"]["prompt"] == f"impact_reasoning/{PROMPT}"
    rows = [json.loads(x) for x in (out / "results.jsonl").read_text().splitlines()]
    for r in (x for x in rows if x["scope"] == "contract"):
        diag = r["llm_diagnostics"]
        assert diag["usage"]["model"].startswith(MODEL.split("-20")[0]), "a real call was made"
        assert r["llm_impact"]["status"] == "accepted", diag["validation_errors"] or r["llm_impact"]["error"]
        imp = r["impact"]
        assert imp["what_changed"]["statement"] and imp["direct_evidence"]
        assert r["label_source"] == "llm_impact" and r["label"] == imp["compatibility_assessment"]
        for b in imp["failing_behaviors"]:
            if b["likelihood"] == "affects_all_clients_using_it":
                assert b["evidence_basis"] == "direct_specification_evidence"
        strict = json.dumps([imp["what_changed"], imp["failing_behaviors"], imp["direct_evidence"]])
        assert not re.search(r"\b[45]\d\d\b", strict), "unsupported runtime status codes in direct claims"
    assert CASES[fixture] in {r["label"] for r in rows if r["scope"] == "contract"}
