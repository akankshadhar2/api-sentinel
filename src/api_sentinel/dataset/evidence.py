"""Evidence resolution against the cached base/revision specs (read-only).

Two jobs, both writing NEW files and never touching candidate_changes/ (whose original evidence is preserved):

1. investigate_identical(): the audit's `identical_before_after` records. Re-locate the changed element from the
   original raw finding, resolve local $refs on both sides, compare the full definitions, and classify.
2. resolve_selected(): resolved evidence for every annotator-facing record (representative, targeted, calibration):
   JSON pointer per side, parent schema / operation context, a readable summary of each side's value with $refs
   resolved one level, the structural difference, and a `manual_spec_lookup_required` flag when the element cannot
   be reliably located.

Specs come from the git-ignored cache (data/real/pilot/v0.1/specs/), verified against the provenance SHA-256 first.
Pointers refer to the ANALYZED file (DigitalOcean: redocly bundle; Netlify: swagger2openapi output).
"""

from __future__ import annotations

import gzip
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Optional

from .normalize import _STATUS_RE, _pointer, _split_path, backtick_args, get_operation, locate_property, main_message
from .audit import before_after_flags
from .sampling import csv_text, load_dataset, split_pool
from .specs import load_spec
from .store import dumps, sha256_file, write_jsonl, write_text

EVIDENCE_VERSION = "pilot-evidence-0.1"
MAX_DIFFS = 25
MAX_NODES = 300_000
TRUNC_MARK = "…(truncated)"


# =========================================================================== spec access

class SpecCacheError(RuntimeError):
    pass


def load_pair_specs(root: Path, prov: dict) -> tuple[dict, dict]:
    docs = []
    for side in ("base", "revision"):
        v = prov[side]
        path = root / v["analyzed_file"]
        if not path.exists():
            raise SpecCacheError(f"{path} missing: the spec cache is needed (it is git-ignored; `collect` re-creates it)")
        if sha256_file(path) != v["analyzed_sha256"]:
            raise SpecCacheError(f"{path} does not match provenance analyzed_sha256")
        docs.append(load_spec(path))
    return docs[0], docs[1]


def load_raw(root: Path, prov: dict) -> list[dict]:
    return json.loads(gzip.decompress((root / prov["oasdiff"]["raw_output_file"]).read_bytes()))


def esc(s: str) -> str:
    return str(s).replace("~", "~0").replace("/", "~1")


def join(ptr: str, *parts: str) -> str:
    return ptr + "".join("/" + esc(p) for p in parts)


def deref(doc: dict, node: Any, limit: int = 20) -> tuple[Any, Optional[str]]:
    """Follow a local $ref chain. Returns (target, last ref) or (None, ref) when unresolvable."""
    last = None
    for _ in range(limit):
        if not (isinstance(node, dict) and isinstance(node.get("$ref"), str)):
            return node, last
        last = node["$ref"]
        if not last.startswith("#/"):
            return None, last
        try:
            node = _pointer(doc, last)
        except (KeyError, TypeError, IndexError, ValueError):
            return None, last
    return None, last


def find_path(node: Any, target: Any, depth: int = 0) -> Optional[list[str]]:
    """Identity search (no $ref following) for the JSON path from node to target."""
    if node is target:
        return []
    if depth > 40:
        return None
    items = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ()
    for k, v in items:
        if isinstance(v, (dict, list)):
            r = find_path(v, target, depth + 1)
            if r is not None:
                return [str(k)] + r
    return None


# =========================================================================== summaries and diffs

def _trim(s: Any, n: int = 300) -> Any:
    return s if not isinstance(s, str) or len(s) <= n else s[:n] + TRUNC_MARK


