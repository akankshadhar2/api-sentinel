# Memory & feedback page

The *Memory & feedback* page of the demo UI: the results of the retrieval-memory and execution-feedback ablation,
plus live runs of the agent and live retrieval queries. It is part of the demo UI and is served by its server:

```bash
python demo_ui/server.py        # then open http://127.0.0.1:8765/#/memory-feedback
```

| Section | Content |
|---|---|
| Overview | Headline gains, recall, precision and F1 per configuration, detections out of 16, key findings and all metrics |
| Run the agent | Runs the agent on any of the 23 changes in any configuration, or all four side by side, with each tool step streamed as it happens; shows the verdict against ground truth, the memory hits, every round, the tool trace and the final tests with their V1 and V2 responses |
| Per-change results | Outcome of every change under every configuration in the recorded experiments, with the tests of each |
| Generation and statistics | Outcomes of every generated test by round, and paired exact McNemar tests against the baseline |
| Retrieval | Live retrieval explorer (query, k, exclusion, threshold, with each score broken into its weighted parts), retrieval quality against a random baseline, and the top three retrieved changes for every query |
| Method and reproduction | Agent pipeline, configurations, experimental setup and reproduction commands |

## Run modes

| Mode | What runs | Requirements |
|---|---|---|
| Recorded gpt-4.1 | Retrieval, validation and execution on the V1 and V2 services run for real; the model's answers are replayed from Experiment B's recording. With memory on, the earlier changes of the run are replayed first so the online memory matches the experiment, and every run reproduces the experiment's outcome exactly. | None (offline) |
| Live gpt-4.1 | The same agent and settings, with the model called through the OpenAI API. Responses are recorded under `results/_scratch/dashboard/`. The page asks for confirmation before each live run. | `OPENAI_API_KEY` in `.env` |

Experiment A (Qwen2.5-14B) was recorded on an earlier benchmark revision, so its prompts differ from the current
benchmark's; its results are shown from the run files and it is not re-executed.

The server listens on 127.0.0.1 only and never sends the API key to the page. An `OPENAI_API_KEY` set in the system
environment takes precedence over `.env`.

## Files

| File | Role |
|---|---|
| `api.py` | Backend mounted by `demo_ui/server.py`: `/mf/app.js`, `/mf/style.css`, `/mf/data.js` (rebuilt from the run files on each request), `/api/mf/status`, `/api/mf/retrieve` and the streaming `/api/mf/run` |
| `live.py` | Agent runs and retrieval queries behind the API |
| `build.py` | Builds the results data from `results/agent/`; `python demo/ws3_dashboard/build.py` regenerates `data.js` |
| `app.js`, `style.css` | The page; `demo_ui/static/app.js` loads them when the page is opened and calls `MemoryFeedback.mount` |

`tests/test_agent/test_ws3_dashboard.py` checks that `data.js` is current and agrees with the report, that recorded
runs reproduce the experiment exactly, that retrieval scores decompose into their parts, that the page is registered
in the demo UI, and the demo UI server's endpoints for it.
