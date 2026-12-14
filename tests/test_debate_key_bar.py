"""Phase 15: the live debate key bar, the Spanish command words and the plain words of the panel."""

from __future__ import annotations

import re
import threading
from typing import Any

import pytest
from prompt_toolkit import PromptSession
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from src.engine import commands
from src.ui import texts
from src.ui.plain import COMMAND_ALIASES, PlainRenderer, command_loop, parse_command
from src.ui.render import DebateView
from src.ui.tui.debate_screen import DebateScreen, KeyAction
from tests.engine_helpers import ScriptedDebate, make_engine, make_record
from tests.test_tui_debate_screen import CFG, build_runner, spy_on, wait_for_names
from tests.tui_helpers import make_ctx, screen_text


@pytest.fixture
def blocked():
    gate = threading.Event()
    runner, _ = build_runner(latency=gate)
    sent = spy_on(runner)
    runner.start()
    ctx, reader = make_ctx([])
    screen = DebateScreen(ctx, runner)
    wait_for_names(screen)
    yield screen, sent, reader
    gate.set()
    runner.send(commands.Quit())
    runner.join(10)


def answer(screen: DebateScreen, reader: Any, *answers: str) -> None:
    reader.answers[:] = list(answers)


def folded_view(ticks: int | None = None) -> DebateView:
    """A view that has seen a whole one-round debate (two pairs, four characters)."""
    record = make_record(config=CFG)
    engine, _, sink = make_engine(ScriptedDebate(), record)
    count = 0
    while engine.tick():
        count += 1
        if ticks is not None and count >= ticks:
            break
    view = DebateView()
    for event in sink.history:
        view.apply(event)
    return view


# --- keys (what each bar letter sends) ---------------------------------------------------------------


def test_p_pauses_a_running_debate_and_resumes_a_paused_one(blocked) -> None:
    screen, sent, _ = blocked
    screen.on_key("p")
    assert sent == [commands.Pause()]
    screen.view.state = "en pausa"
    screen.on_key("p")
    assert sent == [commands.Pause(), commands.Resume()]


def test_d_sends_a_fact_and_an_empty_text_sends_nothing(blocked) -> None:
    screen, sent, reader = blocked
    answer(screen, reader, "El agua es gris", ".fin")
    screen.on_key("d")
    assert sent == [commands.Fact("El agua es gris")]
    assert texts.DEBATE_ASK_FACT in reader.prompts[0] or texts.DEBATE_ASK_FACT in screen_text(screen.ctx)
    answer(screen, reader, ".fin")
    screen.on_key("d")
    assert sent == [commands.Fact("El agua es gris")]
    assert texts.DEBATE_EMPTY_TEXT in screen_text(screen.ctx)


def test_g_lists_names_and_asks_the_second_character(blocked) -> None:
    screen, sent, reader = blocked
    answer(screen, reader, "2", "¿Qué opinas?", ".fin")
    screen.on_key("g")
    assert sent == [commands.Ask("beto", "¿Qué opinas?")]
    text = screen_text(screen.ctx)
    assert texts.DEBATE_ASK_WHO in text and "2) Beto" in text
    assert re.search(r"\b(ana|beto|carla|dani)\b", text) is None  # a slug never shows


def test_v_votes_and_resumes_only_when_confirmed(blocked) -> None:
    screen, sent, reader = blocked
    answer(screen, reader, "n")
    screen.on_key("v")
    assert sent == []
    answer(screen, reader, "s")
    screen.on_key("v")
    assert sent == [commands.Vote(), commands.Resume()]


@pytest.mark.parametrize(
    ("choice", "expected"),
    [("1", [commands.Quit()]), ("2", [commands.Close(), commands.Resume()]), ("3", [])],
)
def test_s_offers_leave_close_or_go_back(blocked, choice: str, expected: list[Any]) -> None:
    screen, sent, reader = blocked
    answer(screen, reader, choice)
    screen.on_key("s")
    assert sent == expected
    text = screen_text(screen.ctx)
    assert "1) Salir (el debate se guarda como interrumpido)" in text
    assert "2) Cerrar el debate sin votar" in text and "3) Volver al debate" in text


