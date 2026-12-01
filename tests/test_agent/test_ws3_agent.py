"""Agent workflow: tool order, execution feedback, memory use, and the integrity rules (Workstream 3)."""

import json

import pytest
from ws3_helpers import BENCHMARK, HANDOFF_ROOT, ROUND1, ROUND2, ScriptedLLM

from api_sentinel.agent import Agent, AgentConfig, benchmark_tasks, handoff_tasks, result_row
from api_sentinel.agent.clients import ContextClient, RecordingClient, ReplayClient
from api_sentinel.agent.context import FEEDBACK_HEADER, MEMORY_HEADER
from api_sentinel.experiments.llm import LLMError, LLMFatalError
from api_sentinel.memory import MemoryStore, seed_from_benchmark
from api_sentinel.test_generation.benchmark import load_benchmark
from api_sentinel.test_generation.evaluation import compute_metrics
from api_sentinel.test_generation.generator import GenerationConfig

GEN = GenerationConfig(include_spec=True, include_impact=False, min_tests=3, max_tests=6, max_attempts=1)


@pytest.fixture(scope="module")
def cases():
    return load_benchmark(BENCHMARK)


@pytest.fixture
def email_task(cases):
    case = next(c for c in cases if c.case_id == "users-email-removed")
    (task,) = benchmark_tasks([case])
    return task


def agent(llm, memory=None, **cfg) -> Agent:
    return Agent(llm, GEN, "scripted", AgentConfig(**{"memory_enabled": memory is not None, **cfg}), memory,
                 run_id="test")


def test_feedback_round_fixes_a_test_that_was_wrong_about_v1(email_task):
    llm = ScriptedLLM([ROUND1, ROUND2])
    res = agent(llm, feedback_enabled=True).run(email_task)
    assert [[o for o in r] for r in [[str(v.outcome.value) for _t, v in rnd.results] for rnd in res.rounds]] == [
        ["CONFIRMED_REGRESSION", "COMPATIBLE", "INCONCLUSIVE"],
        ["CONFIRMED_REGRESSION", "COMPATIBLE", "COMPATIBLE"]]
    assert sorted(res.outcomes()) == ["COMPATIBLE", "COMPATIBLE", "CONFIRMED_REGRESSION"]
    row = result_row(res)
    assert row["agent"]["recovered_by_feedback"] == 1
    assert [s["tool"] for s in res.trace] == ["generate_tests", "execute_tests", "execution_feedback",
                                              "generate_tests", "execute_tests"]
    # the second prompt carries the V1 observation of the wrong test
    feedback_prompt = llm.calls[1][1]
    assert FEEDBACK_HEADER.splitlines()[0] in feedback_prompt
    assert '"name": "Bob"' in feedback_prompt and "/phone" in feedback_prompt


def test_feedback_never_shows_v2_results(email_task):
    llm = ScriptedLLM([ROUND1, ROUND2])
    agent(llm, feedback_enabled=True).run(email_task)
    feedback_prompt = llm.calls[1][1]
    # V1 returns alice@example.com for user 1; V2 omits email. The outcome labels must not leak either.
    for leak in ("CONFIRMED_REGRESSION", "COMPATIBLE", "v2", "V2 response"):
        assert leak not in feedback_prompt.split("## Execution feedback")[1]


def test_no_feedback_round_when_disabled_or_when_everything_is_conclusive(email_task):
    llm = ScriptedLLM([ROUND1])
    res = agent(llm, feedback_enabled=False).run(email_task)
    assert len(res.rounds) == 1 and len(llm.calls) == 1
    llm = ScriptedLLM([ROUND2])
    res = agent(llm, feedback_enabled=True).run(email_task)
    assert len(res.rounds) == 1 and len(llm.calls) == 1


def test_llm_failure_stops_without_retrying(email_task):
    llm = ScriptedLLM([LLMError("boom", kind="api_error")])
    res = agent(llm, feedback_enabled=True).run(email_task)
    assert len(res.rounds) == 1 and res.final == [] and res.rounds[0].generation.error