def summarize(doc: dict, node: Any, depth: int = 0) -> Any:
    """Readable, size-bounded view of a schema node; local $refs are resolved for the top two levels."""
    if isinstance(node, dict) and isinstance(node.get("$ref"), str):
        if depth >= 2:
            return {"$ref": node["$ref"]}
        target, _ = deref(doc, node)
        return {"$ref": node["$ref"], "resolved": summarize(doc, target, depth + 1) if target is not None
                else "UNRESOLVABLE"}
    if isinstance(node, list):
        if all(not isinstance(x, (dict, list)) for x in node):
            return node if len(node) <= 100 else node[:100] + [f"…{len(node) - 100} more"]
        return [summarize(doc, x, depth + 1) for x in node[:30]] + ([f"…{len(node) - 30} more"] if len(node) > 30 else [])
    if not isinstance(node, dict):
        return _trim(node)
    out: dict[str, Any] = {}
    for k, v in node.items():
        if k in ("description", "summary"):
            out[k] = _trim(v, 200)
        elif k == "properties" and isinstance(v, dict):
            if depth >= 1:
                out[k] = sorted(v)[:60] + ([f"…{len(v) - 60} more"] if len(v) > 60 else [])
            else:
                out[k] = {p: summarize(doc, s, depth + 2) for p, s in list(v.items())[:40]}
                if len(v) > 40:
                    out[k][f"…{len(v) - 40} more"] = None
        elif k in ("example", "examples", "x-stripeBypassValidation", "x-expandableFields"):
            continue
        elif isinstance(v, (dict, list)):
            out[k] = summarize(doc, v, depth + 1) if depth < 3 else "…"
        else:
            out[k] = _trim(v)
    return out


class Differ:
    """Structural diff of two nodes, following local $refs on both sides (cycle-safe, bounded)."""

    def __init__(self, a_doc: dict, b_doc: dict):
        self.a_doc, self.b_doc = a_doc, b_doc
        self.diffs: list[dict] = []
        self.seen: set = set()
        self.nodes = 0
        self.truncated = False
        self.unresolved_refs: list[str] = []

    def run(self, a: Any, b: Any) -> "Differ":
        self._diff(a, b, "")
        return self

    def _add(self, d: dict) -> None:
        if len(self.diffs) < MAX_DIFFS:
            self.diffs.append(d)
        else:
            self.truncated = True

    def _diff(self, a: Any, b: Any, path: str) -> None:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            self.truncated = True
            return
        ra = a.get("$ref") if isinstance(a, dict) and isinstance(a.get("$ref"), str) else None
        rb = b.get("$ref") if isinstance(b, dict) and isinstance(b.get("$ref"), str) else None
        if ra or rb:
            if ra != rb:
                # A different (or newly introduced/removed) reference is itself a visible change, even when the
                # targets happen to be structurally identical.
                self._add({"path": path or "/", "kind": "ref_changed", "before": ra, "after": rb})
            if (ra, rb) in self.seen:
                return
            self.seen.add((ra, rb))
            a2, _ = deref(self.a_doc, a) if ra else (a, None)
            b2, _ = deref(self.b_doc, b) if rb else (b, None)
            if (ra and a2 is None) or (rb and b2 is None):
                self.unresolved_refs.append(ra if ra and a2 is None else rb)
                if ra != rb:
                    self._add({"path": path or "/", "kind": "changed", "before": a, "after": b})
                return
            a, b = a2, b2
        if type(a) is not type(b) and not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
            self._add({"path": path or "/", "kind": "type_changed", "before": _trim(json.dumps(a)[:200]),
                       "after": _trim(json.dumps(b)[:200])})
            return
        if isinstance(a, dict):
            for k in sorted(set(a) | set(b), key=str):
                p = f"{path}/{esc(k)}"
                if k not in a:
                    self._add({"path": p, "kind": "added", "after": _short_json(b[k])})
                elif k not in b:
                    self._add({"path": p, "kind": "removed", "before": _short_json(a[k])})
                else:
                    self._diff(a[k], b[k], p)
        elif isinstance(a, list):
            if all(not isinstance(x, (dict, list)) for x in a + b):
                if a != b:
                    added = [x for x in b if x not in a]
                    removed = [x for x in a if x not in b]
                    self._add({"path": path or "/", "kind": "list_changed", "added_values": added[:50],
                               "removed_values": removed[:50], "order_only": not added and not removed})
            else:
                for i in range(max(len(a), len(b))):
                    p = f"{path}/{i}"
                    if i >= len(a):
                        self._add({"path": p, "kind": "added", "after": _short_json(b[i])})
                    elif i >= len(b):
                        self._add({"path": p, "kind": "removed", "before": _short_json(a[i])})
                    else:
                        self._diff(a[i], b[i], p)
        elif a != b:
            self._add({"path": path or "/", "kind": "changed", "before": _trim(a, 200), "after": _trim(b, 200)})


