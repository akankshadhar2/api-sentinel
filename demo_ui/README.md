# API Sentinel demo UI

A local web app for running API Sentinel on the 23 benchmark API pairs: change analysis (Workstream 1), test
generation and execution (Workstream 2), memory and feedback (Workstream 3).

There is no build step and nothing is loaded from the internet. It is plain HTML/CSS/JS served by a standard-library
Python server, so it also works offline on presentation day.

## Launch

```bash
python demo_ui/server.py          # then open http://127.0.0.1:8765
```

That is enough for **recorded playback**: the UI steps through the recorded gpt-4.1 run. It needs no backend
checkout, no network and no API key.

To let the UI **run the real pipeline**, point the server at a checkout of `main` (Workstream 3 is merged at `1e73c22`)
and at a Python that has `requirements.txt` installed:

```bash
SENTINEL_CHECKOUT=/path/to/main-checkout \
SENTINEL_PYTHON=/path/to/main-checkout/.venv/bin/python \
python demo_ui/server.py
# add SENTINEL_ALLOW_LIVE=1 to enable live gpt-4.1 runs (paid; reads OPENAI_API_KEY from the checkout's .env)
```

## Sources (shown in the top bar and in Settings)

| Source (Run page) | What runs | Pairs | Needs |
|---|---|---|---|
| Recorded — WS1 + WS2 + WS3 (gpt-4.1, all 23 pairs) — **default** | Nothing is executed; Workstream 3's gpt-4.1 benchmark run (`data/recorded_ws3/`, byte copy of `results/agent/agent-gpt41-benchmark-20261204T034905Z-5ae6f4a0`) is played back. The Memory and Feedback toggles pick one of its four recorded conditions (baseline, memory, feedback, memory + feedback). | all 23 | nothing |
| Re-execute WS1 + WS2 + WS3 tests (offline) | That condition's final tests are run again against fresh V1/V2 mocks (no LLM). | all 23 | checkout of main |
| Recorded — WS1 + WS2 + WS3 (demo run, with call log) | Nothing is executed; the `demo/app.py` recording in `data/recorded/` (memory + feedback on, or both off), with its per-call cassette. | users-email-removed | nothing |
| Recorded — WS1 + WS2 | Nothing is executed; Workstream 2's recorded gpt-4.1 run (`data/recorded_ws2/`, byte copy of `results/test_generation/testgen-gpt41-spec_impact-…`, prompt v2, with WS1 impact reasoning) is played back. **No WS3 memory or feedback.** | all 23 | nothing |
| Re-execute WS1 + WS2 + WS3 recording | `demo/app.py --provider replay`: validation and execution on the V1/V2 mocks really run; LLM answers come from the cassette. | users-email-removed | checkout of main |
| Re-execute WS1 + WS2 tests | `reexecute_ws2.py`: the recorded tests are validated and run again on fresh V1/V2 mocks; the UI shows how many outcomes match the recording. No LLM. | all 23 | checkout of main |
| Live gpt-4.1 (paid) | `demo/app.py --provider openai --record …`. The UI shows an estimate from this pair's recorded token counts and asks for confirmation; the server refuses live runs without `confirm_paid: true`. Actual tokens and cost are shown afterwards. | pairs where WS1 found a contract change | `SENTINEL_ALLOW_LIVE=1`, `OPENAI_API_KEY` |

API keys are removed from the subprocess environment for every offline mode. Without `SENTINEL_ALLOW_LIVE=1` the UI shows:
"Live GPT-4.1 is disabled. Restart the server with SENTINEL_ALLOW_LIVE=1 to enable paid model execution."

Check every replay against its recording (writes `data/replay_check.json`, shown in Settings):

    SENTINEL_CHECKOUT=<checkout of main> SENTINEL_PYTHON=<its python> python demo_ui/verify_replays.py

Backend runs are written to `demo_ui/runs/<timestamp>-<mode>-<config>/` (git-ignored) and shown in the UI through
the same parser as the recorded data. Nothing under `results/` is ever written.

## Where the numbers come from

`bundle.py` builds `data/bundle.json` from these sources. Every source file and its SHA-256 are listed in the bundle
and on the Settings page.

- `data/recorded/users-email-removed/{full,ws2only}/`: the recorded live demo runs from 2026-12-01 (`demo/app.py` on
  `main` + Workstream 3, gpt-4.1-2025-04-14, 2 calls each). Each folder holds `changes.jsonl`, `trace.json`,
  `report.md`, `cassette.jsonl` and, for the memory run, `memory.sqlite`.
- `results/final_annotation_free/…/runs/synthetic-e2e-analyze-v3-…/users-email-removed/`: Workstream 1's hand-off
  (specs, labels, LLM impact, evidence).
- `results/final_annotation_free/…/tables/*.csv`: the evaluation tables.
- `data/sources/ws3_ablation_comparison.csv`: Workstream 3's 2×2 ablation, copied from `origin/feature/agent-memory`
  (provenance file alongside).

```bash
python demo_ui/bundle.py          # rebuild data/bundle.json after any source changes
```

## Tests

```bash
python -m pytest demo_ui/tests -q                  # bundle, server endpoints, frontend logic (node)
SENTINEL_CHECKOUT=… SENTINEL_PYTHON=… python -m pytest demo_ui/tests -q   # + real backend re-execution
```

## Using it

The **Run** page is a run workspace: pick an API pair, choose where results come from, press **Run**.

- Every pair has recorded change analysis (oasdiff, rules, gpt-4.1 impact reasoning) from the committed final run, so
  Compare APIs and Understand impact work offline for all 23 pairs.
- `users-email-removed` also has a recorded end-to-end test run (with and without memory & feedback). Other pairs
  generate and execute tests with **Live gpt-4.1** (backend, paid, about $0.03 per pair).
- The pipeline on the left shows each stage's status and result; click a stage to inspect it, expand any row for
  details (evidence, AI reasoning, test request and checks, V1 vs V2 responses, memory hits, LLM calls).
- Recorded runs play at presentation pace (about 3 s per result, 4.5 s for the verdict). **Pause**, **Show results**,
  or tick **Step through** to advance manually with **Next** or `→` (`←` goes back, `Space` pauses).
- URL options: `?case=<pair>`, `?done=1` (open with results), `?step=1` (step-through), `?autoplay=1`.
- Recorded data works with Wi-Fi off.
