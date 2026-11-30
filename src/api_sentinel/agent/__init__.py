"""Workstream 3: the API Sentinel agent (tool orchestration, retrieval memory, execution feedback).

    Agent(client, GenerationConfig(), model, AgentConfig(), memory).run(task) -> AgentResult
    benchmark_tasks(cases) / handoff_tasks(root, cases)    tasks from the benchmark or Workstream 1 hand-offs
    run_experiment(cfg)                                   memory / feedback conditions, metrics, comparison
    run_impact_memory(cfg)                                WS1 impact classification with vs without memory

See docs/AGENT_MEMORY.md.
"""

from .clients import ContextClient, RecordingClient, ReplayClient
from .tasks import benchmark_tasks, handoff_tasks
from .workflow import AGENT_VERSION, Agent, AgentConfig, AgentResult, Task, result_row

__all__ = ["AGENT_VERSION", "Agent", "AgentConfig", "AgentResult", "ContextClient", "RecordingClient",
           "ReplayClient", "Task", "benchmark_tasks", "handoff_tasks", "result_row"]
