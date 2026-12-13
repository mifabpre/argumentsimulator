"""Debate screen: commands while the engine runs (prompt_toolkit pipe input), Ctrl+C, panel."""

from __future__ import annotations

import threading
from typing import Any

import pytest
from prompt_toolkit import PromptSession
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from src.domain.debate import DebateConfig
from src.engine import commands
from src.engine.engine import DebateEngine, EventSink
from src.engine.runner import EngineRunner
from src.llm.fake import FakeRuntime
from src.ui.tui.debate_screen import DebateCompleter, DebateScreen, run_debate_screen
from tests.engine_helpers import ScriptedDebate, make_record
from tests.tui_helpers import make_ctx, screen_text

CFG = DebateConfig(max_rounds=1, min_turns_per_agent=2)


def build_runner(latency: threading.Event | None = None, config: DebateConfig = CFG):
    record = make_record(config=config)
    runtime = FakeRuntime(ScriptedDebate(), latency=latency)
    sink = EventSink(None, record.situation_slug, record.debate_id)
    engine = DebateEngine(record, runtime, sink, store=None, retry_delay_s=0.0, sleep=lambda _s: None)
    return EngineRunner(engine, sink), runtime


def spy_on(runner: EngineRunner) -> list[Any]:
    sent: list[Any] = []
    original = runner.send

    def send(command: Any) -> None:
        sent.append(command)
        original(command)

    runner.send = send  # type: ignore[method-assign]
    return sent


def wait_for_names(screen: DebateScreen) -> None:
    for _ in range(100):
        screen.drain_once(0.1)
        if screen.view.names:
            return
    raise AssertionError("debate_started never arrived")


# --- command handling (no terminal) -----------------------------------------------------------------


@pytest.fixture
def blocked():
    gate = threading.Event()
    runner, runtime = build_runner(latency=gate)
    sent = spy_on(runner)
    runner.start()
    ctx, reader = make_ctx(["s"])
    screen = DebateScreen(ctx, runner)
    wait_for_names(screen)
    yield screen, sent, gate, reader
    gate.set()
    runner.send(commands.Quit())
    runner.join(10)


def test_typed_lines_become_the_expected_runner_commands(blocked) -> None:
    screen, sent, _, _ = blocked
    for line in ("pause", "fact El agua es gris", "ask ana ¿qué opinas?", "more 1 3", "more 1", "resume", "vote"):
        assert screen.handle(line) is True
    assert sent == [
        commands.Pause(),
        commands.Fact("El agua es gris"),
        commands.Ask("ana", "¿qué opinas?"),
        commands.More("1", 3),
        commands.More("1", 2),
        commands.Resume(),
        commands.Vote(),
        commands.Resume(),  # vote also resumes so a paused debate can vote
    ]


def test_close_and_quit_ask_for_confirmation_first(blocked) -> None:
    screen, sent, _, reader = blocked
    screen.ctx.prompter._read = lambda prompt, completions=None: "n"
    screen.handle("close")
    screen.handle("q")
    assert sent == []
    screen.ctx.prompter._read = lambda prompt, completions=None: "s"
    screen.handle("close")
    assert sent == [commands.Close(), commands.Resume()]


def test_help_status_and_log_are_local_and_usage_errors_are_spanish(blocked) -> None:
    screen, sent, _, _ = blocked
    def end_of_input(prompt: str, completions: Any = None) -> str:
        raise EOFError  # fact/ask without text open the block input, which ends empty here

    screen.ctx.prompter._read = end_of_input
    for line in ("help", "status", "log", "fact", "ask", "ask nadie hola", "more", "bailar"):
        screen.handle(line)
    text = screen_text(screen.ctx)
    assert "Teclas (con la línea vacía" in text and "de 1 · " in text and "Texto vacío" in text
    assert "Todavía no hay conversaciones que alargar." in text  # `more` asks by number; no pair yet
    assert "No conozco a 'nadie'. Personajes: Ana, Beto, Carla, Dani." in text  # names, never slugs
    assert "Comando desconocido 'bailar'" in text
    assert sent == []  # nothing reached the engine


