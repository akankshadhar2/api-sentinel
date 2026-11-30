"""Semantic-change quality audit: deterministic selection of records for MANUAL inspection.

This module selects records and computes descriptive flags. It does not judge correctness.
Every audit column (`audit_*`) is written empty, to be filled by a human.

Output (default data/real/pilot/v0.1/audit/):
    semantic_change_audit.jsonl / .csv   one row per selected record, all categories it belongs to
    audit_summary.json                   population counts per category and the selection counts
"""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from .sampling import _api_pair_order, csv_text, h, interleave, load_config, load_dataset, side_status, split_pool
from .store import dumps, write_jsonl, write_text

AUDIT_VERSION = "pilot-audit-0.1"

# Expected before/after status per change type (element level; statuses from sampling.side_status).
MODIFICATION = {"property_type_changed", "constraint_tightened", "constraint_relaxed", "property_became_optional",
                "property_became_required", "enum_value_added", "enum_value_removed"}
ADDITION = {"optional_property_added", "required_property_added", "optional_parameter_added",
            "required_parameter_added"}
REMOVAL = {"property_removed", "parameter_removed"}

AUDIT_BLANKS = {
    "audit_grouping_correct": "",        # yes | no | unclear | n/a
    "audit_before_after_correct": "",    # yes | no | unclear | n/a
    "audit_change_type_correct": "",     # yes | no | unclear
    "audit_direction_correct": "",       # yes | no | unclear
    "audit_affected_operations_complete": "",
    "audit_notes": "",
    "auditor": "",
    "audited_at": "",
}


def before_after_flags(c: dict) -> list[str]:
    """Descriptive (not verified) signals that before/after extraction may be ambiguous or wrong."""
    e, ct, flags = c["evidence"], c["change_type"], []
    b, r = side_status(e, "base"), side_status(e, "revision")
    if ct in MODIFICATION and (b != "present" or r != "present"):
        flags.append("modification_missing_side")
    if ct in ADDITION and not (b == "not_found" and r == "present"):
        flags.append("addition_unexpected_sides")
    if ct in REMOVAL and not (b == "present" and r == "not_found"):
        flags.append("removal_unexpected_sides")
    if b == r == "present" and e.get("base_value") == e.get("revision_value"):
        flags.append("identical_before_after")
    if "ambiguous_resolution" in c["review_reasons"]:
        flags.append("ambiguous_resolution")
    return flags


def n_ops(c: dict) -> int:
    return len({(o["method"], o["path"]) for o in c["affected_operations"]})


def memberships(c: dict, cfg: dict) -> list[str]:
    m = []
    if c["grouping"]["method"] == "shared_component" and n_ops(c) >= 2:
        m.append("shared_fanout")
    if c["needs_manual_review"]:
        m.append("uncertain_normalization")
    if len(c["raw_finding_ids"]) >= 2:
        m.append("multi_raw_grouped")
    if c["grouping"]["method"] == "singleton":
        m.append("not_grouped")
    if before_after_flags(c):
        m.append("ambiguous_before_after")
    if not c["needs_manual_review"]:
        m.append("ordinary")
    return m


def fanout_bin(c: dict, bins: list[list[int]]) -> str:
    k = n_ops(c)
    for lo, hi in bins:
        if lo <= k <= hi:
            return f"{lo}-{hi}"
    return "other"


def select(pool: list[dict], cfg: dict, seed: int) -> list[tuple[str, str, dict]]:
    """Returns [(category, sub_stratum, record)] with each record selected at most once."""
    a = cfg["audit"]
    taken: set[str] = set()
    picks: list[tuple[str, str, dict]] = []

    def take(category: str, sub: str, records: list[dict], k: int, purpose: str) -> None:
        avail = [c for c in records if c["candidate_id"] not in taken]
        for c in _api_pair_order(avail, seed, purpose)[:k]:
            taken.add(c["candidate_id"])
            picks.append((category, sub, c))

    mem = {c["candidate_id"]: memberships(c, cfg) for c in pool}
    in_cat = lambda cat: [c for c in pool if cat in mem[c["candidate_id"]]]  # noqa: E731

    by_bin = defaultdict(list)
    for c in in_cat("shared_fanout"):
        by_bin[fanout_bin(c, a["fanout_bins"])].append(c)
    for b in sorted(by_bin, key=lambda s: int(s.split("-")[0])):
        take("shared_fanout", f"fanout_ops_{b}", by_bin[b], a["per_fanout_bin"], f"audit:fan:{b}")

    reasons = sorted({r for c in pool for r in c["review_reasons"]})
    for r in reasons:
        take("uncertain_normalization", r, [c for c in pool if r in c["review_reasons"]], a["per_review_reason"],
             f"audit:unc:{r}")

    take("multi_raw_grouped", "any", in_cat("multi_raw_grouped"), a["multi_raw_grouped"], "audit:multi")
    take("not_grouped", "singleton", in_cat("not_grouped"), a["not_grouped"], "audit:single")

    by_flag = defaultdict(list)
    for c in in_cat("ambiguous_before_after"):
        by_flag[before_after_flags(c)[0]].append(c)
    flag_order = {f: sorted(v, key=lambda c: h(seed, "audit:ba", c["candidate_id"])) for f, v in by_flag.items()}
    avail = [c for c in interleave(flag_order) if c["candidate_id"] not in taken][:a["ambiguous_before_after"]]
    for c in avail:
        taken.add(c["candidate_id"])
        picks.append(("ambiguous_before_after", before_after_flags(c)[0], c))

    # Ordinary: simple random sample of unflagged records (NOT balanced by API, so Stripe dominates by design).
    ordinary = sorted((c for c in in_cat("ordinary") if c["candidate_id"] not in taken),
                      key=lambda c: h(seed, "audit:ord", c["candidate_id"]))
    for c in ordinary[:a["ordinary_random"]]:
        taken.add(c["candidate_id"])
        picks.append(("ordinary_random", "srs_unflagged", c))
    return picks


