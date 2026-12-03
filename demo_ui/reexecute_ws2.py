"""Re-execute recorded Workstream 2 tests offline (no LLM, no API key, no network).

Takes one benchmark pair's row from a recorded ``changes.jsonl`` (Workstream 2 runner output), parses every recorded
test with the project's own ``TestCase`` model and runs it again through ``verify_on_case``: validation, then the
request against fresh in-process V1 and V2 mock services, then the judge. Only the generated tests come from the
recording; the execution results are new. The recorded row is never modified; a new ``changes.jsonl`` with the fresh
verdicts (same shape) is written to ``--out``.

Run inside a checkout of main with its interpreter (the server does this):

    PYTHONPATH=src python <path>/demo_ui/reexecute_ws2.py --records <changes.jsonl> --case <pair> --out <dir>
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--records", required=True)
    p.add_argument("--case", required=True)
    p.add_argument("--benchmark", default="benchmark/v0.1")
    p.add_argument("--out", required=True)
    args = p.parse_args(argv)

    from api_sentinel.test_generation.benchmark import load_benchmark
    from api_sentinel.test_generation.models import TestCase
    from api_sentinel.test_generation.pipeline import verify_on_case

    rows = [json.loads(x) for x in Path(args.records).read_text().splitlines() if x.strip()]
    row = next((r for r in rows if r["case_id"] == args.case), None)
    if row is None:
        print(f"error: no recorded row for {args.case}", file=sys.stderr)
        return 2
    case = next(iter(load_benchmark(args.benchmark, [args.case])))
    fresh, compare = [], []
    t0 = time.time()
    for v in row["verdicts"]:
        test = TestCase.model_validate(v["test"])
        nv = verify_on_case(test, case).model_dump(mode="json")
        nv["test"] = v["test"]
        fresh.append(nv)
        same_status = all(((nv.get(k) or {}).get("status_code") == (v.get(k) or {}).get("status_code")) for k in ("v1", "v2"))
        same_body = all(((nv.get(k) or {}).get("body") == (v.get(k) or {}).get("body")) for k in ("v1", "v2"))
        compare.append({"test_id": v["test_id"], "recorded": v["outcome"], "reexecuted": nv["outcome"],
                        "same_outcome": nv["outcome"] == v["outcome"], "same_status": same_status,
                        "same_body": same_body})
        print(f"{v['test_id']}: recorded {v['outcome']} -> re-executed {nv['outcome']}")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "changes.jsonl").write_text(json.dumps({**row, "verdicts": fresh}) + "\n")
    summary = {"case": args.case, "tests": len(compare), "all_outcomes_match": all(c["same_outcome"] for c in compare),
               "all_status_match": all(c["same_status"] for c in compare), "per_test": compare,
               "execution_s": round(time.time() - t0, 3)}
    (out / "comparison.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps({k: summary[k] for k in ("case", "tests", "all_outcomes_match", "all_status_match")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