def test_memory_adds_verified_examples_from_other_pairs_only(email_task, cases):
    memory = MemoryStore()
    seed_from_benchmark(memory, cases)
    llm = ScriptedLLM([ROUND2])
    res = agent(llm, memory, feedback_enabled=False, store_results=True).run(email_task)
    assert res.hits and all(h.item.pair_id != "users-email-removed" for h in res.hits)
    prompt = llm.calls[0][1]
    assert MEMORY_HEADER.splitlines()[0] in prompt
    assert "users-email-removed" not in prompt.split(MEMORY_HEADER.splitlines()[0])[1]
    assert "gold_label" not in prompt and "seeded_regression" not in prompt
    assert res.trace[0]["tool"] == "retrieve_memory" and res.trace[-1]["tool"] == "store_memory"
    assert res.stored_tests == 3
    # the new knowledge is retrievable by other pairs, never by its own
    agent_items = memory.changes(["agent-run"])
    assert len(agent_items) == 1 and agent_items[0].pair_id == "users-email-removed"
    memory.close()


def test_final_suite_is_capped_and_deduplicated(email_task):
    llm = ScriptedLLM([ROUND1, ROUND1])
    res = agent(llm, feedback_enabled=True, max_tests=2).run(email_task)
    assert len(res.final) == 2
    assert [v.outcome.value for _t, v in res.final] == ["CONFIRMED_REGRESSION", "COMPATIBLE"]


def test_rows_feed_workstream_2_metrics(email_task):
    res = agent(ScriptedLLM([ROUND1, ROUND2]), feedback_enabled=True).run(email_task)
    m = compute_metrics([result_row(res)])
    assert m["regression_detection"]["recall"] == 1.0
    assert m["validity"]["first_attempt_valid_rate"] == 1.0   # all 3 first-round tests passed validation
    assert m["cost"]["llm_calls"] == 2


def test_config_rejects_unknown_or_invalid_settings():
    with pytest.raises(ValueError):
        AgentConfig.from_dict({"memory": True})
    with pytest.raises(ValueError):
        AgentConfig.from_dict({"max_tests": 0})
    with pytest.raises(ValueError):
        Agent(ScriptedLLM([]), GEN, "m", AgentConfig(memory_enabled=True), None)


def test_handoff_tasks_use_workstream_1_changes_and_impacts(cases):
    tasks, seeded = handoff_tasks(HANDOFF_ROOT, cases)
    assert set(seeded) <= {c.case_id for c in cases} and len(seeded) >= 20
    email = [t for t in tasks if t.case_id == "users-email-removed"]
    assert len(email) == 1 and email[0].impact is not None and email[0].seeded_regression is True
    assert email[0].change.change_id.startswith("users-email-removed#c-")   # WS1's own change id


def test_context_client_appends_and_records(email_task):
    inner = ScriptedLLM([{"tests": []}])
    c = ContextClient(inner)
    c.extra = "## Memory: x"
    c.complete("s", "u", {})
    assert inner.calls[0][1].startswith("u\n\n## Memory: x") and c.calls[0]["extra_chars"] == len("## Memory: x")


def test_record_then_replay_reproduces_a_run(tmp_path, email_task):
    cassette = tmp_path / "c.jsonl"
    rec = RecordingClient(ScriptedLLM([ROUND1, ROUND2]), cassette)
    a = result_row(agent(rec, feedback_enabled=True).run(email_task))
    b = result_row(agent(ReplayClient(cassette), feedback_enabled=True).run(email_task))
    strip = lambda r: [(v["test_id"], v["outcome"]) for v in r["verdicts"]]  # noqa: E731
    assert strip(a) == strip(b)
    with pytest.raises(LLMFatalError):
        ReplayClient(cassette).complete("not", "recorded", {})
    assert len(cassette.read_text().splitlines()) == 2
    assert all("key" in json.loads(line) for line in cassette.read_text().splitlines())
    # resuming: a new recorder on the same cassette answers known prompts without calling the model
    inner = ScriptedLLM([])
    again = RecordingClient(inner, cassette)
    c = result_row(agent(again, feedback_enabled=True).run(email_task))
    assert strip(c) == strip(a) and inner.calls == [] and again.reused == 2
    assert len(cassette.read_text().splitlines()) == 2