def test_fact_and_ask_without_text_open_the_editor_block(blocked) -> None:
    screen, sent, _, _ = blocked
    lines = iter(["Hecho largo", "con dos líneas", ".fin", "Pregunta larga", ".fin"])
    screen.ctx.prompter._read = lambda prompt, completions=None: next(lines)
    screen.handle("fact")
    screen.handle("ask beto")
    assert sent == [commands.Fact("Hecho largo\ncon dos líneas"), commands.Ask("beto", "Pregunta larga")]


def test_ctrl_c_pauses_a_running_debate_and_offers_to_leave_when_paused(blocked) -> None:
    screen, sent, _, reader = blocked
    screen._on_interrupt()
    assert sent == [commands.Pause()]
    screen.view.state = "en pausa"
    screen.ctx.prompter._read = lambda prompt, completions=None: "n"
    screen._on_interrupt()
    assert sent == [commands.Pause()]  # "no": stay
    screen.ctx.prompter._read = lambda prompt, completions=None: "s"
    screen._on_interrupt()
    assert sent[-1] == commands.Quit()


def test_completion_offers_commands_slugs_and_pair_numbers(blocked) -> None:
    screen, _, _, _ = blocked
    completer = DebateCompleter(screen.view)
    assert {"pause", "resume", "step", "more", "fact", "ask", "status", "help", "vote", "close", "q"} <= set(
        completer.words_for("")
    )
    assert set(completer.words_for("ask ")) == {"ana", "beto", "carla", "dani"}
    assert completer.words_for("more ") == [] or all(w.isdigit() for w in completer.words_for("more "))


# --- the real prompt_toolkit loop on a pipe ---------------------------------------------------------


def run_in_thread(screen: DebateScreen, timeout: float = 20.0) -> str:
    result: list[str] = []
    errors: list[BaseException] = []

    def target() -> None:
        try:
            result.append(screen.run())
        except BaseException as exc:  # surfaced below
            errors.append(exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout)
    assert not thread.is_alive(), "the debate screen did not return"
    if errors:
        raise errors[0]
    return result[0]


def test_commands_typed_while_the_engine_runs_reach_it_and_the_screen_exits_on_quit() -> None:
    gate = threading.Event()
    runner, _ = build_runner(latency=gate)
    sent = spy_on(runner)
    runner.start()
    ctx, _ = make_ctx(["s"])  # confirms "q"
    with create_pipe_input() as pipe:
        ctx.session_factory = lambda: PromptSession(input=pipe, output=DummyOutput())
        screen = DebateScreen(ctx, runner)
        wait_for_names(screen)

        def release_when_quit() -> None:  # the in-flight fake call returns once the user quits
            for _ in range(400):
                if commands.Quit() in sent:
                    break
                threading.Event().wait(0.05)
            gate.set()

        threading.Thread(target=release_when_quit, daemon=True).start()
        pipe.send_text("/pause\r/fact El agua es gris\r/ask ana hola\r/status\r/q\r")
        status = run_in_thread(screen)

    assert sent[:3] == [commands.Pause(), commands.Fact("El agua es gris"), commands.Ask("ana", "hola")]
    assert sent[-1] == commands.Quit()
    assert status == "interrupted"
    assert "de 1 · en marcha" in screen_text(ctx)  # `status` printed the state table while the engine was running


def test_ctrl_c_on_the_pipe_pauses_the_running_debate() -> None:
    gate = threading.Event()
    runner, _ = build_runner(latency=gate)
    sent = spy_on(runner)
    runner.start()
    ctx, _ = make_ctx(["s"])
    with create_pipe_input() as pipe:
        ctx.session_factory = lambda: PromptSession(input=pipe, output=DummyOutput())
        screen = DebateScreen(ctx, runner)
        wait_for_names(screen)

        def finish() -> None:
            for _ in range(400):
                if commands.Pause() in sent:
                    break
                threading.Event().wait(0.05)
            gate.set()
            for _ in range(400):  # once paused, resume so the debate completes
                if screen.view.state == "en pausa":
                    pipe.send_text("resume\r")
                    return
                threading.Event().wait(0.05)

        threading.Thread(target=finish, daemon=True).start()
        pipe.send_text("\x03")
        status = run_in_thread(screen)

    assert sent[0] == commands.Pause()
    assert status == "completed"
    assert commands.Resume() in sent


