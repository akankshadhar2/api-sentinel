"""python -m api_sentinel.dataset {discover,collect,report,all,verify,audit,sample,evidence} --root data/real/pilot/v0.1

discover/collect need `gh` (authenticated), oasdiff 1.39.0 and Node.js/npx. verify/audit/sample are offline and
only READ the committed pilot outputs. evidence also reads the (git-ignored) spec cache, checksum-verified.
Exit codes: 0 ok, 1 error/verification failure, 2 refused to overwrite existing different output (use --force).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .store import ConflictError

DEFAULT_SAMPLING_CONFIG = Path("annotations/pilot_v0.1/sampling_config.yaml")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m api_sentinel.dataset")
    p.add_argument("command", choices=["discover", "collect", "report", "all", "verify", "audit", "sample",
                                              "evidence", "check-sample"])
    p.add_argument("--root", default="data/real/pilot/v0.1", type=Path)
    p.add_argument("--config", type=Path, help="defaults to <root>/sources.yaml")
    p.add_argument("--sampling-config", type=Path, default=DEFAULT_SAMPLING_CONFIG,
                   help="audit/sample configuration (seed, quotas)")
    p.add_argument("--out", type=Path, help="sample: defaults to the sampling config's directory; "
                                            "audit: defaults to audit.output_dir in the config")
    p.add_argument("--only", nargs="*", help="limit collect to these identities (does not rewrite the log)")
    p.add_argument("--force", action="store_true", help="replace existing outputs that differ")
    a = p.parse_args(argv)
    try:
        if a.command == "verify":
            from .verify import verify
            problems = verify(a.root)
            for x in problems:
                print(f"FAIL {x}", file=sys.stderr)
            return 1 if problems else 0
        if a.command == "audit":
            from .audit import run as run_audit
            run_audit(a.root, a.sampling_config, a.out, force=a.force)
            return 0
        if a.command == "sample":
            from .sampling import run as run_sample
            run_sample(a.root, a.sampling_config, a.out or a.sampling_config.parent, force=a.force)
            return 0
        if a.command == "check-sample":
            from .sampling import verify_design
            checks = verify_design(a.sampling_config.parent)
            for name, (ok, detail) in checks.items():
                print(f"{'ok' if ok else 'FAIL':4s} {name} ({detail})")
            return 0 if all(ok for ok, _ in checks.values()) else 1
        if a.command == "evidence":
            from .evidence import run as run_evidence
            from .sampling import load_config as load_sampling_config
            audit_dir = Path(load_sampling_config(a.sampling_config)["audit"]["output_dir"])
            run_evidence(a.root, a.sampling_config.parent, audit_dir, force=a.force)
            return 0
        from .pipeline import collect, discover, load_config, report
        cfg = load_config(a.config or a.root / "sources.yaml")
        if a.command in ("discover", "all") and (a.command == "discover" or not (a.root / "selection.json").exists()):
            discover(cfg, a.root, force=a.force)
        if a.command in ("collect", "all"):
            collect(cfg, a.root, force=a.force, only=a.only)
        if a.command in ("report", "all"):
            report(a.root, force=a.force)
    except ConflictError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
