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
    pairs = {row for row in rows if " y " in row}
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
    assert "Ana" in text and "a favor" in text and "sin respuesta" in text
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