def test_the_screen_exits_by_itself_when_the_debate_finishes() -> None:
    runner, _ = build_runner()
    runner.start()
    ctx, _ = make_ctx()
    with create_pipe_input() as pipe:
        ctx.session_factory = lambda: PromptSession(input=pipe, output=DummyOutput())
        screen = DebateScreen(ctx, runner)
        assert run_in_thread(screen) == "completed"
    screen.summary()
    text = screen_text(ctx)
    assert "Hubo empate." in text and "Cómo votó cada uno" in text
    assert screen.view.finished and screen.view.state == "terminado"


def test_plain_mode_runs_the_same_events_to_the_end_without_a_command_line() -> None:
    runner, _ = build_runner()
    runner.start()
    ctx, _ = make_ctx(plain=True, interactive=False)
    assert run_debate_screen(ctx, runner) == 0
    assert runner.engine.record.status == "completed"


# --- leaving the screen never leaves the engine running (fix 1 and 4) -------------------------------


class RecordingStore:
    """A DebateStore stand-in that records every write, to prove late writes are dropped."""

    def __init__(self) -> None:
        from types import SimpleNamespace

        self.layout = SimpleNamespace(debate_file=lambda situation, debate_id: f"{situation}/{debate_id}.json")
        self.saves: list[str] = []
        self.events: list[str] = []
        self.llm: list[str] = []

    def save(self, record: Any) -> None:
        self.saves.append(record.status)

    def append_event(self, situation: str, debate_id: str, event: Any) -> None:
        self.events.append(event.type.value)

    def append_llm(self, situation: str, debate_id: str, entry: Any) -> None:
        self.llm.append(entry["kind"])


def build_stored_runner(gate: threading.Event):
    record = make_record(config=CFG)
    runtime = FakeRuntime(ScriptedDebate(), latency=gate)
    store = RecordingStore()
    sink = EventSink(store, record.situation_slug, record.debate_id)  # type: ignore[arg-type]
    engine = DebateEngine(record, runtime, sink, store=store, retry_delay_s=0.0, sleep=lambda _s: None)  # type: ignore[arg-type]
    return EngineRunner(engine, sink), runtime, store


@pytest.mark.parametrize("line", ["close", "q"])
def test_ctrl_c_at_the_close_and_quit_confirms_means_no(blocked, line: str) -> None:
    screen, sent, _, _ = blocked
    screen.ctx.prompter._read = lambda prompt, completions=None: (_ for _ in ()).throw(KeyboardInterrupt)
    assert screen.handle(line) is True
    assert sent == []


def test_ctrl_c_at_the_paused_leave_confirm_means_no(blocked) -> None:
    screen, sent, _, _ = blocked
    screen.view.state = "en pausa"
    screen.ctx.prompter._read = lambda prompt, completions=None: (_ for _ in ()).throw(KeyboardInterrupt)
    screen._on_interrupt()  # must not raise Cancelled
    assert sent == []


def test_ctrl_c_at_a_confirm_keeps_the_screen_alive_and_a_later_quit_still_works() -> None:
    gate = threading.Event()
    runner, _ = build_runner(latency=gate)
    sent = spy_on(runner)
    runner.start()
    ctx, _ = make_ctx([KeyboardInterrupt, "s"])
    with create_pipe_input() as pipe:
        ctx.session_factory = lambda: PromptSession(input=pipe, output=DummyOutput())
        screen = DebateScreen(ctx, runner)
        wait_for_names(screen)

        def release_when_quit() -> None:
            for _ in range(400):
                if commands.Quit() in sent:
                    break
                threading.Event().wait(0.05)
            gate.set()

        threading.Thread(target=release_when_quit, daemon=True).start()
        pipe.send_text("q\rq\r")
        status = run_in_thread(screen)
    assert status == "interrupted" and not runner.alive
    assert sent.count(commands.Quit()) >= 1


