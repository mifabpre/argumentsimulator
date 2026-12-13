"""Rich renderables: aligned accents, the live debate view folded from events, outcome tables."""

from __future__ import annotations

import io

from rich.cells import cell_len
from rich.console import Console

from src.domain.debate import DebateConfig, Outcome, Vote
from src.ui.render import DebateView, debate_panel, outcome_lines, persona_table, vote_table
from tests.engine_helpers import ScriptedDebate, make_engine, make_record


def render(renderable, width: int = 140) -> str:
    console = Console(file=io.StringIO(), record=True, width=width, no_color=True, force_terminal=False)
    console.print(renderable)
    return console.export_text()


def test_accented_names_keep_columns_aligned() -> None:
    rows = [("alvaro", "Álvaro", "arquitecto", "ok"), ("pepe", "Pepe", "ingeniero", "ok"), ("zoe", "Zoë Ñandú", "poeta", "ok")]
    lines = render(persona_table(rows)).splitlines()
    archetypes = [line for line in lines if any(a in line for a in ("arquitecto", "ingeniero", "poeta"))]
    assert len(archetypes) == 3
    offsets = {cell_len(line[: min(line.index(a) for a in ("arquitecto", "ingeniero", "poeta") if a in line)]) for line in archetypes}
    assert len(offsets) == 1  # every archetype starts at the same terminal column


def fold(ticks: int | None = None, config: DebateConfig | None = None) -> DebateView:
    record = make_record(config=config or DebateConfig(min_turns_per_agent=3, max_rounds=1))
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


def test_the_panel_has_one_row_per_pair_with_turns_state_and_last_move() -> None:
    view = fold(ticks=9)  # priming + a few turns: the first pair is running
    text = render(debate_panel(view))
    assert "Ronda 1/1 · estado: en marcha" in text
    rows = [line for line in text.splitlines() if "│" in line and ("Ana" in line or "Carla" in line)]
    pairs = {row for row in rows if " y " in row and " de 3" in row}  # the table rows, not the log lines
    assert len(pairs) == 2  # 4 agents -> 2 pairs in the round
    assert "Último movimiento" in text and "Turnos" in text and "Estado" in text
    assert "(sin cambio)" in text


def test_finished_discussions_show_why_they_ended_and_the_outcome_state() -> None:
    view = fold()
    text = render(debate_panel(view, log_lines=4))
    assert view.state == "terminado" and view.finished
    assert text.count("terminada: turnos mínimos cumplidos") == 2
    assert "3/3 de 3" in text
    assert "Registro" in text


def test_pause_states_and_prompt_text_follow_the_events() -> None:
    view = DebateView(max_rounds=3)
    from src.domain.events import Event

    def event(seq: int, kind: str, **data) -> Event:
        return Event(seq=seq, ts="t", type=kind, data=data)

    view.apply(event(1, "round_started", round=2, pairs=[["a", "b"]], waiting=None))
    assert view.prompt_text() == "ronda 2 · en marcha> "
    view.apply(event(2, "pause_requested"))
    assert view.prompt_text() == "ronda 2 · pausa solicitada> "
    assert "esperando a que terminen los turnos en curso" in view.header_text()
    view.apply(event(3, "paused", round=2))
    assert view.prompt_text() == "ronda 2 · en pausa> "
    view.apply(event(4, "resumed"))
    view.apply(event(5, "vote_started"))
    assert view.prompt_text() == "ronda 2 · votando> "


def test_stance_movement_and_cap_are_shown() -> None:
    record = make_record(
        agents={"ana": ("a favor", 80, 0, 5, 10), "beto": ("en contra", 70, 5, 5, 10)},
        config=DebateConfig(min_turns_per_agent=2, max_rounds=1),
    )
    script = ScriptedDebate(
        agents={"ana": ("a favor", 80, 0, 5, 10), "beto": ("en contra", 70, 5, 5, 10)},
        turn=lambda agent, n, prompt: {"stance": "en contra", "confidence": 95} if agent == "ana" else {},
    )
    engine, _, sink = make_engine(script, record)
    while engine.tick():
        pass
    view = DebateView()
    moves: list[str] = []
    for event in sink.history:
        view.apply(event)
        if event.type.value == "turn_finished":
            moves.append(next(iter(view.rows.values())).last_move)
    assert moves[0] == "Ana: a favor 80→a favor 76 (limitado)"
    assert moves[1] == "Beto: en contra 70 (sin cambio)"


def test_vote_table_and_outcome_lines() -> None:
    votes = [
        Vote(agent="ana", status="ok", choice="a favor", confidence=80, note="a | b"),
        Vote(agent="beto", status="failed"),
    ]
    text = render(vote_table(votes, {"ana": "Ana", "beto": "Beto"}))
    assert "Ana" in text and "a favor" in text and "No respondió" in text and "sin respuesta" not in text
    assert "(80)" in text
    outcome = Outcome(label="empate", counts={"a favor": 1, "en contra": 1}, weighted={"a favor": 80, "en contra": 70})
    lines = outcome_lines(outcome)
    assert lines[0].startswith("Resultado oficial: empate")
    assert "ponderado por confianza (solo informativo)" in lines[1]
    assert "sin resultado" in outcome_lines(None)[0]


