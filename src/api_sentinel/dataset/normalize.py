"""Raw oasdiff findings -> semantic candidate changes.

Core research requirement: one semantic spec change can produce several oasdiff findings (a shared
component referenced by several operations). We:

1. keep every raw finding (index records point into the verbatim oasdiff output);
2. group findings ONLY when the specification itself shows they are the same change: same rule, same
   non-location arguments, and the changed element resolves (by following $ref) to the SAME named
   component (`#/components/schemas/X` or `#/components/parameters/X`) and the same path inside it;
3. never group on similar text or severity alone. Findings that look alike but cannot be resolved stay
   separate and are flagged `possible_shared_fanout_unverified` for manual review.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from typing import Any, Optional

from .taxonomy import area_of, direction_of, map_change_type

LEVELS = {1: "INFO", 2: "WARN", 3: "ERR"}
FANOUT_AREAS = {"schema", "parameters", "requestBody", "responses", "headers"}
METADATA_ONLY_RULES = frozenset({"api-version-changed", "api-tag-added", "api-tag-removed"})
HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
_STATUS_RE = re.compile(r"^([1-5]\d\d|[1-5]XX|default)$")
_PARAM_IN = {"path", "query", "header", "cookie"}
_COMB_SEG = re.compile(r"^(anyOf|oneOf|allOf)\[(subschema #.*)\]$")
_SUB_STEP = re.compile(r"^subschema #(\d+)(?:: (.*))?$")


def _schema_title(doc: dict, node: Any) -> Optional[str]:
    """Title oasdiff shows for a subschema: the schema's `title`, else its component name."""
    if isinstance(node, dict) and isinstance(node.get("$ref"), str):
        name = node["$ref"].rsplit("/", 1)[1]
        try:
            target = _pointer(doc, node["$ref"])
        except (KeyError, TypeError):
            return name
        return target.get("title", name) if isinstance(target, dict) else name
    return node.get("title") if isinstance(node, dict) else None
EVIDENCE_CHARS = 600


def raw_finding_id(pair_id: str, index: int) -> str:
    return f"{pair_id}#r{index:04d}"


def main_message(text: str) -> str:
    return (text or "").split(" (shared schema:", 1)[0]


def _owner_chain_names(info: dict) -> set[str]:
    """Component names our resolution passed through (declaring owner), for comparison with oasdiff."""
    owner = info.get("owner") or ""
    return {owner.split("/", 1)[-1]} | set(info.get("components_on_path") or [])


def backtick_args(text: str) -> list[str]:
    return re.findall(r"`([^`]*)`", text or "")


def _short(value: Any) -> Any:
    s = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return value if len(s) <= EVIDENCE_CHARS else s[:EVIDENCE_CHARS] + "…(truncated)"


# --------------------------------------------------------------------------- spec navigation

def _pointer(doc: dict, ref: str) -> Any:
    node: Any = doc
    for part in ref.lstrip("#/").split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        node = node[part]
    return node


def _deref(doc: dict, node: Any, owner: Optional[str], rel: list[str],
           visited: Optional[list] = None) -> tuple[Any, Optional[str], list[str]]:
    """Follow $ref chains. Entering #/components/schemas/X makes X the owner (relative path resets)."""
    seen = set()
    while isinstance(node, dict) and isinstance(node.get("$ref"), str) and node["$ref"].startswith("#/"):
        ref = node["$ref"]
        if ref in seen:
            break
        seen.add(ref)
        try:
            node = _pointer(doc, ref)
        except (KeyError, TypeError, IndexError):
            return None, owner, rel
        if ref.startswith("#/components/schemas/") or ref.startswith("#/definitions/"):
            owner, rel = "schemas/" + ref.rsplit("/", 1)[1], []
            if visited is not None:
                visited.append(ref.rsplit("/", 1)[1])
    return node, owner, rel


