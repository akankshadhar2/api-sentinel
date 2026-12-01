"""Two OpenAPI specs in, classified changes out: the single-pair entry point (the demo's first stage).

    python -m api_sentinel.analysis analyze BASE REVISION [--llm impact --provider openai --model <id>]

Pipeline for one ad-hoc pair (the same components as the pilot dataset, so results are comparable):
    1. structural check (OpenAPI 3.x) and a copy of both specs into <out>/specs/
    2. oasdiff 1.39.0 `changelog` (pinned), raw output kept verbatim
    3. normalization into semantic changes (shared-schema grouping) and evidence resolution
    4. analysis records (analysis/records.py), then
         rules-v1 classifier            always (offline, deterministic)
         oasdiff severity baseline      always (reference only: the tool's own level, never ground truth)
         LLM impact reasoner (v3)       only with --llm impact (PAID: one request per contract change)
    5. hand-off for Workstream 2 (regression-test generation):
         changes.jsonl   one shared-schema ChangeRecord (api_sentinel.schemas) per affected operation
         impacts.jsonl   {"change_id", "impact"} rows: the format test_generation reads with impact.source: file
         handoff.json    manifest: spec paths, file names, schema versions

Nothing here is a gold label. Predictions are stored under ChangeRecord.attributes, never as gold_label.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Callable, Optional

from ..dataset.evidence import resolve_record
from ..dataset.normalize import _STATUS_RE, _PARAM_IN, _split_path, backtick_args, main_message, normalize_pair
from ..dataset.oasdiff_runner import METADATA_ONLY_RULES, changelog, check_version
from ..dataset.specs import SpecError, canonical_sha256, load_spec, validate_structure
from ..dataset.store import sha256_file
from ..dataset.taxonomy import area_of, load_catalog
from ..schemas import ChangeRecord
from ..schemas.change import SCHEMA_VERSION as CHANGE_SCHEMA_VERSION
from .baselines import BASELINE_VERSION, MAPPING
from .records import build_record
from .rules import RULESET_VERSION, classify, ruleset_fingerprint

ANALYZE_VERSION = "analyze-0.1"
HANDOFF_VERSION = "handoff-0.1"
OASDIFF_VERSION = "1.39.0"
CATALOG = Path("data/real/pilot/v0.1/oasdiff_checks.json")   # `oasdiff checks changelog` of 1.39.0, committed
IMPACT_PROMPT = ("impact_reasoning", "v3")                     # frozen (METHODOLOGY_FREEZE.md amendment A2)
PAIR_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_HEX12 = re.compile(r"^[0-9a-f]{12}$")

FindingsFn = Callable[[str, str, Path], list[dict]]   # (base_rel, revision_rel, cwd) -> oasdiff findings


class AnalyzeError(RuntimeError):
    pass


# =========================================================================== inputs

def _load_checked(path: Path) -> dict:
    if not path.is_file():
        raise AnalyzeError(f"{path}: file not found")
    try:
        doc = load_spec(path)
        if "swagger" in doc:
            raise SpecError("Swagger 2.0 is not supported here; convert to OpenAPI 3 first "
                            "(e.g. npx swagger2openapi)")
        validate_structure(doc, "openapi3")
    except SpecError as exc:
        raise AnalyzeError(f"{path}: {exc}") from None
    return doc


def _oasdiff(base_rel: str, revision_rel: str, cwd: Path) -> list[dict]:
    check_version(OASDIFF_VERSION)
    res = changelog(base_rel, revision_rel, cwd=cwd)
    (cwd.parent / "oasdiff_changelog.json").write_bytes(res.raw)   # verbatim tool output
    return res.findings


# =========================================================================== classification

def rules_result(record: dict) -> dict:
    r = classify(record)
    if r["prediction"] is None:
        return {"label": None, "abstain_reason": r["abstain_reason"]}
    return {"label": r["prediction"], "rule": r["rule"], "confidence": r["confidence"], "rationale": r["rationale"]}


def severity_result(change: dict) -> dict:
    """Reference baseline: oasdiff's maximum level over the change's findings, mapped ERR/WARN/INFO."""
    level = change.get("oasdiff_severity")
    return {"label": MAPPING.get(level), "oasdiff_level": level, "version": BASELINE_VERSION}


# LLM outcome status: accepted (validated output) | rejected (output failed validation or was truncated) |
# refused (model refusal) | error (API/client error) | skipped (--max-llm-calls reached)
LLM_STATUSES = ("accepted", "rejected", "refused", "error", "skipped")


def llm_outcome(pred: dict) -> dict:
    """Normalize one LLMImpactReasoner prediction. Only an accepted outcome carries an impact: the structured
    output is kept solely when the validator passed it, so unvalidated reasoning never reaches the hand-off."""
    details = pred.get("details") or {}
    structured = details.get("structured_output")
    if pred.get("predicted_label") and not pred.get("error") and structured is not None:
        status = "accepted"
    else:
        status = {"invalid_response": "rejected", "refusal": "refused"}.get(pred.get("error_kind"), "error")
    return {"status": status, "label": pred.get("predicted_label") if status == "accepted" else None,
            "confidence": pred.get("confidence") if status == "accepted" else None,
            "impact": structured if status == "accepted" else None,
            "error": pred.get("error"), "error_kind": pred.get("error_kind"),
            "validation_errors": details.get("validation_errors") or [],
            "raw_output": pred.get("raw_output"), "usage": pred.get("usage")}


def rejection_reason(llm: dict, limit: int = 180) -> str:
    """One-line reason for the report: the first validation error, else the error message."""
    errs = llm.get("validation_errors") or []
    text = errs[0] if errs else (llm.get("error") or llm["status"])
    text = text if len(text) <= limit else text[: limit - 1] + "…"
    return text + (f" (+{len(errs) - 1} more)" if len(errs) > 1 else "")


def final_label(rules: dict, llm: Optional[dict]) -> tuple[Optional[str], str]:
    if llm and llm.get("status") == "accepted" and llm.get("label"):
        return llm["label"], "llm_impact"
    if rules.get("label"):
        return rules["label"], "rules"
    return None, "unclassified"


# =========================================================================== export: analysis record -> ChangeRecord

def _location(rule: str, finding: dict, catalog: dict) -> tuple[dict, Optional[str]]:
    """Best-effort Location from the oasdiff finding (rule id + backticked arguments). Never guesses a value that
    is not in the message; returns (location, direction override or None)."""
    args = backtick_args(main_message(finding.get("text", "")))
    area = area_of(rule, catalog)
    loc: dict[str, Any] = {}
    if area == "security" or rule.startswith("api-security") or "security" in rule:
        return {"section": "security"}, "security"
    if area == "parameters" or "parameter" in rule:
        ins = [a for a in args if a in _PARAM_IN]
        loc["section"] = "parameter"
        if ins:
            loc["parameter_in"] = ins[0]
            i = args.index(ins[0])
            if i + 1 < len(args):
                loc["parameter_name"] = args[i + 1]
        return loc, None
    is_response = rule.startswith("response-")
    is_request = rule.startswith(("request-", "new-required-request", "new-optional-request"))
    if is_response:
        loc["section"] = "response"
        status = next((a for a in args if _STATUS_RE.match(a)), None)
        if status:
            loc["status"] = status
    elif is_request:
        loc["section"] = "requestBody"
    else:
        return loc, None
    # Only media-type rules name a media type as an argument (property paths like `items/tag` look similar).
    media = next((a for a in args if re.match(r"^[\w.+-]+/[\w.+*-]+$", a)), None) if "media-type" in rule else None
    if media:
        loc["media_type"] = media
    if "property" in rule or "properties" in rule:
        props = [a for a in args if not _STATUS_RE.match(a) and a != media]
        if props:
            segs = _split_path(props[0])
            if segs and all("[" not in s for s in segs):
                # oasdiff writes array items as an `items` segment (e.g. `items/tag` for a list of objects)
                loc["json_pointer"] = "".join("/items" if s == "items" else
                                              f"/properties/{s.replace('~', '~0').replace('/', '~1')}" for s in segs)
    return loc, None


def _direction(record: dict, override: Optional[str]) -> str:
    if record.get("direction") in ("request", "response"):
        return record["direction"]
    return override or "global"


def _side_value(record: dict, side: str) -> Any:
    ev = (record.get("evidence") or {}).get(side) or {}
    return ev.get("value") if ev.get("status") == "present" else None


def to_change_records(record: dict, change: dict, findings: list[dict], catalog: dict,
                      classification: dict) -> list[dict]:
    """One ChangeRecord per affected operation (Workstream 2 tests one operation at a time).

    change_id: the analysis change id when there is one operation, else '<analysis id>.<k>' (k = 1..n).
    attributes.analysis_change_id links every exported record back to its analysis record and impact.
    """
    ops = change["affected_operations"] or [{"method": None, "path": None, "raw_finding_id": change["raw_finding_ids"][0]}]
    out = []
    for k, op in enumerate(ops, start=1):
        idx = int(op["raw_finding_id"].rsplit("#r", 1)[1])
        f = findings[idx]
        loc, dir_override = _location(change["rule_id"], f, catalog)
        fp = f.get("fingerprint")
        rec = {
            "change_id": change["candidate_id"] if len(ops) == 1 else f"{change['candidate_id']}.{k}",
            "pair_id": change["pair_id"],
            "source": "oasdiff",
            "rule_id": change["rule_id"],
            "operation": ({"method": op["method"].upper(), "path": op["path"], "operation_id": op.get("operation_id")}
                          if op.get("method") and op.get("path") else None),
            "location": loc,
            "change_type": change["change_type"] or "other",
            "direction": _direction(record, dir_override),
            "before": _side_value(record, "base"),
            "after": _side_value(record, "revision"),
            "message": f.get("text") or (change["messages"][0] if change["messages"] else None),
            "tool_severity": change["oasdiff_severity"],
            "id_scheme": None,
            "oasdiff_fingerprint": fp if isinstance(fp, str) and _HEX12.match(fp) else None,
            "attributes": {
                "analysis_change_id": change["candidate_id"],
                "operation_index": k, "n_operations": len(ops),
                "raw_finding_id": op["raw_finding_id"],
                "location_source": "derived_from_oasdiff_message",
                "classification": classification,   # predictions, NOT gold labels
            },
        }
        out.append(ChangeRecord.model_validate(rec).model_dump(mode="json"))
    return out


# =========================================================================== main entry

def default_pair_id(base: Path, revision: Path) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{base.stem}-to-{revision.stem}").strip("-._") or "pair"
    return stem[:60]


def analyze_pair(base: Path, revision: Path, out_dir: Path, *, pair_id: Optional[str] = None,
                 reasoner: Any = None, llm_model: Optional[dict] = None, max_llm_calls: int = 25,
                 findings_fn: FindingsFn = _oasdiff, catalog_path: Path = CATALOG,
                 log: Callable[[str], None] = print) -> dict:
    """Analyze one spec pair into `out_dir` (must not exist yet). Returns the summary written to summary.json.

    `reasoner` is an object with .predict(record) (analysis.predictors.LLMImpactReasoner); None = rules only.
    `findings_fn` is injectable so tests can replay committed oasdiff fixtures without the binary.
    """
    from ..experiments.provenance import environment_info, git_info, iso, project_root, utc_now

    pair_id = pair_id or default_pair_id(base, revision)
    if not PAIR_ID_RE.match(pair_id):
        raise AnalyzeError(f"pair id {pair_id!r} must match {PAIR_ID_RE.pattern}")
    base_doc, rev_doc = _load_checked(base), _load_checked(revision)
    if out_dir.exists():
        raise AnalyzeError(f"{out_dir} already exists; choose another --out (outputs are never overwritten)")
    started = utc_now()
    specs = out_dir / "specs"
    specs.mkdir(parents=True)
    names = {"base": f"base{base.suffix or '.json'}", "revision": f"revision{revision.suffix or '.json'}"}
    shutil.copyfile(base, specs / names["base"])
    shutil.copyfile(revision, specs / names["revision"])

    root = project_root()
    catalog_file = catalog_path if catalog_path.is_absolute() else root / catalog_path
    catalog = load_catalog(str(catalog_file))
    findings = findings_fn(names["base"], names["revision"], specs)
    if not (out_dir / "oasdiff_changelog.json").exists():
        (out_dir / "oasdiff_changelog.json").write_text(json.dumps(findings, indent=1) + "\n")
    _, changes = normalize_pair(pair_id, "adhoc", pair_id, findings, base_doc, rev_doc, catalog)

    prov = {"oasdiff": {"raw_output_file": "oasdiff_changelog.json"},
            "base": {"ref": None, "commit_sha": None, "source_url": str(base), "analyzed_file": f"specs/{names['base']}"},
            "revision": {"ref": None, "commit_sha": None, "source_url": str(revision),
                         "analyzed_file": f"specs/{names['revision']}"}}
    # The prompt that actually runs (the reasoner's), so outputs never claim a version they did not use.
    rp = getattr(reasoner, "prompt", None)
    prompt_id = f"{rp.name}/{rp.version}" if rp is not None else "/".join(IMPACT_PROMPT)
    prompt_sha = getattr(rp, "sha256", None)
    records, results, exported, impacts = [], [], [], []
    n_llm = 0
    for c in changes:
        try:
            resolved = resolve_record(c, findings, base_doc, rev_doc)
        except Exception as exc:  # evidence is best effort; the record then says what is missing
            log(f"  ! evidence not resolved for {c['candidate_id']}: {exc.__class__.__name__}")
            resolved = None
        record = build_record(c, prov, resolved)
        metadata_only = c["rule_id"] in METADATA_ONLY_RULES
        rules = rules_result(record)
        llm = None
        if reasoner is not None and not metadata_only:
            if n_llm >= max_llm_calls:
                llm = {"status": "skipped", "label": None, "confidence": None, "impact": None,
                       "error": f"skipped: --max-llm-calls {max_llm_calls} reached", "error_kind": "skipped",
                       "validation_errors": [], "raw_output": None, "usage": None}
            else:
                n_llm += 1
                llm = llm_outcome(reasoner.predict(record))
        label, source = final_label(rules, llm)   # rules-v1 whenever the LLM output was not accepted
        # Concise LLM summary only: this dict is exported to Workstream 2 inside ChangeRecord.attributes.
        classification = {"label": label, "label_source": source, "rules": rules,
                          "severity_baseline": severity_result(c),
                          "llm_impact": None if llm is None else {k: llm[k] for k in ("status", "label", "confidence",
                                                                                      "error")}}
        row = {"change_id": c["candidate_id"], "rule_id": c["rule_id"], "change_type": c["change_type"],
               "direction": record["direction"], "scope": "metadata" if metadata_only else "contract",
               "operations": [f"{o['method']} {o['path']}" for o in c["affected_operations"] if o.get("method")],
               "description": record["change_description"], "evidence_missing": record["missing"],
               **classification, "impact": (llm or {}).get("impact"),
               "llm_diagnostics": None if llm is None else {k: llm[k] for k in ("error_kind", "validation_errors",
                                                                               "raw_output", "usage")}}
        records.append(record)
        results.append(row)
        if metadata_only:
            continue   # api-version / tag changes: nothing to test
        exp = to_change_records(record, c, findings, catalog, classification)
        exported.extend(exp)
        if llm is not None:
            for e in exp:
                impacts.append({"change_id": e["change_id"], "analysis_change_id": c["candidate_id"],
                                # impact is non-null only for validator-accepted output (llm_outcome)
                                "impact": llm["impact"] if llm["status"] == "accepted" else None,
                                "status": llm["status"], "predicted_label": llm["label"],
                                "error": llm["error"], "error_kind": llm["error_kind"],
                                "validation_errors": llm["validation_errors"], "raw_output": llm["raw_output"],
                                "usage": llm["usage"]})

    def jsonl(name: str, rows: list[dict]) -> None:
        (out_dir / name).write_text("".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows))

    jsonl("analysis_records.jsonl", records)
    jsonl("results.jsonl", results)
    jsonl("changes.jsonl", exported)
    if reasoner is not None:
        jsonl("impacts.jsonl", impacts)

    handoff = {
        "handoff_version": HANDOFF_VERSION,
        "pair_id": pair_id,
        "paths_relative_to": "this file's directory",
        "base_spec": f"specs/{names['base']}",
        "revision_spec": f"specs/{names['revision']}",
        "changes": "changes.jsonl",
        "change_schema": f"api_sentinel.schemas.ChangeRecord {CHANGE_SCHEMA_VERSION}",
        "impacts": "impacts.jsonl" if reasoner is not None else None,
        "impact_schema": f"{prompt_id} structured output (impact-output-1)" if reasoner is not None else None,
        "n_changes": len(exported),
        "notes": ["one ChangeRecord per affected operation; attributes.analysis_change_id links records that "
                  "come from the same semantic change",
                  "attributes.classification holds predictions (rules / LLM / oasdiff severity), never gold labels"],
    }
    (out_dir / "handoff.json").write_text(json.dumps(handoff, indent=2) + "\n")

    counts: dict[str, int] = {}
    for r in results:
        if r["scope"] == "contract":
            counts[r["label"] or "UNCLASSIFIED"] = counts.get(r["label"] or "UNCLASSIFIED", 0) + 1
    summary = {
        "analyze_version": ANALYZE_VERSION, "pair_id": pair_id,
        "started_at": iso(started), "finished_at": iso(utc_now()),
        "inputs": {side: {"path": str(p), "sha256": sha256_file(p), "canonical_sha256": canonical_sha256(d)}
                   for side, p, d in (("base", base, base_doc), ("revision", revision, rev_doc))},
        "oasdiff": {"version": OASDIFF_VERSION, "n_findings": len(findings),
                    "catalog": str(catalog_path), "catalog_sha256": sha256_file(catalog_file)},
        "n_semantic_changes": len(changes),
        "n_contract_changes": sum(r["scope"] == "contract" for r in results),
        "n_exported_change_records": len(exported),
        "labels": dict(sorted(counts.items())),
        "rules": {"version": RULESET_VERSION, "sha256": ruleset_fingerprint()},
        "llm": None if reasoner is None else {
            "prompt": prompt_id, "prompt_sha256": prompt_sha, "model": {k: (llm_model or {}).get(k) for k in ("provider", "name")},
            "n_calls": n_llm, "max_llm_calls": max_llm_calls,
            "outcomes": {st: sum(1 for r in results if (r["llm_impact"] or {}).get("status") == st)
                         for st in LLM_STATUSES}},
        "git": git_info(root), "environment": environment_info(),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out_dir / "report.md").write_text(render_report(summary, results))
    return summary


# =========================================================================== report

def render_report(summary: dict, results: list[dict]) -> str:
    lines = [f"# API change report: {summary['pair_id']}", "",
             f"- Base: `{summary['inputs']['base']['path']}`",
             f"- Revision: `{summary['inputs']['revision']['path']}`",
             f"- oasdiff {summary['oasdiff']['version']}: {summary['oasdiff']['n_findings']} findings -> "
             f"{summary['n_contract_changes']} contract changes",
             f"- Labels: " + (", ".join(f"{k} {v}" for k, v in summary["labels"].items()) or "none"),
             _llm_header(summary.get("llm")),
             "- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff "
             "severity column is the tool's own level, shown for reference only. None of these are gold labels.", "",
             "| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |",
             "|---|---|---|---|---|---|---|---|"]
    contract = [r for r in results if r["scope"] == "contract"]
    order = {"BREAKING": 0, "POTENTIALLY_BREAKING": 1, "NON_BREAKING": 2, None: 3}
    contract.sort(key=lambda r: (order.get(r["label"], 3), r["change_id"]))
    for i, r in enumerate(contract, 1):
        ops = ", ".join(r["operations"][:3]) + (f" (+{len(r['operations']) - 3})" if len(r["operations"]) > 3 else "")
        desc = (r["description"][0] if r["description"] else r["rule_id"]).replace("|", "\\|")
        rules = r["rules"].get("label") or f"abstained ({r['rules'].get('abstain_reason')})"
        lines.append(f"| {i} | {desc} | {ops} | **{r['label'] or 'UNCLASSIFIED'}** | {r['label_source']} | "
                     f"{rules} | {_llm_cell(r['llm_impact'])} | {r['severity_baseline']['label']} |")
    impacts = [r for r in contract if r.get("impact")]
    if impacts:
        lines += ["", "## Client impact (LLM impact reasoner)", ""]
        for r in impacts:
            imp = r["impact"]
            lines += [f"### {r['change_id']}: {imp['compatibility_assessment']} ({imp['confidence']})", "",
                      f"- What changed: {imp['what_changed']['statement']}"]
            for b in imp.get("failing_behaviors", [])[:3]:
                lines.append(f"- Fails ({b['likelihood']}, {b['evidence_basis']}): {b['failure_mode']}")
            for m in imp.get("missing_context", [])[:2]:
                lines.append(f"- Missing context: {m}")
            lines.append("")
    failed = [r for r in contract if r["llm_impact"] and r["llm_impact"]["status"] != "accepted"]
    if failed:
        lines += ["", "## LLM impact not used", "",
                  "These changes fell back to rules-v1. No LLM impact was passed to test generation for them "
                  "(impact: null). Raw output and all validation errors are in results.jsonl / impacts.jsonl.", ""]
        for r in failed:
            diag = r.get("llm_diagnostics") or {}
            lines.append(f"- `{r['change_id']}` ({r['llm_impact']['status']}): "
                         f"{rejection_reason({**r['llm_impact'], **diag})}")
    meta = [r for r in results if r["scope"] == "metadata"]
    if meta:
        lines += ["", f"Metadata-only changes (not classified or exported): "
                      + ", ".join(sorted({r['rule_id'] for r in meta}))]
    return "\n".join(lines) + "\n"


def _llm_header(llm: Optional[dict]) -> str:
    if not llm:
        return "- LLM impact reasoning: not run (rules only)"
    m = llm.get("model") or {}
    counts = ", ".join(f"{v} {k}" for k, v in (llm.get("outcomes") or {}).items() if v) or "no calls"
    return (f"- LLM impact reasoning: attempted ({llm['prompt']}, {m.get('provider')}/{m.get('name')}): "
            f"{counts}")


def _llm_cell(llm: Optional[dict]) -> str:
    if llm is None:
        return "not run"
    if llm["status"] == "accepted":
        return f"accepted: {llm['label']}"
    return {"rejected": "rejected (failed validation)", "refused": "refused by model",
            "skipped": "skipped (call cap)"}.get(llm["status"], "error")