def _short_json(v: Any) -> Any:
    s = json.dumps(v, sort_keys=True, ensure_ascii=False)
    return v if len(s) <= 300 else s[:300] + TRUNC_MARK


# =========================================================================== locating the changed element

def side_kind(rule: str) -> Optional[str]:
    if rule.startswith(("request-", "new-required-request", "new-optional-request")):
        return "request"
    if rule.startswith("response-"):
        return "response"
    return None


def body_roots(doc: dict, op_ptr: str, op: dict, kind: str, status: Optional[str]) -> list[tuple[str, Any]]:
    """(JSON pointer, schema) for each request/response body schema of the operation."""
    out = []
    if kind == "response":
        for code, resp in (op.get("responses") or {}).items():
            if status and str(code) != status:
                continue
            rptr = join(op_ptr, "responses", str(code))
            if isinstance(resp, dict) and isinstance(resp.get("$ref"), str):
                rptr = resp["$ref"]
                resp, _ = deref(doc, resp)
            for media, m in ((resp or {}).get("content") or {}).items():
                if isinstance(m, dict) and "schema" in m:
                    out.append((join(rptr, "content", media, "schema"), m["schema"]))
    else:
        body, bptr = op.get("requestBody"), join(op_ptr, "requestBody")
        if isinstance(body, dict) and isinstance(body.get("$ref"), str):
            bptr = body["$ref"]
            body, _ = deref(doc, body)
        for media, m in ((body or {}).get("content") or {}).items():
            if isinstance(m, dict) and "schema" in m:
                out.append((join(bptr, "content", media, "schema"), m["schema"]))
    return out


def pointer_for(doc: dict, owner: Optional[str], root_ptr: str, node: Any) -> Optional[str]:
    base = f"#/components/schemas/{esc(owner.split('/', 1)[1])}" if owner and owner.startswith("schemas/") else root_ptr
    try:
        start = _pointer(doc, base)
    except (KeyError, TypeError, IndexError):
        return None
    rel = find_path(start, node)
    return None if rel is None else join(base, *rel)


_REF_SEG = re.compile(r"^(anyOf|oneOf|allOf)\[(#/[^\]]+)\]$")


def locate_ext(doc: dict, root: Any, root_ptr: str, segs: list[str], label: str) -> Optional[dict]:
    """locate_property plus oasdiff's `allOf[#/components/schemas/X]` notation (member identified by its $ref)."""
    for i, seg in enumerate(segs):
        m = _REF_SEG.match(seg)
        if not m:
            continue
        kind, ref = m.groups()
        if i:
            pre = locate_property(doc, root, segs[:i], side=label)
            if not pre:
                return None
            node, _ = deref(doc, pre[2])
        else:
            node, _ = deref(doc, root)
        members = (node or {}).get(kind) or []
        if not any(isinstance(x, dict) and x.get("$ref") == ref for x in members):
            return None
        target, _ = deref(doc, {"$ref": ref})
        rest = segs[i + 1:]
        comp_ptr = ref
        if not rest:
            return {"owner": "schemas/" + ref.rsplit("/", 1)[1], "node": target, "pointer": comp_ptr}
        return locate_ext(doc, target, comp_ptr, rest, label)
    loc = locate_property(doc, root, segs, side=label)
    if not loc:
        return None
    owner, _, node = loc
    return {"owner": owner, "node": node, "pointer": pointer_for(doc, owner, root_ptr, node)}