def test_an_exception_leaving_the_screen_still_stops_the_engine_and_saves_interrupted() -> None:
    gate = threading.Event()
    runner, _, store = build_stored_runner(gate)
    runner.start()
    ctx, _ = make_ctx()

    class Exploding(PromptSession):
        def prompt(self, *args: Any, **kwargs: Any) -> str:
            raise RuntimeError("boom")

    with create_pipe_input() as pipe:
        ctx.session_factory = lambda: Exploding(input=pipe, output=DummyOutput())
        screen = DebateScreen(ctx, runner)
        wait_for_names(screen)
        threading.Timer(1.5, gate.set).start()  # the in-flight call returns after the exit began
        with pytest.raises(RuntimeError, match="boom"):
            screen.run()
    assert not runner.alive
    assert runner.engine.record.status == "interrupted"
    assert store.saves[-1] == "interrupted"
    assert "Esperando a que termine el turno en curso" in screen_text(ctx)


def test_forced_exit_saves_interrupted_first_and_drops_the_late_writes_of_the_engine() -> None:
    gate = threading.Event()
    runner, _, store = build_stored_runner(gate)
    runner.start()
    ctx, _ = make_ctx()
    screen = DebateScreen(ctx, runner)
    wait_for_names(screen)
    real_join = runner.join
    calls: list[float | None] = []

    def join(timeout: float | None = None) -> bool:
        calls.append(timeout)
        if len(calls) == 2:
            raise KeyboardInterrupt  # the user presses Ctrl+C again while waiting
        return real_join(timeout)

    runner.join = join  # type: ignore[method-assign]
    screen.stop_engine()
    assert runner.alive  # still stuck in the model call
    assert runner.engine.record.status == "interrupted"
    assert "Ctrl+C otra vez para forzar" in screen_text(ctx)
    saved, events, llm = list(store.saves), list(store.events), list(store.llm)
    assert saved[-1] == "interrupted" and events[-1] == "saved"
    gate.set()  # the stuck call returns late
    assert real_join(10)
    assert (store.saves, store.events, store.llm) == (saved, events, llm)
    assert runner.engine.record.status == "interrupted"


def test_the_runtime_is_closed_only_after_the_engine_thread_has_stopped() -> None:
    from src.ui.tui.context import close_when_stopped

    gate = threading.Event()
    runner, runtime, _ = build_stored_runner(gate)
    runner.start()
    screen = DebateScreen(make_ctx()[0], runner)
    wait_for_names(screen)
    closer = close_when_stopped(runtime, runner)
    assert runtime.closed is False and runner.alive
    runner.send(commands.Quit())
    gate.set()
    closer.join(10)
    assert not runner.alive and runtime.closed is True


def test_start_debate_flow_never_closes_the_runtime_under_a_live_engine(monkeypatch) -> None:
    from types import SimpleNamespace

    from src.ui.tui import debate_screen as module

    gate = threading.Event()
    runner, runtime, _ = build_stored_runner(gate)
    ctx, _ = make_ctx()
    ctx.debate_runtime_factory = lambda: runtime
    prepared = SimpleNamespace(unreviewed=[], record=SimpleNamespace(config=SimpleNamespace(max_parallel_pairs=1)))
    monkeypatch.setattr(module, "settings_form", lambda ctx, slug: {})
    monkeypatch.setattr(module.debate_service, "prepare_debate", lambda slug, settings: prepared)

    def start(prepared, rt):
        runner.start()
        return runner

    monkeypatch.setattr(module.debate_service, "start_debate", start)

    def leave_without_stopping(ctx, runner):  # a screen that returns while the worker is stuck
        return 130

    monkeypatch.setattr(module, "run_debate_screen", leave_without_stopping)
    module.start_debate_flow(ctx, "s")
    assert runner.alive and runtime.closed is False
    runner.send(commands.Quit())
    gate.set()
    assert runner.join(10)
    for _ in range(100):
        if runtime.closed:
            break
        threading.Event().wait(0.05)
    assert runtime.closed is True


def test_ctrl_c_while_writing_a_fact_or_question_cancels_without_leaving_the_screen(blocked) -> None:
    screen, sent, _, _ = blocked
    screen.ctx.prompter._read = lambda prompt, completions=None: (_ for _ in ()).throw(KeyboardInterrupt)
    assert screen.handle("fact") is True
    assert screen.handle("ask ana") is True
    assert sent == []
    assert "Cancelado" in screen_text(screen.ctx)