def test_a_cancelled_question_sends_nothing(blocked) -> None:
    screen, sent, reader = blocked
    reader.answers[:] = [KeyboardInterrupt]
    screen.on_key("v")
    reader.answers[:] = [KeyboardInterrupt]
    screen.on_key("g")
    assert sent == []


def test_question_mark_shows_the_help_with_the_keys(blocked) -> None:
    screen, sent, _ = blocked
    screen.on_key("?")
    text = " ".join(screen_text(screen.ctx).split())
    assert "Teclas" in text and "pausar (también: pause)" in text and sent == []


def test_ctrl_c_while_running_pauses_and_says_which_keys_to_press(blocked) -> None:
    screen, sent, _ = blocked
    screen._on_interrupt()
    assert sent == [commands.Pause()]
    assert texts.DEBATE_PAUSED_BY_CTRL_C in screen_text(screen.ctx)
    assert "Pulsa P para seguir o S para salir." in texts.DEBATE_PAUSED_BY_CTRL_C


# --- the typed words ---------------------------------------------------------------------------------


def test_each_spanish_word_gives_the_same_command_as_the_english_one() -> None:
    samples = {"more": " 1 3", "fact": " hola", "ask": " ana hola"}
    for english, spanish in COMMAND_ALIASES.items():
        for word in spanish:
            suffix = samples.get(english, "")
            assert parse_command(word + suffix) == parse_command(english + suffix), word
            assert parse_command("/" + word + suffix) == parse_command(english + suffix)
    assert parse_command("pausar") == commands.Pause()
    assert parse_command("más 2") == commands.More("2", 2)
    assert parse_command("salir") == commands.Quit()
    assert parse_command("preguntar") == "ask" and parse_command("mas") == "more"


def test_typed_spanish_words_reach_the_engine_and_the_english_ones_still_work(blocked) -> None:
    screen, sent, _ = blocked
    for line in ("pausar", "/votar", "pause", "seguir", "dato El agua", "preguntar Ana hola"):
        assert screen.handle(line) is True
    assert sent == [
        commands.Pause(),
        commands.Vote(),
        commands.Resume(),
        commands.Pause(),
        commands.Resume(),
        commands.Fact("El agua"),
        commands.Ask("ana", "hola"),  # a name works as well as the slug
    ]


def test_preguntar_without_a_name_asks_by_number(blocked) -> None:
    screen, sent, reader = blocked
    answer(screen, reader, "3", "¿Y tú?", ".fin")
    screen.handle("preguntar")
    assert sent == [commands.Ask("carla", "¿Y tú?")]


def test_mas_without_arguments_asks_which_conversation_and_how_many_turns(blocked) -> None:
    screen, sent, reader = blocked
    screen.view = folded_view()
    answer(screen, reader, "2", "")
    screen.handle("mas")
    assert sent == [commands.More("2", 2)]
    text = screen_text(screen.ctx)
    assert texts.DEBATE_ASK_PAIR in text and "1) Ana y Beto" in text and "[2]" in " ".join(reader.prompts)
    answer(screen, reader, "1", "4")
    screen.handle("more")
    assert sent[-1] == commands.More("1", 4)


def test_estado_prints_the_detail_tables_in_spanish(blocked) -> None:
    screen, _, _ = blocked
    screen.handle("estado")
    text = screen_text(screen.ctx)
    assert "en marcha" in text and "Postura actual" in text and "running" not in text
    screen.view = folded_view()
    screen.show_status()
    text = screen_text(screen.ctx)
    for header in (*texts.STATUS_PAIR_COLUMNS, *texts.STATUS_STANCE_COLUMNS):
        assert header in text