def audit_row(i: int, category: str, sub: str, c: dict, cfg: dict) -> dict:
    e = c["evidence"]
    return {
        "audit_id": f"audit-{i:03d}",
        "selected_for": category,
        "sub_stratum": sub,
        "all_categories": memberships(c, cfg),
        "before_after_flags": before_after_flags(c),
        "candidate_id": c["candidate_id"],
        "pair_id": c["pair_id"],
        "api_identity": c["api_identity"],
        "rule_id": c["rule_id"],
        "change_type": c["change_type"],
        "direction": c["direction"],
        "oasdiff_severity": c["oasdiff_severity"],
        "grouping_method": c["grouping"]["method"],
        "grouping_confidence": c["grouping"]["confidence"],
        "n_raw_findings": len(c["raw_finding_ids"]),
        "n_affected_operations": n_ops(c),
        "needs_manual_review": c["needs_manual_review"],
        "review_reasons": c["review_reasons"],
        "base_status": side_status(e, "base"),
        "revision_status": side_status(e, "revision"),
        "messages": c["messages"][:3],
        "n_distinct_messages": len(c["messages"]),
        "affected_operations": [f"{o['method']} {o['path']}" for o in c["affected_operations"][:10]],
        "evidence": e,
        **AUDIT_BLANKS,
    }


def run(root: Path, config_path: Path, out: Path | None = None, *, force: bool = False, log=print) -> dict:
    cfg = load_config(config_path)
    seed = int(cfg["seed"])
    out = out or Path(cfg["audit"]["output_dir"])
    candidates, _, checksums = load_dataset(root)
    pool, excluded = split_pool(candidates)
    picks = select(pool, cfg, seed)
    rows = [audit_row(i + 1, cat, sub, c, cfg) for i, (cat, sub, c) in enumerate(picks)]

    population = Counter(m for c in pool for m in memberships(c, cfg))
    flag_pop = Counter(f for c in pool for f in before_after_flags(c))
    summary = {
        "audit_version": AUDIT_VERSION,
        "seed": seed,
        "config_file": config_path.name,
        "audit_config": cfg["audit"],
        "candidate_files_uncompressed_sha256": checksums,
        "pool": {"n_contract_scope": len(pool), "n_metadata_scope_not_audited": len(excluded)},
        "population_by_category": dict(sorted(population.items())),
        "population_by_review_reason": dict(sorted(Counter(r for c in pool for r in c["review_reasons"]).items())),
        "population_by_before_after_flag": dict(sorted(flag_pop.items())),
        "population_by_fanout_bin": dict(sorted(Counter(
            fanout_bin(c, cfg["audit"]["fanout_bins"]) for c in pool if "shared_fanout" in memberships(c, cfg)
        ).items())),
        "selected": len(rows),
        "selected_by_category": dict(Counter(r["selected_for"] for r in rows)),
        "selected_by_sub_stratum": dict(Counter(f"{r['selected_for']}/{r['sub_stratum']}" for r in rows)),
        "selected_by_api": dict(sorted(Counter(r["api_identity"] for r in rows).items())),
        "manual_verification_done": False,
    }
    results = {
        "semantic_change_audit.jsonl": write_jsonl(out / "semantic_change_audit.jsonl", rows, force=force),
        "semantic_change_audit.csv": write_text(out / "semantic_change_audit.csv",
                                                csv_text(rows, list(rows[0])), force=force),
        "audit_summary.json": write_text(out / "audit_summary.json", dumps(summary), force=force),
    }
    for name, outcome in results.items():
        log(f"{outcome:9s} {out / name}")
    return summary
