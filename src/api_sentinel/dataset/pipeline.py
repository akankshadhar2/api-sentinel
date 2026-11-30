"""Pilot collection pipeline: discover -> collect -> report.

- `discover` freezes the candidate versions (tags or monthly snapshots, with commit and object SHAs) into
  selection.json. Collection only ever uses that frozen list, so new upstream releases never change a rerun.
- `collect` walks consecutive version pairs NEWEST FIRST per identity and stops after `max_included` included
  pairs or `max_candidates` examined pairs. Every examined pair is logged, included or excluded with a reason.
- Outputs are written idempotently (store.py): reruns leave identical files untouched and refuse to
  overwrite different content unless --force.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import yaml

from . import github as gh
from .models import (
    AnnotationRow, CandidateVersion, CollectionLogRow, IdentitySelection, PilotConfig, ProvenanceManifest,
    SemanticChange, Selection, SourceConfig,
)
from .normalize import normalize_pair
from .oasdiff_runner import METADATA_ONLY_RULES, OasdiffError, changelog, check_version, checks_catalog
from .preprocess import PreprocessError, bundle_redocly, convert_swagger2openapi
from .specs import SpecError, canonical_sha256, duplicate_status, load_spec, validate_structure
from .store import (
    ConflictError, dumps, gz, read_jsonl_gz, sha256_bytes, sha256_file, write_bytes, write_gz_bytes, write_json,
    write_jsonl, write_jsonl_gz, write_text,
)
from .taxonomy import load_catalog

Log = Callable[[str], None]
LOG_COLUMNS = list(CollectionLogRow.model_fields)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", text.lower()).strip("-")


def load_config(path: Path) -> PilotConfig:
    return PilotConfig.model_validate(yaml.safe_load(path.read_text()))


def selection_rule(src: SourceConfig) -> str:
    if src.history == "release":
        return (f"Release tags matching /{src.tag_pattern}/, sorted numerically; the newest {src.max_candidates + 1} "
                f"tags are frozen; consecutive pairs examined newest-first until {src.max_included} are included "
                f"or {src.max_candidates} examined.")
    return (f"Monthly snapshots: the last commit touching {src.spec_path} before the first day of the following month, "
            f"for months {', '.join(src.months)}; consecutive pairs examined newest-first.")


# =========================================================================== discover

def discover(cfg: PilotConfig, root: Path, *, force: bool = False, log: Log = print) -> Selection:
    idents = []
    for src in cfg.sources:
        versions: list[CandidateVersion] = []
        if src.history == "release":
            rx = re.compile(src.tag_pattern or ".*")
            tags = sorted(((n, s) for n, s in gh.list_tags(src.repo) if rx.fullmatch(n)), key=lambda t: gh.version_key(t[0]))
            for name, sha in tags[-(src.max_candidates + 1):]:
                obj = gh.object_sha(src.repo, sha, src.spec_path)
                if obj is None:
                    log(f"  {src.identity}: {src.spec_path} absent at tag {name}; skipped")
                    continue
                versions.append(CandidateVersion(ref=name, ref_type="tag", commit_sha=sha,
                                                 commit_date=gh.commit_info(src.repo, sha)["date"], object_sha=obj))
        else:
            for month in src.months:
                y, m = map(int, month.split("-"))
                until = f"{y + (m == 12):04d}-{(m % 12) + 1:02d}-01T00:00:00Z"
                c = gh.last_commit_touching(src.repo, src.spec_path, until)
                if c is None:
                    log(f"  {src.identity}: no commit touching {src.spec_path} before {until}; skipped")
                    continue
                obj = gh.object_sha(src.repo, c["sha"], src.spec_path)
                versions.append(CandidateVersion(ref=month, ref_type="monthly_snapshot", commit_sha=c["sha"],
                                                 commit_date=c["date"], object_sha=obj))
        log(f"  {src.identity}: {len(versions)} candidate versions frozen")
        idents.append(IdentitySelection(identity=src.identity, versions=versions, rule=selection_rule(src)))
    sel = Selection(dataset=cfg.dataset, version=cfg.version, discovered_at=now_iso(), identities=idents)
    write_json(root / "selection.json", sel.model_dump(), force=force)
    return sel


# =========================================================================== fetch & prepare one version

def prepare_version(src: SourceConfig, v: CandidateVersion, root: Path, cfg: PilotConfig, log: Log) -> dict:
    """Fetch (cached, checksum-verified), preprocess and validate one version. Returns SpecVersion fields + doc."""
    vdir = root / "specs" / src.identity / slug(v.ref)
    fetch_meta_path = vdir / "fetch.json"
    if src.spec_kind == "file":
        original = vdir / "original" / Path(src.spec_path).name
        download_url = f"https://api.github.com/repos/{src.repo}/contents/{src.spec_path}?ref={v.commit_sha}"
    else:
        original = vdir / "source.tar.gz"
        download_url = f"https://api.github.com/repos/{src.repo}/tarball/{v.commit_sha}"

    meta = json.loads(fetch_meta_path.read_text()) if fetch_meta_path.exists() else None
    if meta and original.exists() and sha256_file(original) == meta["original_sha256"]:
        pass  # cached and verified
    else:
        data = gh.download_file(src.repo, v.commit_sha, src.spec_path) if src.spec_kind == "file" \
            else gh.download_tarball(src.repo, v.commit_sha)
        write_bytes(original, data, force=True)  # cache only; provenance pins the checksum
        meta = {"retrieved_at": now_iso(), "original_sha256": sha256_bytes(data), "original_size": len(data),
                "download_url": download_url}
        fetch_meta_path.write_text(dumps(meta))
        if src.spec_kind == "directory":
            n = gh.extract_subtree(data, src.spec_path, vdir / "source")
            log(f"    extracted {n} source files for {src.identity}@{v.ref}")

    steps, analyzed = [], original
    validation: dict = {}
    for p in src.preprocessing:
        if p.kind == "bundle_redocly":
            out = vdir / "bundled.json"
            if not out.exists():
                steps_d = bundle_redocly(vdir / "source" / src.spec_path, p.entry, out, cfg.tools.redocly_cli)
            else:
                steps_d = json.loads((vdir / "bundle.step.json").read_text())
            (vdir / "bundle.step.json").write_text(dumps(steps_d))
            steps.append(steps_d)
            analyzed = out
        elif p.kind == "convert_swagger2openapi":
            validation["original"] = validate_structure(load_spec(analyzed), "swagger2")
            out = vdir / "converted.json"
            if not out.exists():
                steps_d = convert_swagger2openapi(analyzed, out, cfg.tools.swagger2openapi)
            else:
                steps_d = json.loads((vdir / "convert.step.json").read_text())
            (vdir / "convert.step.json").write_text(dumps(steps_d))
            steps.append(steps_d)
            analyzed = out

    doc = load_spec(analyzed)
    validation["analyzed"] = validate_structure(doc, "openapi3")
    return {
        "fields": {
            "ref": v.ref, "ref_type": v.ref_type, "commit_sha": v.commit_sha, "commit_date": v.commit_date,
            "path": src.spec_path, "object_sha": v.object_sha,
            "source_url": f"https://github.com/{src.repo}/{'blob' if src.spec_kind == 'file' else 'tree'}/{v.commit_sha}/{src.spec_path}",
            "download_url": meta["download_url"], "retrieved_at": meta["retrieved_at"],
            "original_sha256": meta["original_sha256"], "original_size": meta["original_size"],
            "preprocessing": steps,
            "analyzed_file": str(analyzed.relative_to(root)),
            "analyzed_sha256": sha256_file(analyzed),
            "canonical_sha256": canonical_sha256(doc),
            "spec_version": validation["analyzed"]["spec_version"],
            "info_version": str((doc.get("info") or {}).get("version")) if doc.get("info") else None,
            "validation": validation,
        },
        "doc": doc,
        "analyzed_rel_to_specs": str(analyzed.relative_to(root / "specs")),
    }


# =========================================================================== collect

def collect(cfg: PilotConfig, root: Path, *, force: bool = False, only: Optional[list[str]] = None,
            log: Log = print) -> list[dict]:
    check_version(cfg.tools.oasdiff)
    sel = Selection.model_validate_json((root / "selection.json").read_text())
    write_bytes(root / "oasdiff_checks.json", checks_catalog(), force=force)
    catalog = load_catalog(str(root / "oasdiff_checks.json"))
    by_id = {s.identity: s for s in sel.identities}
    log_rows: list[dict] = []
    status_counts: Counter = Counter()

    for src in cfg.sources:
        if only and src.identity not in only:
            continue
        isel = by_id[src.identity]
        vs = isel.versions
        included = examined = 0
        log(f"== {src.identity} ({len(vs)} frozen versions)")
        for i in range(len(vs) - 1, 0, -1):
            if included >= src.max_included or examined >= src.max_candidates:
                break
            examined += 1
            b, r = vs[i - 1], vs[i]
            pair_id = slug(f"{src.identity}--{b.ref}--{r.ref}")
            row = {"api_identity": src.identity, "vendor": src.vendor, "pair_id": pair_id,
                   "base_ref": b.ref, "base_commit": b.commit_sha, "revision_ref": r.ref,
                   "revision_commit": r.commit_sha, "n_raw_findings": None, "n_semantic_changes": None, "detail": ""}

            def exclude(reason: str, detail: str = "") -> None:
                log_rows.append({**row, "status": "excluded", "reason": reason, "detail": detail})
                status_counts[reason] += 1
                log(f"  - {pair_id}: excluded ({reason}{': ' + detail if detail else ''})")

            dup = duplicate_status({"object_sha": b.object_sha}, {"object_sha": r.object_sha})
            if dup:
                exclude(dup, "same git object at both revisions")
                continue
            try:
                pb = prepare_version(src, b, root, cfg, log)
                pr = prepare_version(src, r, root, cfg, log)
            except (SpecError, PreprocessError, gh.GitHubError) as exc:
                exclude("invalid_or_unfetchable_spec", str(exc)[:300])
                continue
            dup = duplicate_status(pb["fields"], pr["fields"])
            if dup:
                exclude(dup, "canonical JSON identical" if dup == "semantically_identical" else "")
                continue
            try:
                res = changelog(pb["analyzed_rel_to_specs"], pr["analyzed_rel_to_specs"], cwd=root / "specs",
                                extra_args=src.oasdiff_args)
            except OasdiffError as exc:
                exclude("oasdiff_failed", str(exc)[:300])
                continue
            if not res.findings:
                exclude("no_findings", "spec changed but oasdiff reports no API change (documentation only)")
                continue
            if all(f.get("id") in METADATA_ONLY_RULES for f in res.findings):
                exclude("metadata_only", "only " + ", ".join(sorted({f['id'] for f in res.findings})))
                continue

            raw_path = root / "raw_findings" / f"{pair_id}.oasdiff.json.gz"
            write_gz_bytes(raw_path, res.raw, force=force)  # verbatim stdout, losslessly compressed
            raw_rows, changes = normalize_pair(pair_id, src.vendor, src.identity, res.findings, pb["doc"], pr["doc"], catalog)
            for c in changes:
                SemanticChange.model_validate(c)
            write_jsonl_gz(root / "raw_findings" / f"{pair_id}.index.jsonl.gz", raw_rows, force=force)
            write_jsonl_gz(root / "candidate_changes" / f"{pair_id}.jsonl.gz", changes, force=force)

            lic = gh.license_evidence(src.repo, r.commit_sha)
            if lic["spdx"] != src.expected_license:
                raise RuntimeError(f"{src.repo}: license {lic['spdx']} != expected {src.expected_license}")
            levels = Counter({1: "INFO", 2: "WARN", 3: "ERR"}[f["level"]] for f in res.findings)
            n_grouped = sum(1 for c in changes if len(c["raw_finding_ids"]) > 1)
            manifest = ProvenanceManifest(
                pair_id=pair_id, dataset=cfg.dataset, dataset_version=cfg.version, vendor=src.vendor,
                api_identity=src.identity, split_group=src.vendor, repo=src.repo, history_type=src.history,
                selection_rule=isel.rule, base=pb["fields"], revision=pr["fields"], license=lic,
                oasdiff={"version": cfg.tools.oasdiff, "command": res.command, "exit_code": res.exit_code,
                         "runtime_s": res.runtime_s, "raw_output_file": str(raw_path.relative_to(root)),
                         "raw_output_sha256": sha256_bytes(res.raw), "raw_output_gz_sha256": sha256_bytes(gz(res.raw)),
                         "n_findings": len(res.findings),
                         "by_level": dict(sorted(levels.items()))},
                normalization={"n_semantic_changes": len(changes), "n_grouped_changes": n_grouped,
                               "n_needs_manual_review": sum(c["needs_manual_review"] for c in changes),
                               "n_metadata_scope": sum(c["candidate_scope"] == "metadata" for c in changes),
                               "candidate_file": f"candidate_changes/{pair_id}.jsonl.gz",
                               "raw_index_file": f"raw_findings/{pair_id}.index.jsonl.gz"},
                inclusion={"included": True, "reason": None},
            )
            write_json(root / "provenance" / f"{pair_id}.json", manifest.model_dump(), force=force)
            log_rows.append({**row, "status": "included", "reason": "included", "n_raw_findings": len(res.findings),
                             "n_semantic_changes": len(changes), "detail": ""})
            included += 1
            status_counts["included"] += 1
            log(f"  + {pair_id}: {len(res.findings)} raw findings -> {len(changes)} semantic changes "
                f"(oasdiff {res.runtime_s:.2f}s)")

    if not only:
        write_collection_log(root, log_rows, force=force)
        included_ids = {r["pair_id"] for r in log_rows if r["status"] == "included"}
        stale = [p for d in ("provenance", "raw_findings", "candidate_changes") for p in sorted((root / d).glob("*"))
                 if output_pair_id(p.name) not in included_ids]
        if stale and not force:
            raise ConflictError(f"{len(stale)} output files belong to pairs that are no longer included "
                                f"(e.g. {stale[0]}); re-run with --force to remove them")
        for p in stale:
            p.unlink()
            log(f"  removed stale output {p.relative_to(root)}")
    log(f"Done: {dict(status_counts)}")
    return log_rows


OUTPUT_SUFFIXES = (".oasdiff.json.gz", ".index.jsonl.gz", ".jsonl.gz", ".json")


def output_pair_id(filename: str) -> str:
    """Pair ID from an output file name. Pair IDs contain dots (e.g. 2.10.0), so strip known suffixes only."""
    for suffix in OUTPUT_SUFFIXES:
        if filename.endswith(suffix):
            return filename[: -len(suffix)]
    return filename


def write_collection_log(root: Path, rows: list[dict], *, force: bool = False) -> str:
    for r in rows:
        CollectionLogRow.model_validate(r)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=LOG_COLUMNS, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in LOG_COLUMNS})
    return write_text(root / "COLLECTION_LOG.csv", buf.getvalue(), force=force)


# =========================================================================== report & annotation template

def load_candidates(root: Path) -> list[dict]:
    out = []
    for f in sorted((root / "candidate_changes").glob("*.jsonl.gz")):
        out += read_jsonl_gz(f)
    return out


def annotation_rows(candidates: list[dict]) -> list[dict]:
    rows = []
    for c in candidates:
        if c["candidate_scope"] != "contract":
            continue  # documentation-only findings are kept in candidate_changes but not queued for annotation
        ops = [f"{o['method']} {o['path']}" for o in c["affected_operations"]]
        rows.append(AnnotationRow(
            candidate_id=c["candidate_id"], pair_id=c["pair_id"], api_identity=c["api_identity"], vendor=c["vendor"],
            rule_id=c["rule_id"], change_type=c["change_type"], direction=c["direction"], messages=c["messages"][:3],
            n_distinct_messages=len(c["messages"]),
            affected_operations=ops[:20], n_affected_operations=len(ops),
            auto_evidence=c["evidence"], needs_manual_review=c["needs_manual_review"],
            review_reasons=c["review_reasons"],
        ).model_dump())
    return rows


def write_annotation_template(root: Path, *, force: bool = False) -> int:
    rows = annotation_rows(load_candidates(root))
    write_jsonl(root / "annotations" / "annotation_template.jsonl", rows, force=force)
    cols = list(AnnotationRow.model_fields)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: (" | ".join(v) if isinstance(v, list) else json.dumps(v, sort_keys=True) if isinstance(v, dict)
                        else "" if v is None else v) for k, v in r.items()})
    write_text(root / "annotations" / "annotation_template.csv", buf.getvalue(), force=force)
    return len(rows)


def build_stats(root: Path) -> dict:
    cands = load_candidates(root)
    manifests = [json.loads(p.read_text()) for p in sorted((root / "provenance").glob("*.json"))]
    log = list(csv.DictReader((root / "COLLECTION_LOG.csv").open()))
    per_pair = {}
    for m in manifests:
        pc = [c for c in cands if c["pair_id"] == m["pair_id"]]
        per_pair[m["pair_id"]] = {
            "api_identity": m["api_identity"], "base": m["base"]["ref"], "revision": m["revision"]["ref"],
            "raw_findings": m["oasdiff"]["n_findings"], "semantic_changes": len(pc),
            "grouped_changes": sum(1 for c in pc if len(c["raw_finding_ids"]) > 1),
            "needs_manual_review": sum(c["needs_manual_review"] for c in pc),
            "oasdiff_runtime_s": m["oasdiff"]["runtime_s"],
            "preprocess_runtime_s": round(sum(s["runtime_s"] for side in ("base", "revision")
                                              for s in m[side]["preprocessing"]), 3),
            "by_level": m["oasdiff"]["by_level"],
        }
    fanout = [{"candidate_id": c["candidate_id"], "rule_id": c["rule_id"],
               "component": c["evidence"]["shared_declaration"]["component"],
               "relative_path": c["evidence"]["shared_declaration"]["relative_path"],
               "n_findings": len(c["raw_finding_ids"])}
              for c in cands if len(c["raw_finding_ids"]) > 1]
    by_identity = defaultdict(lambda: {"pairs": 0, "raw_findings": 0, "semantic_changes": 0})
    for p in per_pair.values():
        d = by_identity[p["api_identity"]]
        d["pairs"] += 1
        d["raw_findings"] += p["raw_findings"]
        d["semantic_changes"] += p["semantic_changes"]
    return {
        "generated_at": now_iso(),
        "totals": {
            "identities": len(by_identity), "vendors": len({m["vendor"] for m in manifests}),
            "pairs_included": len(manifests),
            "pairs_excluded": sum(1 for r in log if r["status"] == "excluded"),
            "raw_findings": sum(p["raw_findings"] for p in per_pair.values()),
            "semantic_changes": len(cands),
            "grouped_changes": len(fanout),
            "needs_manual_review": sum(c["needs_manual_review"] for c in cands),
            "contract_scope_changes": sum(c["candidate_scope"] == "contract" for c in cands),
            "metadata_scope_changes": sum(c["candidate_scope"] == "metadata" for c in cands),
        },
        "contract_scope_by_identity": dict(Counter(c["api_identity"] for c in cands if c["candidate_scope"] == "contract")),
        "contract_scope_severity": dict(Counter(c["oasdiff_severity"] for c in cands if c["candidate_scope"] == "contract")),
        "exclusions_by_reason": dict(Counter(r["reason"] for r in log if r["status"] == "excluded")),
        "by_identity": dict(sorted(by_identity.items())),
        "per_pair": per_pair,
        "change_type": dict(Counter(str(c["change_type"]) for c in cands).most_common()),
        "direction": dict(Counter(c["direction"] for c in cands).most_common()),
        "oasdiff_severity_semantic": dict(Counter(c["oasdiff_severity"] for c in cands).most_common()),
        "review_reasons": dict(Counter(r for c in cands for r in c["review_reasons"]).most_common()),
        "grouping_confidence": dict(Counter(c["grouping"]["confidence"] for c in cands).most_common()),
        "shared_schema_fanout": fanout,
    }


def report(root: Path, *, force: bool = False, log: Log = print) -> dict:
    n = write_annotation_template(root, force=force)
    stats = build_stats(root)
    write_json(root / "stats.json", stats, force=force)
    log(f"annotation template: {n} rows; stats: {stats['totals']}")
    return stats