def test_the_completer_offers_the_spanish_words_first() -> None:
    from src.ui.tui.debate_screen import COMMAND_NAMES, DebateCompleter

    assert COMMAND_NAMES.index("pausar") < COMMAND_NAMES.index("pause")
    assert COMMAND_NAMES.index("preguntar") < COMMAND_NAMES.index("ask")
    words = DebateCompleter(DebateView()).words_for("")
    assert words[0] == "pausar"
    assert DebateCompleter(DebateView()).words_for("preguntar ") == []


# --- the toolbar and the panel -----------------------------------------------------------------------


def test_the_last_line_of_the_toolbar_is_the_exact_key_bar(blocked) -> None:
    screen, _, _ = blocked
    assert texts.KEY_BAR == "P Pausar · D Agregar un dato · G Preguntar a un personaje · V Votar ya · S Salir"
    assert screen.toolbar_text(100).splitlines()[-1] == texts.KEY_BAR
    screen.view.state = "en pausa"
    assert screen.toolbar_text(100).splitlines()[-1].startswith("P Seguir · D Agregar un dato")


def test_the_default_panel_has_no_engine_words_ids_or_slugs(blocked) -> None:
    screen, _, _ = blocked
    screen.view = folded_view(ticks=9)
    text = re.sub(r"\x1b\[[0-9;]*m", "", screen.toolbar_text(100))
    assert "running" not in text and "R1-P1" not in text
    assert re.search(r"\b(ana|beto|carla|dani)\b", text.split("Registro")[0]) is None  # the log has scripted text
    assert "Vuelta 1 de 1" in text and "han hablado" in text


# --- the real prompt on a pipe -----------------------------------------------------------------------


class ScriptedSession(PromptSession):
    """Types one scripted chunk each time the screen asks for a prompt, so a key never meets a half-built line."""

    def __init__(self, pipe: Any, chunks: list[str]):
        super().__init__(input=pipe, output=DummyOutput())
        self._pipe = pipe
        self.chunks = chunks
        self.messages: list[str] = []
        self.kwargs: list[dict[str, Any]] = []

    def prompt(self, message: Any = None, **kwargs: Any) -> Any:
        self.messages.append(message() if callable(message) else message)
        self.kwargs.append(kwargs)
        if self.chunks:
            self._pipe.send_text(self.chunks.pop(0))
        return super().prompt(message, **kwargs)


def test_keys_act_on_one_press_only_with_an_empty_line_and_enter_opens_typing_mode() -> None:
    gate = threading.Event()
    runner, _ = build_runner(latency=gate)
    sent = spy_on(runner)
    runner.start()
    ctx, _ = make_ctx(["s"])  # the confirm of the typed `q`
    with create_pipe_input() as pipe:
        session = ScriptedSession(
            pipe,
            [
                "p",  # key: Pause, no Enter
                "P",  # upper case: the same key
                "\r",  # Enter on an empty line: typing mode
                "pausar\r",  # a typed word whose first letter is a bar letter
                "\r",
                "/votar\r",  # a leading slash is dropped
                "estado\r",  # key mode: the s, t, a, d, o inside the word do not act
                "q\r",
            ],
        )
        ctx.session_factory = lambda: session
        screen = DebateScreen(ctx, runner)
        wait_for_names(screen)

        def release_when_quit() -> None:
            for _ in range(400):
                if commands.Quit() in sent:
                    break
                threading.Event().wait(0.05)
            gate.set()

        threading.Thread(target=release_when_quit, daemon=True).start()
        done: list[str] = []
        worker = threading.Thread(target=lambda: done.append(screen.run()), daemon=True)
        worker.start()
        worker.join(30)
        assert not worker.is_alive()

    assert sent == [
        commands.Pause(),
        commands.Pause(),
        commands.Pause(),
        commands.Vote(),
        commands.Resume(),
        commands.Quit(),
    ]
    assert done == ["interrupted"]
    assert texts.DEBATE_TYPING_PROMPT in session.messages
    assert session.messages[0].startswith("Vuelta ") and "pulsa una letra de la barra" in session.messages[0]
    assert all("key_bindings" in kwargs for kwargs in session.kwargs)
    assert "de 1 · " in screen_text(ctx) and texts.DEBATE_STARTED in screen_text(ctx)
    assert isinstance(KeyAction("p"), KeyAction)