def locate_property(doc: dict, root: Any, segments: list[str],
                    side: Optional[str] = None, visited: Optional[list] = None,
                    ) -> Optional[tuple[Optional[str], list[str], Any]]:
    """Walk an oasdiff property path ('items/tag', 'data/name') from a root schema.

    Returns (owner component or None for inline, path relative to owner, node) or None if unresolvable.
    The final property is located where it is DECLARED (its own $ref is not followed).
    """
    node, owner, rel = root, None, []
    for seg in segments:
        node, owner, rel = _deref(doc, node, owner, list(rel), visited)
        if not isinstance(node, dict):
            return None
        comb = _COMB_SEG.match(seg)
        if comb:
            # oasdiff notation: anyOf[subschema #2: Customer] (1-based index, optional title). When the matched
            # subschema differs between versions oasdiff writes "BASE -> REVISION", e.g.
            # anyOf[subschema #2: PlatformFee -> subschema #2: Application Fee]  (verified on Stripe 2026-09/10):
            # the left part applies to the base spec, the right part to the revision.
            kind = comb.group(1)
            parts = comb.group(2).split(" -> ")
            if len(parts) == 1:
                step = parts[0]
            elif len(parts) == 2 and side in ("base", "revision"):
                step = parts[0] if side == "base" else parts[1]
            else:
                return None
            m = _SUB_STEP.match(step.strip())
            if not m:
                return None
            subs = node.get(kind) or []
            i, title = int(m.group(1)) - 1, m.group(2)
            pick = i if 0 <= i < len(subs) else None
            if title is not None and (pick is None or _schema_title(doc, subs[pick]) != title):
                # Index positions shift between versions; the title is authoritative when present.
                matches = [k for k, s in enumerate(subs) if _schema_title(doc, s) == title]
                pick = matches[0] if len(matches) == 1 else None
            if pick is None:
                return None
            node, rel = subs[pick], rel + [f"{kind}/{pick}"]
            continue
        if seg == "items" and "items" in node and seg not in node.get("properties", {}):
            node, rel = node["items"], rel + ["items"]
            continue
        props = node.get("properties") or {}
        if seg in props:
            node, rel = props[seg], rel + [seg]
            continue
        found = None
        for comb in ("allOf", "oneOf", "anyOf"):
            for sub in node.get(comb) or []:
                sub_node, sub_owner, sub_rel = _deref(doc, sub, owner, list(rel), visited)
                if isinstance(sub_node, dict) and seg in (sub_node.get("properties") or {}):
                    found = (sub_node["properties"][seg], sub_owner, sub_rel + [seg])
                    break
            if found:
                break
        if not found:
            return None
        node, owner, rel = found
    return owner, rel, node


def _split_path(arg: str) -> list[str]:
    """Split an oasdiff property path on '/', but not inside [...] (subschema titles may contain '/')."""
    segs, buf, depth = [], "", 0
    for ch in arg:
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth = max(0, depth - 1)
        if ch == "/" and depth == 0:
            if buf:
                segs.append(buf)
            buf = ""
        else:
            buf += ch
    if buf:
        segs.append(buf)
    return segs


def get_operation(doc: dict, method: Optional[str], path: Optional[str]) -> Optional[dict]:
    if not method or not path:
        return None
    item = (doc.get("paths") or {}).get(path)
    if not isinstance(item, dict):
        return None
    op = item.get(method.lower())
    return op if isinstance(op, dict) else None


def _root_schemas(doc: dict, op: dict, side: str, status: Optional[str]) -> list[Any]:
    roots = []
    if side == "response":
        for code, resp in (op.get("responses") or {}).items():
            if status and str(code) != status:
                continue
            resp, _, _ = _deref(doc, resp, None, [])
            for media in ((resp or {}).get("content") or {}).values():
                if isinstance(media, dict) and "schema" in media:
                    roots.append(media["schema"])
            if isinstance(resp, dict) and "schema" in resp:  # Swagger-2-style leftovers
                roots.append(resp["schema"])
    else:
        body, _, _ = _deref(doc, op.get("requestBody"), None, [])
        for media in ((body or {}).get("content") or {}).values():
            if isinstance(media, dict) and "schema" in media:
                roots.append(media["schema"])
    return roots