def parent_context(doc: dict, ptr: str) -> Optional[dict]:
    parts = ptr.split("/")
    if len(parts) >= 3 and parts[-2] == "properties":
        name = parts[-1].replace("~1", "/").replace("~0", "~")
        pptr = "/".join(parts[:-2])
        try:
            parent = _pointer(doc, pptr)
        except (KeyError, TypeError, IndexError):
            return None
        return {"pointer": pptr, "title": parent.get("title"), "type": parent.get("type"),
                "description": _trim(parent.get("description"), 200),
                "property": name, "property_required_in_parent": name in (parent.get("required") or [])}
    return None


def op_context(doc: dict, method: Optional[str], path: Optional[str]) -> Optional[dict]:
    op = get_operation(doc, method, path)
    if op is None:
        return None
    return {"pointer": join("#/paths", path, method.lower()), "operationId": op.get("operationId"),
            "summary": _trim(op.get("summary"), 200), "deprecated": bool(op.get("deprecated", False))}


def locate(rule: str, finding: dict, doc: dict, label: str) -> dict:
    """Locate the element a raw finding refers to in ONE spec. Returns {status, pointer?, node?, ...}.

    status: present | not_found | not_located (the element's location could not be derived for this rule).
    """
    args = backtick_args(main_message(finding.get("text", "")))
    method, path = finding.get("operation"), finding.get("path")
    op = get_operation(doc, method, path)
    op_ptr = join("#/paths", path, method.lower()) if method and path else None
    statuses = [a for a in args if _STATUS_RE.match(a)]
    status = statuses[0] if statuses else None
    kind = side_kind(rule)

    def at(ptr: str) -> dict:
        try:
            return {"status": "present", "pointer": ptr, "node": _pointer(doc, ptr)}
        except (KeyError, TypeError, IndexError):
            return {"status": "not_found", "pointer": ptr}

    if rule in ("endpoint-added", "endpoint-removed") or rule.startswith(("api-path-removed", "api-removed")):
        return at(op_ptr) if op_ptr else {"status": "not_located"}
    if rule.startswith("api-schema-"):
        return at(join("#/components/schemas", args[0])) if args else {"status": "not_located"}
    if op is None:
        return {"status": "not_found", "pointer": op_ptr, "operation_missing": True} if op_ptr else \
            {"status": "not_located"}
    if rule.startswith("api-security-scope"):
        return at(join(op_ptr, "security")) if "security" in op else {"status": "not_found",
                                                                       "pointer": join(op_ptr, "security")}
    if re.match(r"response-(non-)?success-status-|response-status-", rule) and status:
        return at(join(op_ptr, "responses", status))
    if rule.startswith("response-media-type") and status:
        media = [a for a in args if "/" in a and not _STATUS_RE.match(a)]
        return at(join(op_ptr, "responses", status, "content", media[0])) if media else {"status": "not_located"}
    if rule.startswith(("response-body-", "request-body-")) and kind:
        roots = body_roots(doc, op_ptr, op, kind, status)
        if len(roots) == 1:
            return {"status": "present", "pointer": roots[0][0], "node": roots[0][1]}
        return {"status": "not_found" if not roots else "ambiguous", "candidates": [r[0] for r in roots]}
    if "parameter" in rule:
        locs = [a for a in args if a in ("path", "query", "header", "cookie")]
        if not locs:
            return {"status": "not_located"}
        i = args.index(locs[0])
        name = args[i + 1] if i + 1 < len(args) else None
        item = (doc.get("paths") or {}).get(path) or {}
        for scope_ptr, plist in ((op_ptr, op.get("parameters") or []), (join("#/paths", path), item.get("parameters") or [])):
            for j, raw in enumerate(plist):
                p, ref = deref(doc, raw)
                if isinstance(p, dict) and p.get("in") == locs[0] and p.get("name") == name:
                    return {"status": "present", "pointer": ref or join(scope_ptr, "parameters", str(j)), "node": p}
        return {"status": "not_found", "pointer": None}
    if kind:
        hits = []
        # In enum-value messages the first argument is the enum VALUE, not a property path.
        path_args = args[1:] if "enum-value" in rule else args
        for arg in path_args:
            if _STATUS_RE.match(arg) or not arg or arg.startswith("#/") or arg.startswith("subschema #"):
                continue
            for root_ptr, root in body_roots(doc, op_ptr, op, kind, status):
                loc = locate_ext(doc, root, root_ptr, _split_path(arg), label)
                if loc:
                    hits.append({"arg": arg, **loc})
                    break
        if not hits:
            return {"status": "not_found"}
        if len({h["arg"] for h in hits}) > 1:
            # Prefer the argument that is clearly a property path (strictly more segments than any other).
            depth = sorted((len(_split_path(h["arg"])), h["arg"]) for h in hits)
            if depth[-1][0] > depth[-2][0]:
                hits = [h for h in hits if h["arg"] == depth[-1][1]]
            else:
                return {"status": "ambiguous", "candidates": [h["pointer"] for h in hits]}
        h = hits[0]
        if h["pointer"] is None:
            return {"status": "present", "pointer": None, "node": h["node"], "pointer_unverified": True,
                    "component": h["owner"]}
        return {"status": "present", "pointer": h["pointer"], "node": h["node"], "component": h["owner"]}
    return {"status": "not_located"}


