"""Loading, structural validation, canonical hashing and duplicate detection of OpenAPI specs."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

_BASE_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class _JsonCompatibleLoader(_BASE_LOADER):  # type: ignore[misc,valid-type]
    """Safe YAML loader WITHOUT implicit timestamp parsing.

    OpenAPI documents are JSON-compatible; an unquoted `2024-01-01` is a string in the JSON data model.
    PyYAML would turn it into a datetime (observed in xero_accounting.yaml), breaking hashing and output.
    """


_JsonCompatibleLoader.yaml_implicit_resolvers = {
    key: [(tag, rx) for tag, rx in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for key, resolvers in _BASE_LOADER.yaml_implicit_resolvers.items()
}
_LOADER = _JsonCompatibleLoader


class SpecError(ValueError):
    pass


def load_spec(path: Path) -> dict[str, Any]:
    text = path.read_bytes()
    try:
        if path.suffix == ".json":
            doc = json.loads(text)
        else:
            doc = yaml.load(text, Loader=_LOADER)  # noqa: S506 - safe loader
    except (json.JSONDecodeError, yaml.YAMLError) as exc:
        raise SpecError(f"{path.name}: not parseable ({exc.__class__.__name__})") from None
    if not isinstance(doc, dict):
        raise SpecError(f"{path.name}: top level is not a mapping")
    return doc


def validate_structure(doc: dict[str, Any], expected: str) -> dict[str, Any]:
    """Structural checks required for inclusion. Returns a validation record; raises SpecError on failure.

    This is deliberately structural (version field, info, paths, operations). Full JSON-Schema validation
    of vendor specs is out of scope for the pilot; oasdiff successfully loading the spec is the second
    required check (recorded separately).
    """
    problems: list[str] = []
    if expected == "openapi3":
        v = str(doc.get("openapi", ""))
        if not v.startswith("3."):
            problems.append(f"openapi field is {v!r}, expected 3.x")
    elif expected == "swagger2":
        v = str(doc.get("swagger", ""))
        if v != "2.0":
            problems.append(f"swagger field is {v!r}, expected 2.0")
    else:
        v = ""
    info = doc.get("info")
    if not isinstance(info, dict) or "title" not in info or "version" not in info:
        problems.append("info.title/info.version missing")
    paths = doc.get("paths")
    if not isinstance(paths, dict) or not paths:
        problems.append("paths missing or empty")
    n_ops = 0
    if isinstance(paths, dict):
        for item in paths.values():
            if isinstance(item, dict):
                n_ops += sum(1 for m in item if m in {"get", "put", "post", "delete", "options", "head", "patch", "trace"})
    if n_ops == 0:
        problems.append("no operations")
    if problems:
        raise SpecError("; ".join(problems))
    return {"structural": "passed", "spec_version": v, "n_paths": len(paths), "n_operations": n_ops}


def canonical_sha256(doc: Any) -> str:
    """Hash of the parsed document with sorted keys: equal for byte-different but semantically identical specs."""
    canon = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canon.encode()).hexdigest()


def duplicate_status(base: dict[str, str], revision: dict[str, str]) -> str | None:
    """Return an exclusion reason if the two versions are duplicates, else None.

    Each argument needs 'object_sha' (git), 'original_sha256' (bytes) and/or 'canonical_sha256'.
    """
    if base.get("object_sha") and base.get("object_sha") == revision.get("object_sha"):
        return "identical_bytes"
    if base.get("original_sha256") and base.get("original_sha256") == revision.get("original_sha256"):
        return "identical_bytes"
    if base.get("canonical_sha256") and base.get("canonical_sha256") == revision.get("canonical_sha256"):
        return "semantically_identical"
    return None
