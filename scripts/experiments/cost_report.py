"""API spend of Workstream 2 runs, from the token counts recorded in each run's metrics.json.

    python scripts/experiments/cost_report.py                 # results/test_generation
    python scripts/experiments/cost_report.py results/_scratch/test_generation

Prices are USD per 1M tokens for gpt-4.1 (check current OpenAI pricing). The `demo` command writes no results
directory, so its 1-2 calls are not included.
"""

import glob
import json
import sys

PRICE_IN, PRICE_OUT = 2.00, 8.00

root = sys.argv[1] if len(sys.argv) > 1 else "results/test_generation"
total_in = total_out = total_calls = 0
for path in sorted(glob.glob(f"{root}/*/metrics.json")):
    cost = json.load(open(path))["cost"]
    total_in += cost["input_tokens"]
    total_out += cost["output_tokens"]
    total_calls += cost["llm_calls"]
    usd = cost["input_tokens"] / 1e6 * PRICE_IN + cost["output_tokens"] / 1e6 * PRICE_OUT
    print(f"{path.split('/')[-2][:60]:60} calls={cost['llm_calls']:3}  ${usd:.3f}")
usd = total_in / 1e6 * PRICE_IN + total_out / 1e6 * PRICE_OUT
print(f"TOTAL: {total_calls} calls, {total_in:,} input / {total_out:,} output tokens = ${usd:.2f}")