# =========================================================================== per-record resolution

ADD_RULE = re.compile(r"(added|-set$|increased|became-not-read-only)")
ENUM_ADD = re.compile(r"enum-value-added")
ENUM_REMOVE = re.compile(r"enum-value-removed")
EXPECTS_BOTH = re.compile(r"(enum-value|type-changed|max-length|min-length|became|pattern|any-of|one-of|all-of|"
                          r"default|max-|min-|nullable|read-only|write-only|format)")


def visible(rule: str, text: str, diffs: list[dict]) -> bool:
    """Enum rules: the reported value must appear among the added/removed values; others: any difference."""
    arg_vals = set(backtick_args(main_message(text)))
    lists = [x for x in diffs if x["kind"] == "list_changed"]
    if ENUM_ADD.search(rule):
        return any(str(v) in arg_vals for x in lists for v in x["added_values"])
    if ENUM_REMOVE.search(rule):
        return any(str(v) in arg_vals for x in lists for v in x["removed_values"])
    if rule.endswith("scope-added"):
        return any(str(v) in arg_vals for x in lists for v in x["added_values"])
    if rule.endswith("scope-removed"):
        return any(str(v) in arg_vals for x in lists for v in x["removed_values"])
    return bool(diffs)


BECAME_REQ = re.compile(r"became-(optional|required)")


def required_change(rule: str, out: dict) -> Optional[dict]:
    """Optionality lives in the PARENT's `required` list, not in the property node itself."""
    if not BECAME_REQ.search(rule):
        return None
    pb, pr = out["base"].get("parent"), out["revision"].get("parent")
    if not pb or not pr or pb["property_required_in_parent"] == pr["property_required_in_parent"]:
        return None
    return {"property": pr["property"], "required_in_base": pb["property_required_in_parent"],
            "required_in_revision": pr["property_required_in_parent"], "parent_pointer": pr["pointer"]}


def representative_finding(c: dict, raw: list[dict]) -> tuple[str, dict]:
    rid = c["evidence"].get("representative_raw_finding_id") or c["raw_finding_ids"][0]
    return rid, raw[int(rid.rsplit("#r", 1)[1])]


