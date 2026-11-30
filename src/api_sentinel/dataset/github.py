"""Read-only GitHub access through the authenticated `gh` CLI (no tokens handled by this code).

Only immutable identifiers are used to fetch content (commit SHAs), so a fetch is reproducible.
"""

from __future__ import annotations

import io
import json
import re
import subprocess
import tarfile
from pathlib import Path, PurePosixPath
from typing import Any


class GitHubError(RuntimeError):
    pass


def _gh(args: list[str], *, binary: bool = False) -> Any:
    try:
        out = subprocess.run(["gh", "api", *args], capture_output=True, check=True, timeout=600)
    except FileNotFoundError:
        raise GitHubError("GitHub CLI 'gh' not found; install it and run `gh auth login`") from None
    except subprocess.CalledProcessError as exc:
        raise GitHubError(f"gh api {' '.join(args)} failed: {exc.stderr.decode(errors='replace')[:300]}") from None
    return out.stdout if binary else json.loads(out.stdout)


def list_tags(repo: str) -> list[tuple[str, str]]:
    """All tags as (name, commit_sha). Paginated."""
    out = subprocess.run(
        ["gh", "api", "--paginate", f"repos/{repo}/tags?per_page=100", "--jq", '.[] | [.name, .commit.sha] | @tsv'],
        capture_output=True, text=True, check=True, timeout=600,
    ).stdout
    return [tuple(line.split("\t")) for line in out.splitlines() if line.strip()]  # type: ignore[misc]


def commit_info(repo: str, sha: str) -> dict[str, str]:
    c = _gh([f"repos/{repo}/commits/{sha}"])
    return {"sha": c["sha"], "date": c["commit"]["committer"]["date"], "tree": c["commit"]["tree"]["sha"]}


def last_commit_touching(repo: str, path: str, until_iso: str) -> dict[str, str] | None:
    res = _gh([f"repos/{repo}/commits?path={path}&until={until_iso}&per_page=1"])
    if not res:
        return None
    return {"sha": res[0]["sha"], "date": res[0]["commit"]["committer"]["date"]}


def object_sha(repo: str, commit_sha: str, path: str) -> str | None:
    """git blob SHA of a file, or tree SHA of a directory, at a commit. None if absent."""
    parent = str(PurePosixPath(path).parent)
    name = PurePosixPath(path).name
    tree = commit_info(repo, commit_sha)["tree"]
    if parent not in ("", "."):
        for part in PurePosixPath(parent).parts:
            entries = _gh([f"repos/{repo}/git/trees/{tree}"])["tree"]
            match = [e for e in entries if e["path"] == part and e["type"] == "tree"]
            if not match:
                return None
            tree = match[0]["sha"]
    entries = _gh([f"repos/{repo}/git/trees/{tree}"])["tree"]
    match = [e for e in entries if e["path"] == name]
    return match[0]["sha"] if match else None


def download_file(repo: str, commit_sha: str, path: str) -> bytes:
    return _gh(["-H", "Accept: application/vnd.github.raw", f"repos/{repo}/contents/{path}?ref={commit_sha}"],
               binary=True)


def download_tarball(repo: str, commit_sha: str) -> bytes:
    return _gh([f"repos/{repo}/tarball/{commit_sha}"], binary=True)


def extract_subtree(tarball: bytes, subdir: str, dest: Path) -> int:
    """Extract only `subdir/` from a GitHub tarball (top-level folder stripped). Returns file count."""
    count = 0
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
        for m in tar.getmembers():
            parts = PurePosixPath(m.name).parts
            if len(parts) < 2:
                continue
            rel = PurePosixPath(*parts[1:])
            if not (str(rel) == subdir or str(rel).startswith(subdir.rstrip("/") + "/")):
                continue
            if not (m.isfile() or m.isdir()) or ".." in rel.parts:
                continue  # no links, no path traversal
            target = dest / rel
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(m).read())  # type: ignore[union-attr]
            count += 1
    return count


def license_evidence(repo: str, commit_sha: str) -> dict[str, str]:
    lic = _gh([f"repos/{repo}/license"])
    path = lic["path"]
    sha = object_sha(repo, commit_sha, path)
    if sha is None:
        raise GitHubError(f"{repo}: {path} not present at {commit_sha}")
    return {
        "spdx": lic["license"]["spdx_id"],
        "license_path": path,
        "license_blob_sha": sha,
        "license_url": f"https://github.com/{repo}/blob/{commit_sha}/{path}",
    }


_VERSION_RE = re.compile(r"(\d+)")


def version_key(tag: str) -> tuple:
    """Numeric sort key for tags like v2602, 2.11.1, v2.63.0, 20.1.0."""
    return tuple(int(x) for x in _VERSION_RE.findall(tag))