def _find_parameter(doc: dict, path: str, op: dict, loc: str, name: str) -> Optional[tuple[Optional[str], Any]]:
    item = (doc.get("paths") or {}).get(path) or {}
    for raw in list(op.get("parameters") or []) + list(item.get("parameters") or []):
        owner = None
        p = raw
        if isinstance(raw, dict) and isinstance(raw.get("$ref"), str) and raw["$ref"].startswith("#/"):
            try:
                p = _pointer(doc, raw["$ref"])
            except (KeyError, TypeError):
                continue
            if raw["$ref"].startswith("#/components/parameters/"):
                owner = "parameters/" + raw["$ref"].rsplit("/", 1)[1]
        if isinstance(p, dict) and p.get("in") == loc and p.get("name") == name:
            return owner, p
    return None


# --------------------------------------------------------------------------- per-finding analysis

def analyze_finding(f: dict, base: dict, rev: dict, catalog: dict) -> dict:
    """Resolve what the finding points at. Never invents values: unresolved -> evidence says so."""
    rule = f.get("id", "")
    # oasdiff appends "(shared schema: `X`, also at `p2`, `p3` and N more)" when one shared-schema change reaches
    # an operation through several paths (observed with oasdiff 1.39.0 on Stripe). Arguments come from the main
    # message only; the sharedSchema field is kept as independent evidence.
    args = backtick_args(main_message(f.get("text", "")))
    method, path = f.get("operation"), f.get("path")
    op_b, op_r = get_operation(base, method, path), get_operation(rev, method, path)
    info: dict[str, Any] = {
        "args": args, "resolved": False, "owner": None, "relative_path": None, "key_args": args,
        "evidence": {
            "operation_in_base": op_b is not None, "operation_in_revision": op_r is not None,
            "base_source": f.get("baseSource"), "revision_source": f.get("revisionSource"),
            "oasdiff_shared_schema": f.get("sharedSchema"),
        },
    }
    area = area_of(rule, catalog)
    side = "request" if rule.startswith(("request-", "new-required-request", "new-optional-request")) else (
        "response" if rule.startswith("response-") else None)

    # Parameters (possibly shared via #/components/parameters/X)
    if area == "parameters" or "parameter" in rule:
        locs = [a for a in args if a in _PARAM_IN]
        if locs:
            i = args.index(locs[0])
            name = args[i + 1] if i + 1 < len(args) else None
            if name:
                found = None
                for label, doc, op in (("base", base, op_b), ("revision", rev, op_r)):
                    if op is not None:
                        hit = _find_parameter(doc, path, op, locs[0], name)
                        if hit:
                            info["evidence"][f"{label}_value"] = _short(hit[1])
                            found = found or hit
                if found:
                    info.update(resolved=True, owner=found[0], relative_path=f"{locs[0]}:{name}",
                                key_args=[a for j, a in enumerate(args) if j not in (i, i + 1)])
        return info

    # Schema properties inside request/response bodies (possibly shared via #/components/schemas/X)
    if area == "schema" and side and ("property" in rule or "properties" in rule):
        statuses = [a for a in args if _STATUS_RE.match(a)]
        status = statuses[0] if statuses else None
        # oasdiff paths (incl. anyOf indices) refer to the side where the element exists: additions are
        # located in the revision, removals in the base. The other side is only a fallback.
        actions = set(catalog.get(rule, {}).get("actions") or [])
        sides = [("base", base, op_b), ("revision", rev, op_r)]
        if not ({"remove", "unset", "decrease"} & actions):
            sides.reverse()
        hits = []
        for idx, arg in enumerate(args):
            if _STATUS_RE.match(arg) or not arg:
                continue
            segs = _split_path(arg)
            for label, doc, op in sides:
                if op is None:
                    continue
                loc, seen = None, []
                for root in _root_schemas(doc, op, side, status):
                    seen = []
                    loc = locate_property(doc, root, segs, side=label, visited=seen)
                    if loc:
                        break
                if loc:
                    hits.append((idx, label, loc))
                    info.setdefault("_visited", {})[idx] = seen
                    break  # resolved on the preferred side; do not mix declarations across sides
        arg_idx = sorted({h[0] for h in hits})
        if len(arg_idx) == 1:
            idx = arg_idx[0]
            owners = {(h[2][0], tuple(h[2][1])) for h in hits if h[0] == idx}
            if len(owners) == 1:
                owner, rel = next(iter(owners))
                for _, label, loc in (h for h in hits if h[0] == idx):
                    info["evidence"][f"{label}_value"] = _short(loc[2])
                # Evidence only (never used for the grouping key): the same element on the other side, so that a
                # null value really means "not present in that spec" rather than "not looked up".
                found_sides = {h[1] for h in hits if h[0] == idx}
                for label, doc, op in sides:
                    if label in found_sides or op is None:
                        continue
                    other = next((l for root in _root_schemas(doc, op, side, status)
                                  if (l := locate_property(doc, root, _split_path(args[idx]), side=label))), None)
                    if other:
                        info["evidence"][f"{label}_value"] = _short(other[2])
                info["evidence"]["value_semantics"] = "null = element not present in that spec version"
                info.update(resolved=True, owner=owner, relative_path="/".join(rel),
                            components_on_path=sorted(set(info.get("_visited", {}).get(idx, []))),
                            key_args=[a for j, a in enumerate(args) if j != idx and not _STATUS_RE.match(a)])
            else:
                info["ambiguity"] = "property resolves to different declarations in base and revision"
        elif len(arg_idx) > 1:
            info["ambiguity"] = "more than one argument resolves as a property path"
        return info

    # Endpoint-level and other findings: record what exists, no grouping needed
    for label, op in (("base", op_b), ("revision", op_r)):
        if op is not None:
            info["evidence"][f"{label}_operation"] = {
                "operationId": op.get("operationId"), "summary": op.get("summary"), "deprecated": op.get("deprecated"),
            }
    info["resolved"] = op_b is not None or op_r is not None or not method
    return info