# --- plain mode: the aliases work and there is no bar ------------------------------------------------


def test_plain_command_loop_takes_the_spanish_words_and_asks_by_number() -> None:
    runner, _ = build_runner()
    sent = spy_on(runner)
    runner.start()
    assert runner.join(10)
    out: list[str] = []
    renderer = PlainRenderer(out.append)
    while not runner.events.empty():
        renderer.show(runner.events.get_nowait())
    answers = iter(["ayuda", "estado", "registro", "preguntar", "2", "hola", "mas", "1", "3", "seguir"])
    action = command_loop(runner, renderer, lambda prompt: next(answers), out.append)
    assert action == "resume"
    assert sent[-3:] == [commands.Ask("beto", "hola"), commands.More("1", 3), commands.Resume()]
    text = "\n".join(out)
    assert "(también: pause)" in text and "¿A quién le preguntas?" in text and "2) Beto" in text
    assert "Vuelta 1 de 1 · terminado" in text and "running" not in text
    assert texts.KEY_BAR not in text and "Teclas" not in text
    assert texts.DEBATE_ASK_PAIR in text and "1) Ana y Beto" in text


# --- review fixes -------------------------------------------------------------------------------------


def test_changed_mind_phrase_keeps_the_accent_and_survives_a_missing_confidence() -> None:
    assert "abstención" in texts.changed_mind_phrase("Ana", ("a favor", 70), ("abstencion", 50))
    assert "abstencion" not in texts.changed_mind_phrase("Ana", ("a favor", 70), ("abstencion", 50))
    assert "Ana" in texts.changed_mind_phrase("Ana", ("a favor", None), ("a favor", 60))  # type: ignore[arg-type]
    assert "Ana" in texts.changed_mind_phrase("Ana", ("a favor", 60), ("a favor", None))  # type: ignore[arg-type]


def test_the_saved_path_stays_out_of_the_panel_but_shows_in_the_log_and_the_summary(blocked) -> None:
    from src.domain.events import Event

    screen, _, _ = blocked
    screen.view.apply(Event(seq=999, ts="t", type="saved", data={"path": "debates/x.json", "status": "completed"}))
    assert "debates/x.json" not in screen.toolbar_text(100) and "completed" not in screen.toolbar_text(100)
    screen.show_log()
    assert "Debate guardado en: debates/x.json" in screen_text(screen.ctx)


def test_ask_inline_with_a_multi_word_name_takes_the_rest_as_the_question(blocked) -> None:
    screen, sent, _ = blocked
    screen.view.names["ana-maria"] = "Ana María"
    screen.handle("preguntar Ana María hola qué tal")
    screen.handle("ask ana-maria otra")
    assert sent == [commands.Ask("ana-maria", "hola qué tal"), commands.Ask("ana-maria", "otra")]


def test_the_styled_key_bar_has_key_letters_and_a_highlighted_seguir(blocked) -> None:
    from tests.tui_helpers import RESET, style_code

    screen, _, _ = blocked
    last = screen.toolbar_text(100, styled=True).splitlines()[-1]
    key = style_code("key")
    assert re.sub(r"\x1b\[[0-9;]*m", "", last) == texts.KEY_BAR
    for letter in "PDGVS":
        assert f"{key}{letter}{RESET}" in last
    assert f"{key}P{RESET} Pausar" in last
    screen.view.state = "en pausa"
    paused = screen.toolbar_text(100, styled=True).splitlines()[-1]
    assert f"{style_code('next')}P Seguir{RESET}" in paused
    assert re.sub(r"\x1b\[[0-9;]*m", "", paused) == texts.KEY_BAR_PAUSED