def test_replay_can_treat_a_missing_answer_as_the_failed_call_it_was(tmp_path, email_task):
    # a live call that failed (e.g. timed out) is never recorded; misses="error" replays it as that failure
    cassette = tmp_path / "c.jsonl"
    RecordingClient(ScriptedLLM([ROUND1]), cassette).complete("s", "u", {})
    replay = ReplayClient(cassette, misses="error")
    with pytest.raises(LLMError) as err:
        replay.complete("not", "recorded", {})
    assert err.value.kind == "connection_error" and replay.misses == 1
    row = result_row(agent(ReplayClient(cassette, misses="error")).run(email_task))
    assert row["verdicts"] == [] and "replay" in row["agent"]["trace"][0]["error"]
    with pytest.raises(LLMFatalError):
        ReplayClient(cassette, misses="skip")


def test_resume_survives_a_half_written_line(tmp_path, email_task):
    """Simulates a crash mid-write: the first call is intact, the second line is cut off."""
    cassette = tmp_path / "c.jsonl"
    agent(RecordingClient(ScriptedLLM([ROUND1, ROUND2]), cassette), feedback_enabled=True).run(email_task)
    first, second = cassette.read_text().splitlines()
    cassette.write_text(first + "\n" + second[: len(second) // 2])      # no trailing newline, like a killed write
    inner = ScriptedLLM([ROUND2])                                        # only the lost call is made again
    rec = RecordingClient(inner, cassette)
    assert rec.skipped_lines == 1 and len(rec.cached) == 1
    res = agent(rec, feedback_enabled=True).run(email_task)
    assert rec.reused == 1 and len(inner.calls) == 1
    assert sorted(res.outcomes()) == ["COMPATIBLE", "COMPATIBLE", "CONFIRMED_REGRESSION"]
    # the new row went on its own line, so the file loads cleanly apart from the one broken fragment
    assert len(ReplayClient(cassette).responses) == 2


def test_v2_only_execution_error_is_kept_and_never_fed_back():
    from api_sentinel.agent.context import feedback_section, needs_feedback
    from api_sentinel.test_generation.models import ExecutionResult, TestVerdict

    v1_ok = ExecutionResult(version="v1", status_code=200, body={"id": 1})
    v1_err = ExecutionResult(version="v1", error="connection refused")
    v2_err = ExecutionResult(version="v2", error="server crashed")
    v2_only = TestVerdict(test_id="t", change_id="a#c1", outcome="EXECUTION_ERROR", v1=v1_ok, v2=v2_err)
    both = TestVerdict(test_id="t", change_id="a#c1", outcome="EXECUTION_ERROR", v1=v1_err, v2=v2_err)
    assert not needs_feedback(v2_only)          # may be the regression itself: keep it
    assert needs_feedback(both)                 # the test could not even run on V1: fix it
    assert feedback_section([(None, v2_only)]) == ""   # nothing about V2 reaches the model


def test_failed_feedback_call_keeps_the_first_rounds_failures(email_task):
    llm = ScriptedLLM([ROUND1, LLMError("timeout", kind="connection_error")])
    res = agent(llm, feedback_enabled=True).run(email_task)
    assert len(res.rounds) == 2 and res.rounds[1].generation.error
    # the INCONCLUSIVE round-1 test stays in the final suite instead of silently disappearing
    assert sorted(res.outcomes()) == ["COMPATIBLE", "CONFIRMED_REGRESSION", "INCONCLUSIVE"]