# --------------------------------------------------------------------------- grouping

def _hash12(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:12]


def normalize_pair(pair_id: str, vendor: str, identity: str, findings: list[dict],
                   base: dict, rev: dict, catalog: dict) -> tuple[list[dict], list[dict]]:
    """Return (raw finding index rows, semantic candidate changes)."""
    raw_rows, analyzed = [], []
    for i, f in enumerate(findings):
        rid = raw_finding_id(pair_id, i)
        raw_rows.append({
            "raw_finding_id": rid, "pair_id": pair_id, "index": i, "rule_id": f.get("id", ""),
            "level": f.get("level"), "operation": f.get("operation"), "path": f.get("path"),
            "fingerprint": f.get("fingerprint"),
        })
        analyzed.append((rid, f, analyze_finding(f, base, rev, catalog)))

    groups: dict[str, list] = defaultdict(list)
    singles: list = []
    for item in analyzed:
        rid, f, info = item
        if info["resolved"] and info["owner"]:  # named component -> evidence-based grouping key
            key = json.dumps({"rule": f.get("id"), "owner": info["owner"], "rel": info["relative_path"],
                              "args": info["key_args"]}, sort_keys=True)
            groups[key].append(item)
        else:
            singles.append(item)

    # Look-alike singletons that we could NOT verify -> flag, never merge
    # Only rule families where one declaration can be reached from several operations (schemas, parameters,
    # request/response bodies) can fan out; endpoint/tag/security-level findings cannot, and findings without
    # location arguments carry no evidence of a shared element.
    lookalike = defaultdict(list)
    for rid, f, info in singles:
        args = tuple(a for a in info["args"] if not _STATUS_RE.match(a))
        if args and area_of(f.get("id", ""), catalog) in FANOUT_AREAS:
            lookalike[(f.get("id"), args)].append((rid, (f.get("operation"), f.get("path"))))
    unverified = {rid for items in lookalike.values() if len({op for _, op in items}) > 1 for rid, _ in items}

    changes = []
    for key, members in groups.items():
        changes.append(_make_change(pair_id, vendor, identity, members, catalog, key=json.loads(key),
                                    method="shared_component" if len(members) > 1 else "single_named_component"))
    for item in singles:
        rid, f, info = item
        extra = ["possible_shared_fanout_unverified"] if rid in unverified else []
        changes.append(_make_change(pair_id, vendor, identity, [item], catalog, key=None,
                                    method="singleton", extra_reasons=extra))
    changes.sort(key=lambda c: c["candidate_id"])
    ids = [c["candidate_id"] for c in changes]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{pair_id}: candidate ID collision")
    return raw_rows, changes


