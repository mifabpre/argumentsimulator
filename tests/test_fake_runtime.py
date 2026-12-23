"""The scriptable fake runtime used by every later test."""

from __future__ import annotations

import threading

import pytest

from src.errors import LLMError
from src.llm.fake import FakeRuntime
from src.llm.port import LLMRuntime, LLMSession


def test_fake_runtime_satisfies_the_port() -> None:
    runtime = FakeRuntime({})
    assert isinstance(runtime, LLMRuntime)
    assert isinstance(runtime.open_session("a"), LLMSession)


def test_replies_are_consumed_in_order_per_label() -> None:
    runtime = FakeRuntime({"alvaro": ["uno", "dos"], "pepe": ["tres"]})
    alvaro = runtime.open_session("alvaro")
    pepe = runtime.open_session("pepe")
    assert alvaro.send("p1") == "uno"
    assert pepe.send("p2") == "tres"
    assert alvaro.send("p3") == "dos"
    assert runtime.calls == [("alvaro", "p1"), ("pepe", "p2"), ("alvaro", "p3")]
    assert runtime.calls_for("alvaro") == ["p1", "p3"]


def test_exceptions_in_the_script_are_raised() -> None:
    runtime = FakeRuntime({"a": [LLMError("fallo simulado"), "ok"]})
    session = runtime.open_session("a")
    with pytest.raises(LLMError, match="fallo simulado"):
        session.send("x")
    assert session.send("y") == "ok"


def test_an_exhausted_script_raises_llm_error() -> None:
    runtime = FakeRuntime({"a": ["solo uno"]})
    session = runtime.open_session("a")
    session.send("x")
    with pytest.raises(LLMError):
        session.send("y")
    with pytest.raises(LLMError):
        runtime.open_session("desconocido").send("z")


def test_one_shot_uses_the_one_shot_label() -> None:
    runtime = FakeRuntime({"one_shot": ["respuesta"]})
    assert runtime.one_shot("prompt") == "respuesta"
    assert runtime.calls == [("one_shot", "prompt")]


def test_callable_script_gets_label_prompt_and_per_label_index() -> None:
    seen: list[tuple[str, str, int]] = []

    def script(label: str, prompt: str, index: int) -> str:
        seen.append((label, prompt, index))
        return f"{label}:{index}"

    runtime = FakeRuntime(script)
    a = runtime.open_session("a")
    assert a.send("x") == "a:0"
    assert runtime.open_session("b").send("y") == "b:0"
    assert a.send("z") == "a:1"
    assert seen == [("a", "x", 0), ("b", "y", 0), ("a", "z", 1)]


def test_context_manager_starts_and_closes() -> None:
    runtime = FakeRuntime({})
    with runtime as active:
        assert active is runtime and runtime.started
    assert runtime.closed and not runtime.started


def test_abort_is_recorded() -> None:
    runtime = FakeRuntime({})
    session = runtime.open_session("a")
    session.abort()
    assert session.aborted and runtime.abort_count == 1


def test_latency_event_blocks_a_call_until_released() -> None:
    gate = threading.Event()
    runtime = FakeRuntime({"a": ["listo"]}, latency=gate)
    results: list[str] = []
    worker = threading.Thread(target=lambda: results.append(runtime.open_session("a").send("x")))
    worker.start()
    worker.join(timeout=0.2)
    assert worker.is_alive() and results == []
    gate.set()
    worker.join(timeout=5)
    assert results == ["listo"]