def test_wrapped_step_details_keep_their_indent_in_a_narrow_console() -> None:
    import io

    from rich.console import Console

    from src.services.workspace import StepStatus
    from src.ui.render import step_lines

    step = StepStatus(
        "briefing", "Briefing", "pendiente",
        "Una razón bastante larga que tiene que partirse en varias líneas de la consola",
        details=["Un detalle igual de largo que también debe partirse en varias líneas estrechas"],
    )
    console = Console(file=io.StringIO(), width=30, force_terminal=False)
    for line in step_lines(step, 3):
        console.print(line)
    rows = console.file.getvalue().splitlines()  # type: ignore[attr-defined]
    assert rows[0].startswith("3. ")
    body = rows[1:]
    assert len(body) >= 6 and all(row.startswith("     ") for row in body)  # every wrapped line indented
    assert sum(1 for row in body if row.startswith("     !")) == 1  # one bullet, continuations aligned


# ------------------------------------------------------------------ colors, menu keys, breadcrumb


def color_render(renderable, plain: bool = False) -> str:
    from src.ui.console import THEME, make_console

    buffer = io.StringIO()
    if plain:
        console = make_console(file=buffer, plain=True, width=140)
    else:  # the buffer is not a TTY: ask for ANSI colors explicitly
        console = Console(file=buffer, theme=THEME, force_terminal=True, color_system="standard", width=140)
    console.print(renderable)
    return buffer.getvalue()


def test_agent_style_is_deterministic_and_the_moderator_is_distinct() -> None:
    from rich.theme import Theme  # noqa: F401  (the theme keys are what the styles resolve through)

    from src.ui.console import MODERATOR_STYLE, THEME, agent_style, agent_styles

    assert agent_style(0) == "agent.0" and agent_style(6) == "agent.0"
    assert agent_style("Ana") == agent_style("Ana")
    assert agent_styles(["ana", "beto", "carla"]) == {"ana": "agent.0", "beto": "agent.1", "carla": "agent.2"}
    palette = {str(THEME.styles[f"agent.{i}"]) for i in range(6)}
    assert len(palette) == 6
    assert MODERATOR_STYLE not in {agent_style(i) for i in range(12)}
    assert str(THEME.styles[MODERATOR_STYLE]) not in palette
    assert not any("red" in style for style in palette)


def test_log_lines_color_agent_names_but_not_the_message_body() -> None:
    from src.ui.render import name_styles_for, styled_log_line

    styles = name_styles_for({"ana": "Ana", "beto": "Beto"})
    line = "[D1-P1] Ana: a favor 80\n    Beto tiene razón, dice el moderador"
    text = styled_log_line(line, styles)
    spans = [(line[s.start : s.end], s.style) for s in text.spans]
    assert ("Ana", "agent.0") in spans
    assert not any(name == "Beto" for name, _ in spans)  # the indented body stays uncolored
    moderator = styled_log_line("HECHO del moderador (público): x", styles)
    assert [s.style for s in moderator.spans] == ["moderator"]
    assert color_render(text).count("\x1b[") > 0


def test_markup_in_agent_names_and_messages_is_not_interpreted() -> None:
    from src.ui.render import styled_log_line

    out = color_render(styled_log_line("[bold]x[/bold] Ana: [red]hola[/red]", {"Ana": "agent.0"}))
    assert "[bold]x[/bold]" in out and "[red]hola[/red]" in out


def test_menu_text_highlights_the_keys_only() -> None:
    from src.ui.console import menu_text

    text = menu_text("Enter) siguiente · 1-5) abrir un paso · b) volver")
    keys = [text.plain[s.start : s.end] for s in text.spans if s.style == "key"]
    assert keys == ["Enter)", "1-5)", "b)"]
    assert text.plain == "Enter) siguiente · 1-5) abrir un paso · b) volver"


def test_breadcrumb_text_names_the_step_and_marks_the_current_one() -> None:
    from src.ui.render import breadcrumb_text

    text = breadcrumb_text("briefing", "Mi tema")
    assert text.plain.startswith("Mi tema · Paso 3/5 · Preparación")
    assert "Tema > Personajes > Preparación > Debate > Resultado" in text.plain
    current = [text.plain[s.start : s.end] for s in text.spans if s.style == "crumb.current"]
    assert current == ["Paso 3/5 · Preparación", "Preparación"]
    assert "Paso 1/5 · Tema" in breadcrumb_text("situacion").plain


def test_plain_console_has_no_ansi_escapes_for_the_new_styles() -> None:
    from src.ui.console import menu_text
    from src.ui.render import breadcrumb_text, styled_log_line

    for renderable in (
        breadcrumb_text("cast", "S"),
        menu_text("n) nueva · q) salir"),
        styled_log_line("Ana: hola moderador", {"Ana": "agent.0"}),
        debate_panel(fold(ticks=9)),
    ):
        out = color_render(renderable, plain=True)
        assert "\x1b" not in out and out.strip()
    assert "\x1b[" in color_render(breadcrumb_text("cast"))


def test_the_live_panel_colors_agent_names_in_the_toolbar_render() -> None:
    from src.ui.render import render_to_ansi

    out = render_to_ansi(debate_panel(fold(ticks=9)), 140)
    assert "\x1b[" in out and "Ana" in out