def resolve_record(c: dict, raw: list[dict], base: dict, rev: dict) -> dict:
    rid, f = representative_finding(c, raw)
    rule = c["rule_id"]
    sides = {"base": locate(rule, f, base, "base"), "revision": locate(rule, f, rev, "revision")}
    docs = {"base": base, "revision": rev}
    out: dict[str, Any] = {"candidate_id": c["candidate_id"], "representative_raw_finding_id": rid,
                           "raw_finding": {k: f.get(k) for k in ("text", "operation", "path", "baseSource",
                                                                 "revisionSource", "sharedSchema")}}
    reasons: list[str] = []
    for label, s in sides.items():
        side: dict[str, Any] = {"status": s["status"], "pointer": s.get("pointer")}
        if s["status"] == "present":
            side["value"] = summarize(docs[label], s["node"])
            if s.get("pointer"):
                ctx = parent_context(docs[label], s["pointer"])
                if ctx:
                    side["parent"] = ctx
            else:
                reasons.append(f"pointer_not_verifiable_in_{label}")
            if s.get("component"):
                side["declared_in_component"] = s["component"]
        if s.get("candidates"):
            side["candidate_pointers"] = s["candidates"]
        side["operation"] = op_context(docs[label], f.get("operation"), f.get("path"))
        out[label] = side

    b, r = sides["base"]["status"], sides["revision"]["status"]
    for label, other in (("base", "revision"), ("revision", "base")):
        if sides[label]["status"] == "not_found" and not out[label]["pointer"] and out[other].get("pointer"):
            out[label]["expected_pointer"] = out[other]["pointer"]  # where the element would be
    diff = None
    if b == r == "present":
        d = Differ(base, rev).run(sides["base"]["node"], sides["revision"]["node"])
        diff = {"differences": d.diffs, "n_differences_shown": len(d.diffs), "truncated": d.truncated,
                "unresolved_refs": sorted(set(d.unresolved_refs))}
        req = required_change(rule, out)
        if req is not None:
            diff["parent_required_change"] = req
        if not d.diffs and req is None:
            reasons.append("no_difference_found_at_located_element")
    elif "present" in (b, r) and "not_found" in (b, r):
        diff = {"element": "added" if r == "present" else "removed"}
        if EXPECTS_BOTH.search(rule) and not rule.startswith(("response-body-", "request-body-")):
            reasons.append("modification_but_element_found_on_one_side_only")
    if "ambiguous" in (b, r):
        reasons.append("multiple_candidate_locations")
    if b in ("not_located", "not_found") and r in ("not_located", "not_found"):
        reasons.append("element_not_located_in_either_spec")
    out["difference"] = diff

    # Is the reported change visible at the located element?
    confirmed: Optional[bool] = None
    if diff and "parent_required_change" in diff:
        confirmed = True
    elif diff and diff.get("differences") is not None:
        confirmed = visible(rule, f.get("text", ""), diff["differences"])
    elif diff and "element" in diff:
        confirmed = True
    # enum/scope rules: the reported value is among the added/removed values; optionality rules: the parent's
    # `required` list changed; element added/removed: present on one side only; other rules: any difference.
    out["change_visible_at_location"] = confirmed
    if confirmed is False and "no_difference_found_at_located_element" not in reasons:
        reasons.append("reported_value_not_found_in_difference")
    out["manual_spec_lookup_required"] = bool(reasons)
    out["manual_lookup_reasons"] = reasons
    return out


# =========================================================================== identical before/after investigation

def _bare_ref(v: Any) -> Optional[str]:
    return v["$ref"] if isinstance(v, dict) and set(v) == {"$ref"} and isinstance(v["$ref"], str) else None


