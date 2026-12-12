"""EngineRunner: threads, pause/step/resume, commands, quit, crashes. No sleeps for sync."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from src.domain.debate import DebateConfig
from src.engine import commands
from src.engine.engine import DebateEngine, EventSink
from src.engine.runner import EngineRunner
from src.llm.fake import FakeRuntime
from src.storage.debates import DebateStore
from src.storage.paths import DataLayout
from tests.engine_helpers import ScriptedDebate, make_record

CFG = DebateConfig(max_rounds=1, min_turns_per_agent=2)


def build(script: Any = None, *, latency: threading.Event | None = None, store: Any = None,
          start_paused: bool = False, config: DebateConfig = CFG) -> tuple[EngineRunner, FakeRuntime, list[Any]]:
    record = make_record(config=config)
    runtime = FakeRuntime(script or ScriptedDebate(), latency=latency)
    sink = EventSink(store, record.situation_slug, record.debate_id)
    engine = DebateEngine(record, runtime, sink, store=store, retry_delay_s=0.0, sleep=lambda _s: None)
    return EngineRunner(engine, sink, start_paused=start_paused), runtime, sink.history


def wait_for(runner: EngineRunner, event_type: str, timeout: float = 5.0) -> Any:
    """Block on the event queue until an event of ``event_type`` arrives."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            event = runner.events.get(timeout=0.05)
        except Exception:
            continue
        if event.type.value == event_type:
            return event
    raise AssertionError(f"no {event_type} event")


def test_a_runner_runs_a_whole_debate_in_its_worker_thread() -> None:
    runner, _, history = build()
    runner.start()
    assert runner.join(10)
    assert runner.engine.record.status == "completed" and runner.error is None
    assert history[-1].type.value == "saved"


def test_pause_is_announced_at_once_and_takes_effect_after_the_inflight_call() -> None:
    gate = threading.Event()
    runner, runtime, history = build(latency=gate)
    runner.start()
    # The worker is blocked in the first (priming) call until the gate opens.
    runner.send(commands.Pause())
    assert [e.type.value for e in history if e.type.value in ("pause_requested", "paused")] == ["pause_requested"]
    gate.set()
    wait_for(runner, "paused")
    assert runner.paused
    calls_when_paused = len(runtime.calls)
    # While paused nothing else runs.
    assert runner.engine.snapshot()["status"] == "paused"
    for _ in range(2):  # the first step begins the round, the second plays a turn
        runner.send(commands.Step())
        wait_for(runner, "step_done")
    assert len(runtime.calls) == calls_when_paused + 1
    runner.send(commands.Quit())
    assert runner.join(10)


def test_step_runs_exactly_one_work_item_then_stays_paused() -> None:
    runner, runtime, history = build(start_paused=True)
    runner.start()
    wait_for(runner, "paused")
    base = len(runner.engine.record.turns)
    assert base == 0
    runner.send(commands.Step())  # begins the round (no LLM call yet)
    wait_for(runner, "step_done")
    runner.send(commands.Step())  # first real turn
    wait_for(runner, "step_done")
    assert len(runner.engine.record.turns) == 1 and runner.paused
    runner.send(commands.Quit())
    assert runner.join(10)


def test_resume_continues_automatically_to_the_end() -> None:
    runner, _, _ = build(start_paused=True)
    runner.start()
    wait_for(runner, "paused")
    runner.send(commands.Resume())
    assert runner.join(10)
    assert runner.engine.record.status == "completed"


def test_quit_aborts_the_inflight_session_and_saves_interrupted(data_root: Path) -> None:
    gate = threading.Event()
    store = DebateStore(DataLayout(data_root))
    runner, runtime, _ = build(latency=gate, store=store)
    runner.start()
    assert runtime.call_started.wait(5)  # a call is now blocked in flight
    runner.send(commands.Quit())
    assert runtime.abort_count == 1  # the in-flight session got abort()
    gate.set()
    assert runner.join(10)
    assert runner.engine.record.status == "interrupted"
    assert store.load("s", runner.engine.record.debate_id).status == "interrupted"


def test_commands_apply_while_paused() -> None:
    runner, _, history = build(start_paused=True)
    runner.start()
    wait_for(runner, "paused")
    runner.send(commands.Step())
    wait_for(runner, "step_done")
    runner.send(commands.Fact("hecho nuevo"))
    runner.send(commands.Ask("ana", "¿y tú?"))
    runner.send(commands.More("1", 3))
    runner.send(commands.Ask("fantasma", "¿?"))
    runner.send(commands.Quit())
    assert runner.join(10)
    types = [e.type.value for e in history]
    assert "fact_injected" in types and "question_answered" in types and "extra_turns_granted" in types
    errors = [e for e in history if e.type.value == "error"]
    assert errors and "fantasma" in errors[0].data["message"]


def test_vote_command_goes_to_the_vote() -> None:
    runner, _, _ = build(start_paused=True)
    runner.start()
    wait_for(runner, "paused")
    runner.send(commands.Step())
    wait_for(runner, "step_done")
    runner.send(commands.Vote())
    runner.send(commands.Resume())
    assert runner.join(10)
    assert runner.engine.record.status == "completed" and len(runner.engine.record.votes) == 4


def test_close_command_closes_without_votes() -> None:
    runner, _, _ = build(start_paused=True)
    runner.start()
    wait_for(runner, "paused")
    runner.send(commands.Close())
    runner.send(commands.Resume())
    assert runner.join(10)
    assert runner.engine.record.status == "closed" and runner.engine.record.outcome.label == "cerrado"


def test_an_unexpected_exception_in_the_worker_saves_the_record_as_failed(data_root: Path) -> None:
    store = DebateStore(DataLayout(data_root))

    def explode(label: str, prompt: str, index: int) -> str:
        if "Nueva discusión privada" in prompt:
            raise RuntimeError("kaput")
        return ScriptedDebate()(label, prompt, index)

    runner, _, _ = build(explode, store=store)
    runner.start()
    assert runner.join(10)
    assert isinstance(runner.error, RuntimeError)
    loaded = store.load("s", runner.engine.record.debate_id)
    assert loaded.status == "failed"


def test_a_keyboard_interrupt_in_the_worker_saves_interrupted(data_root: Path) -> None:
    store = DebateStore(DataLayout(data_root))

    def interrupt(label: str, prompt: str, index: int) -> str:
        if "Nueva discusión privada" in prompt:
            raise KeyboardInterrupt
        return ScriptedDebate()(label, prompt, index)

    runner, _, _ = build(interrupt, store=store)
    runner.start()
    assert runner.join(10)
    assert store.load("s", runner.engine.record.debate_id).status == "interrupted"
