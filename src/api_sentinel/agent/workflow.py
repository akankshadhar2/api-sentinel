"""The API Sentinel agent: coordinates impact analysis, test generation, validation, execution and memory.

For one API change (a ``Task``) the agent calls these tools, in this order, and logs each call in a trace:

    1. retrieve_memory   similar past changes with verified tests (memory/), never from the same spec pair
    2. generate_tests    Workstream 2's TestGenerator (validation and one validator-feedback repair are inside it)
    3. execute_tests     Workstream 2's verify_test: run each valid test on V1 and V2, judge the outcome
    4. execution feedback   if any test is invalid / wrong about V1 / errored and rounds remain, show the model
                         what V1 actually did and go back to 2 (V2 results are never shown)
    5. store_memory      remember the change and its verified tests for later tasks

The policy is a fixed, documented state machine rather than free-form LLM planning: every run is reproducible, the
cost is bounded (at most ``1 + max_feedback_rounds`` generation calls, each with Workstream 2's own repair limit),
and no step can be skipped or invented by the model. The LLM is used where it adds value (writing tests); the
deterministic tools decide what is true.

Final test suite of a change: every conclusive test from every round (duplicates removed), then the last round's
non-conclusive tests, capped at ``max_tests``. Metrics therefore see the same number of tests per change as
Workstream 2 when feedback is off.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from api_sentinel.schemas import ChangeRecord
from api_sentinel.test_generation.comparator import invalid_verdict
from api_sentinel.test_generation.generator import GenerationConfig, GenerationResult, TestGenerator
from api_sentinel.test_generation.models import TestCase, TestVerdict
from api_sentinel.test_generation.pipeline import verify_test
from api_sentinel.test_generation.spec_context import Spec

from ..memory.retrieval import Hit, Retriever
from ..memory.store import CONCLUSIVE, MemoryStore, test_signature
from .clients import ContextClient
from .context import feedback_section, memory_section, needs_feedback

AGENT_VERSION = "agent-0.1"
Target = Callable[[], Any]   # returns a fresh ASGI app or a base URL string


@dataclass
class AgentConfig:
    memory_enabled: bool = True
    k: int = 3
    min_score: float = 0.35
    exclusion: str = "pair"            # "pair" | "path" (see memory.retrieval)
    feedback_enabled: bool = True
    max_feedback_rounds: int = 1
    store_results: bool = True         # remember verified tests for later tasks (online memory)
    max_tests: int = 6

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "AgentConfig":
        unknown = set(d) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError(f"unknown agent settings: {sorted(unknown)}")
        cfg = cls(**d)
        if cfg.max_feedback_rounds < 0 or cfg.max_tests < 1 or cfg.k < 1:
            raise ValueError("max_feedback_rounds >= 0, max_tests >= 1 and k >= 1 are required")
        return cfg


@dataclass
class Task:
    """One change to test. ``seeded_regression`` / ``gold_label`` are for evaluation only; the agent never reads them."""

    task_id: str
    change: ChangeRecord
    v1_spec: Spec
    v2_spec: Spec
    v1_target: Target
    v2_target: Target
    impact: Optional[dict] = None
    seeded_regression: Optional[bool] = None
    gold_label: Optional[str] = None
    case_id: Optional[str] = None


@dataclass
class Round:
    index: int
    generation: GenerationResult
    results: list[tuple[Optional[TestCase], TestVerdict]]
    context_chars: int


@dataclass
class AgentResult:
    task: Task
    rounds: list[Round]
    final: list[tuple[Optional[TestCase], TestVerdict]]
    hits: list[Hit]
    trace: list[dict[str, Any]] = field(default_factory=list)
    stored_tests: int = 0

    @property
    def feedback_rounds(self) -> int:
        return len(self.rounds) - 1

    def outcomes(self) -> list[str]:
        return [getattr(v.outcome, "value", v.outcome) for _t, v in self.final]


def _outcome(v: TestVerdict) -> str:
    return getattr(v.outcome, "value", v.outcome)


class Agent:
    def __init__(self, client: Any, gen_cfg: GenerationConfig, model_name: str, cfg: AgentConfig,
                 memory: Optional[MemoryStore] = None, *, run_id: Optional[str] = None,
                 log: Callable[[str], None] = lambda _m: None):
        if cfg.memory_enabled and memory is None:
            raise ValueError("memory_enabled requires a MemoryStore")
        self.cfg = cfg
        self.client = ContextClient(client)
        self.generator = TestGenerator(self.client, gen_cfg, model_name)
        self.memory = memory
        self.retriever = Retriever(memory, k=cfg.k, min_score=cfg.min_score, exclusion=cfg.exclusion) \
            if memory is not None else None
        self.run_id = run_id
        self.log = log

    # ------------------------------------------------------------------ tools

    def _tool(self, trace: list, name: str, fn: Callable[[], Any], summary: Callable[[Any], dict]) -> Any:
        start = time.perf_counter()
        out = fn()
        trace.append({"step": len(trace) + 1, "tool": name, "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                      **summary(out)})
        self.log(f"  [{name}] {json.dumps(summary(out), sort_keys=True)[:160]}")
        return out

    def _execute(self, task: Task, gen: GenerationResult) -> list[tuple[Optional[TestCase], TestVerdict]]:
        out = []
        for cand in gen.final:
            if cand.index < 0:
                continue  # set-level problem (unparseable output, too few tests): recorded in the generation
            if not cand.valid:
                test_id = cand.test.test_id if cand.test else f"{task.change.change_id}-a{cand.attempt}-t{cand.index + 1}"
                out.append((cand.test, invalid_verdict(test_id, task.change.change_id, cand.errors)))
                continue
            out.append((cand.test, verify_test(cand.test, task.v1_spec, task.v1_target, task.v2_target, task.change,
                                               skip_validation=True)))
        return out

    # ------------------------------------------------------------------ main loop

    def run(self, task: Task) -> AgentResult:
        trace: list[dict[str, Any]] = []
        hits: list[Hit] = []
        if self.cfg.memory_enabled and self.retriever is not None:
            hits = self._tool(trace, "retrieve_memory", lambda: self.retriever.retrieve(task.change),
                              lambda hs: {"hits": [{"change_id": h.item.change_id, "source": h.item.source,
                                                    "score": h.score, "tests": len(h.tests)} for h in hs]})
        mem_text = memory_section(hits)

        rounds: list[Round] = []
        feedback = ""
        max_rounds = 1 + (self.cfg.max_feedback_rounds if self.cfg.feedback_enabled else 0)
        for r in range(max_rounds):
            self.client.extra = "\n\n".join(x for x in (mem_text, feedback) if x)
            gen = self._tool(trace, "generate_tests",
                             lambda: self.generator.generate(task.change, task.v1_spec, task.v2_spec, task.impact),
                             lambda g: {"round": r, "attempts": g.provenance.attempts, "error": g.error,
                                        "valid": len(g.valid_tests), "returned": sum(c.index >= 0 for c in g.final),
                                        "context_chars": len(self.client.extra)})
            results = self._tool(trace, "execute_tests", lambda: self._execute(task, gen),
                                 lambda res: {"round": r, "outcomes": [_outcome(v) for _t, v in res]})
            rounds.append(Round(r, gen, results, len(self.client.extra)))
            if gen.error is not None:
                break  # the LLM call failed; retrying with feedback would not help
            if not any(needs_feedback(v) for _t, v in results) and results:
                break
            feedback = feedback_section(results) if results else ""
            if not feedback:
                feedback = ("## Execution feedback from the previous round (V1 only)\n"
                            "No usable tests were returned. Return the required JSON object with "
                            f"{self.generator.cfg.min_tests} to {self.generator.cfg.max_tests} tests.")
            if r + 1 < max_rounds:
                trace.append({"step": len(trace) + 1, "tool": "execution_feedback", "round": r,
                              "fixing": sum(needs_feedback(v) for _t, v in results)})
        self.client.extra = ""

        final = self._select(rounds)
        stored = 0
        if self.memory is not None and self.cfg.store_results:
            stored = self._tool(trace, "store_memory", lambda: self._store(task, final),
                                lambda n: {"verified_tests_stored": n})
        return AgentResult(task=task, rounds=rounds, final=final, hits=hits, trace=trace, stored_tests=stored)

    def _select(self, rounds: list[Round]) -> list[tuple[Optional[TestCase], TestVerdict]]:
        conclusive, seen = [], set()
        for rnd in rounds:
            for test, verdict in rnd.results:
                if _outcome(verdict) in CONCLUSIVE and test is not None:
                    sig = test_signature(test)
                    if sig not in seen:
                        seen.add(sig)
                        conclusive.append((test, verdict))
        # Non-conclusive tests of the last round that produced tests. If a feedback round's LLM call failed, the
        # previous round's failures stay in the suite, so validity is never improved by a failed call.
        produced = [rnd for rnd in rounds if rnd.results]
        rest = [(t, v) for t, v in produced[-1].results if _outcome(v) not in CONCLUSIVE] if produced else []
        return (conclusive + rest)[: self.cfg.max_tests]

    def _store(self, task: Task, final: list[tuple[Optional[TestCase], TestVerdict]]) -> int:
        mid = self.memory.add_change(task.change, "agent-run", run_id=self.run_id)
        n = 0
        for test, verdict in final:
            if test is not None and _outcome(verdict) in CONCLUSIVE:
                n += self.memory.add_test(mid, test, verdict, origin="agent") is not None
        return n


# =========================================================================== rows for metrics

def result_row(res: AgentResult) -> dict[str, Any]:
    """One row in Workstream 2's changes.jsonl format (so its compute_metrics applies) plus an ``agent`` block."""
    rounds = res.rounds
    first = rounds[0].generation if rounds else None
    prov = None
    if rounds:
        p0 = first.provenance.model_dump(mode="json")
        prov = {**p0,
                "attempts": sum(r.generation.provenance.attempts for r in rounds),
                "input_tokens": sum(r.generation.provenance.input_tokens or 0 for r in rounds),
                "output_tokens": sum(r.generation.provenance.output_tokens or 0 for r in rounds),
                "latency_ms": sum(r.generation.provenance.latency_ms for r in rounds)}
    change = res.task.change
    recovered = 0
    if len(rounds) > 1:
        first_ok = {test_signature(t) for t, v in rounds[0].results if t is not None and _outcome(v) in CONCLUSIVE}
        recovered = sum(1 for t, v in res.final
                        if t is not None and _outcome(v) in CONCLUSIVE and test_signature(t) not in first_ok)
    return {
        "case_id": res.task.case_id or change.pair_id,
        "change_id": change.change_id,
        "change_type": getattr(change.change_type, "value", change.change_type),
        "gold_label": res.task.gold_label,
        "seeded_regression": res.task.seeded_regression,
        "generation": None if first is None else {
            "provenance": prov,
            "error": next((r.generation.error for r in rounds if r.generation.error), None),
            "rendered_prompt_sha256": first.rendered_prompt_sha256,
            # first round only, so first_attempt_valid_rate means "the first LLM answer" in every condition
            "candidates": [c.to_dict() for c in first.candidates],
        },
        "verdicts": [{**v.model_dump(mode="json"), "test": t.model_dump(mode="json") if t else None}
                     for t, v in res.final],
        "agent": {
            "version": AGENT_VERSION,
            "change_type": getattr(change.change_type, "value", change.change_type),
            "rounds": len(rounds),
            "feedback_rounds": res.feedback_rounds,
            "round_outcomes": [[_outcome(v) for _t, v in r.results] for r in rounds],
            "recovered_by_feedback": recovered,
            "memory_hits": [{"change_id": h.item.change_id, "change_type": h.item.features["change_type"],
                             "source": h.item.source, "score": h.score, "tests": len(h.tests)} for h in res.hits],
            "context_chars": [r.context_chars for r in rounds],
            "stored_tests": res.stored_tests,
            "trace": res.trace,
        },
    }