def investigate(c: dict, raw: list[dict], base: dict, rev: dict) -> dict:
    e = c["evidence"]
    bv, rv = e.get("base_value"), e.get("revision_value")
    rid, f = representative_finding(c, raw)
    row: dict[str, Any] = {
        "candidate_id": c["candidate_id"], "pair_id": c["pair_id"], "api_identity": c["api_identity"],
        "rule_id": c["rule_id"], "change_type": c["change_type"], "grouping_method": c["grouping"]["method"],
        "n_raw_findings": len(c["raw_finding_ids"]), "representative_raw_finding_id": rid,
        "raw_finding_text": f.get("text"), "raw_operation": f"{f.get('operation')} {f.get('path')}",
        "original_base_value": bv, "original_revision_value": rv,
    }
    ref_b, ref_r = _bare_ref(bv), _bare_ref(rv)
    if ref_b and ref_r:
        row["value_kind"] = "bare_ref"
        tb, _ = deref(base, bv)
        tr, _ = deref(rev, rv)
        row["ref"] = ref_b if ref_b == ref_r else f"{ref_b} -> {ref_r}"
        if tb is None or tr is None:
            row["reference_resolution"] = "unresolved"
            row["outcome"] = "needs_manual_investigation"
        else:
            d = Differ(base, rev).run(tb, tr)
            row["reference_resolution"] = "resolved"
            row["definitions"] = "differ" if d.diffs else "unchanged"
            row["differences"] = d.diffs[:10]
            row["outcome"] = "extraction_incomplete" if d.diffs else "needs_manual_investigation"
            row["change_visible_at_location"] = visible(c["rule_id"], f.get("text", ""), d.diffs)
    else:
        row["value_kind"] = "truncated_value" if isinstance(bv, str) and bv.endswith(TRUNC_MARK) else "full_value"
        res = resolve_record(c, raw, base, rev)
        row["relocated_base_pointer"] = res["base"].get("pointer")
        row["relocated_revision_pointer"] = res["revision"].get("pointer")
        row["relocation"] = f"{res['base']['status']}/{res['revision']['status']}"
        diffs = (res["difference"] or {}).get("differences")
        req = (res["difference"] or {}).get("parent_required_change")
        if diffs is None:
            row["definitions"] = "not_comparable"
            row["outcome"] = "needs_manual_investigation"
        else:
            row["definitions"] = "differ" if diffs else "unchanged"
            row["differences"] = diffs[:10]
            if diffs:
                row["outcome"] = "extraction_incomplete"
            elif req:
                # The property definition is genuinely identical; the reported change is the parent's `required` list.
                row["outcome"] = "values_genuinely_unchanged"
                row["parent_required_change"] = req
            else:
                row["outcome"] = "needs_manual_investigation"
        row["change_visible_at_location"] = res["change_visible_at_location"]
    if row.get("definitions") == "differ" and row.get("change_visible_at_location") is False:
        row["outcome"] = "needs_manual_investigation"  # something differs, but not the reported value
    row["manual_investigation_done"] = False
    return row


# =========================================================================== orchestration

