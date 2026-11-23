"""Labeled evaluation datasets.

A dataset split is a JSONL file of normalized change records, each with a gold label:

    {"change_id": "...", "gold_label": "BREAKING", "change_type": "...", ...}

Default location: ``data/<name>/<version>/<split>.jsonl``. The file's SHA-256 is stored
in metadata, and ``reproduce`` refuses to run if the file has changed since.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .provenance import sha256_file


class DatasetError(ValueError):
    pass


@dataclass
class Dataset:
    name: str
    version: str
    split: str
    path: Path
    sha256: str
    records: list[dict[str, Any]] = field(repr=False)
    total_records: int = 0  # before `limit`

    def describe(self, root: Path) -> dict[str, Any]:
        try:
            rel = str(self.path.relative_to(root))
        except ValueError:
            rel = str(self.path)
        return {
            "name": self.name,
            "version": self.version,
            "split": self.split,
            "path": rel,
            "sha256": self.sha256,
            "num_examples": len(self.records),
            "total_examples_in_split": self.total_records,
        }


def dataset_path(ds_cfg: dict, root: Path) -> Path:
    if ds_cfg.get("path"):
        p = Path(ds_cfg["path"])
        return p if p.is_absolute() else root / p
    return root / "data" / ds_cfg["name"] / str(ds_cfg["version"]) / f"{ds_cfg['split']}.jsonl"


def load_dataset(ds_cfg: dict, root: Path, labels: list[str], seed: int) -> Dataset:
    path = dataset_path(ds_cfg, root)
    if not path.is_file():
        raise DatasetError(f"Dataset split not found: {path}")

    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    with open(path) as fh:
        for lineno, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                raise DatasetError(f"{path}:{lineno}: invalid JSON ({exc.msg})") from None
            cid = rec.get("change_id")
            if not cid:
                raise DatasetError(f"{path}:{lineno}: missing change_id")
            if cid in seen:
                raise DatasetError(f"{path}:{lineno}: duplicate change_id {cid!r}")
            if not ds_cfg.get("labeled", True):
                if rec.get("gold_label") is not None:
                    raise DatasetError(
                        f"{path}:{lineno}: dataset.labeled is false but the record carries a gold_label"
                    )
            elif rec.get("gold_label") not in labels:
                raise DatasetError(
                    f"{path}:{lineno}: gold_label {rec.get('gold_label')!r} not in method.labels {labels}"
                )
            seen.add(cid)
            records.append(rec)

    if not records:
        raise DatasetError(f"Dataset split is empty: {path}")

    total = len(records)
    limit = ds_cfg.get("limit")
    if limit is not None and limit < total:
        # Seeded subsample that keeps the file order, so the same seed selects the same examples.
        keep = set(random.Random(seed).sample(range(total), limit))
        records = [r for i, r in enumerate(records) if i in keep]

    return Dataset(
        name=ds_cfg["name"],
        version=str(ds_cfg["version"]),
        split=ds_cfg["split"],
        path=path,
        sha256=sha256_file(path),
        records=records,
        total_records=total,
    )