def _make_change(pair_id, vendor, identity, members, catalog, *, key, method, extra_reasons=()) -> dict:
    members = sorted(members, key=lambda m: m[0])
    rule = members[0][1].get("id", "")
    levels = sorted({m[1].get("level") for m in members})
    ctype, csrc = map_change_type(rule, catalog)
    reasons = list(extra_reasons)
    if ctype is None:
        reasons.append("change_type_not_inferable")
    if len(levels) > 1:
        reasons.append("mixed_levels_in_group")
    infos = [m[2] for m in members]
    if any(i.get("ambiguity") for i in infos):
        reasons.append("ambiguous_resolution")
    if not all(i["resolved"] for i in infos):
        reasons.append("location_not_resolved_in_specs")
    for m in members:  # cross-check our $ref resolution against oasdiff's own sharedSchema, when present
        shared = m[1].get("sharedSchema") or {}
        if shared.get("name") and m[2].get("owner") and shared["name"] not in _owner_chain_names(m[2]):
            reasons.append("owner_disagrees_with_oasdiff_shared_schema")
            break

    id_key = {"rule": rule, "group": key} if key else {"rule": rule, "raw": [m[1].get("fingerprint") or m[0] for m in members]}
    # Confidence of the automated normalization (location + grouping), independent of change_type mapping:
    #   low    - the location could not be resolved, or resolution was ambiguous
    #   medium - resolved, but look-alike findings could not be verified, or levels differ within a group
    #   high   - resolved, and grouping (if any) is backed by a shared declaration in the spec
    if {"ambiguous_resolution", "location_not_resolved_in_specs"} & set(reasons):
        confidence = "low"
    elif {"possible_shared_fanout_unverified", "mixed_levels_in_group"} & set(reasons):
        confidence = "medium"
    else:
        confidence = "high"

    if key:
        # Grouped: one declaration, so value evidence is shown once (from the first member). Per-finding details
        # (source lines, texts) stay in the verbatim oasdiff output, addressable through raw_finding_ids.
        first = infos[0]["evidence"]
        evidence: dict[str, Any] = {
            "shared_declaration": {"component": infos[0]["owner"], "relative_path": infos[0]["relative_path"],
                                   "args": infos[0]["key_args"]},
            "base_value": first.get("base_value"), "revision_value": first.get("revision_value"),
            "representative_raw_finding_id": members[0][0],
            "representative_sources": {"base": first.get("base_source"), "revision": first.get("revision_source")},
        }
    else:
        evidence = dict(infos[0]["evidence"])
    return {
        "schema_version": "pilot-candidate-0.1",
        "candidate_id": f"{pair_id}#c-{_hash12(id_key)}",
        "pair_id": pair_id, "vendor": vendor, "api_identity": identity, "rule_id": rule,
        "candidate_scope": "metadata" if rule in METADATA_ONLY_RULES else "contract",
        "change_type": ctype, "change_type_source": csrc,
        "direction": direction_of(rule, catalog),
        "oasdiff_level": max(levels), "oasdiff_severity": LEVELS.get(max(levels), "INFO"),
        "raw_finding_ids": [m[0] for m in members],
        "affected_operations": [{"method": m[1].get("operation"), "path": m[1].get("path"),
                                 "operation_id": m[1].get("operationId"), "raw_finding_id": m[0]} for m in members],
        "messages": sorted({m[1].get("text", "") for m in members}),
        "grouping": {"method": method, "n_findings": len(members), "confidence": confidence,
                     "rule": "same rule + same non-location args + same declaring component and path (via $ref)"
                     if key else "not grouped"},
        "evidence": evidence,
        "needs_manual_review": bool(reasons),
        "review_reasons": sorted(set(reasons)),
    }