def run(root: Path, ann_dir: Path, audit_dir: Path, *, force: bool = False, log=print) -> dict:
    candidates, prov, checksums = load_dataset(root)
    pool, _ = split_pool(candidates)
    frame = [json.loads(line) for line in (ann_dir / "sampling_frame.jsonl").read_text().splitlines() if line]
    selected = {r["candidate_id"]: r["sample_set"] for r in frame if r["sample_set"]}
    identical = {c["candidate_id"] for c in pool if "identical_before_after" in before_after_flags(c)}
    by_pair: dict[str, list[dict]] = defaultdict(list)
    for c in pool:
        if c["candidate_id"] in selected or c["candidate_id"] in identical:
            by_pair[c["pair_id"]].append(c)

    resolved, investigated = [], []
    for pair in sorted(by_pair):
        base, rev = load_pair_specs(root, prov[pair])
        raw = load_raw(root, prov[pair])
        for c in sorted(by_pair[pair], key=lambda c: c["candidate_id"]):
            if c["candidate_id"] in selected:
                resolved.append(resolve_record(c, raw, base, rev))
            if c["candidate_id"] in identical:
                investigated.append(investigate(c, raw, base, rev))
        del base, rev, raw
        log(f"resolved   {pair}")

    inv_summary = summarize_investigation(investigated)
    res_summary = {
        "n_records": len(resolved),
        "by_sample_set": dict(Counter(selected[r["candidate_id"]] for r in resolved)),
        "manual_spec_lookup_required": dict(Counter(selected[r["candidate_id"]] for r in resolved
                                                    if r["manual_spec_lookup_required"])),
        "manual_lookup_reasons": dict(Counter(x for r in resolved for x in r["manual_lookup_reasons"])),
        "side_status": dict(Counter(f"{r['base']['status']}/{r['revision']['status']}" for r in resolved)),
        "change_visible_at_location": dict(Counter(str(r["change_visible_at_location"]) for r in resolved)),
    }
    summary = {"evidence_version": EVIDENCE_VERSION, "candidate_files_uncompressed_sha256": checksums,
               "spec_files_verified_against_provenance": True,
               "identical_before_after_investigation": inv_summary, "selected_record_resolution": res_summary,
               "manual_verification_done": False}
    results = {
        ann_dir / "resolved_evidence.jsonl": write_jsonl(ann_dir / "resolved_evidence.jsonl", resolved, force=force),
        audit_dir / "identical_evidence_investigation.jsonl": write_jsonl(
            audit_dir / "identical_evidence_investigation.jsonl", investigated, force=force),
        audit_dir / "identical_evidence_investigation.csv": write_text(
            audit_dir / "identical_evidence_investigation.csv",
            csv_text(investigated, INVESTIGATION_COLS), force=force),
        audit_dir / "evidence_resolution_summary.json": write_text(
            audit_dir / "evidence_resolution_summary.json", dumps(summary), force=force),
    }
    for p, outcome in results.items():
        log(f"{outcome:9s} {p}")
    return summary


INVESTIGATION_COLS = [
    "candidate_id", "pair_id", "api_identity", "rule_id", "change_type", "grouping_method", "n_raw_findings",
    "representative_raw_finding_id", "raw_operation", "raw_finding_text", "value_kind", "ref",
    "reference_resolution", "relocation", "relocated_base_pointer", "relocated_revision_pointer", "definitions",
    "change_visible_at_location", "outcome", "parent_required_change", "differences", "original_base_value", "original_revision_value",
    "manual_investigation_done",
]


def summarize_investigation(rows: list[dict]) -> dict:
    refs = [r for r in rows if r["value_kind"] == "bare_ref"]
    other = [r for r in rows if r["value_kind"] != "bare_ref"]
    return {
        "n_records": len(rows),
        "bare_ref": {
            "n": len(refs),
            "successfully_resolved": sum(r["reference_resolution"] == "resolved" for r in refs),
            "definitions_differ": sum(r.get("definitions") == "differ" for r in refs),
            "definitions_unchanged": sum(r.get("definitions") == "unchanged" for r in refs),
            "unresolved_or_ambiguous": sum(r["reference_resolution"] != "resolved" for r in refs),
        },
        "other_identical_values": {
            "n": len(other),
            "by_value_kind": dict(Counter(r["value_kind"] for r in other)),
            "definitions": dict(Counter(r["definitions"] for r in other)),
            "by_value_kind_and_definitions": dict(Counter(f"{r['value_kind']}/{r['definitions']}" for r in other)),
        },
        "outcome": dict(Counter(r["outcome"] for r in rows)),
        "change_visible_at_location": dict(Counter(str(r.get("change_visible_at_location")) for r in rows)),
        "excluded_records": 0,
    }
