"""Exact replay: events and record agree, no LLM, no cast needed."""

from __future__ import annotations

import shutil
from pathlib import Path

from src.domain.debate import DebateConfig
from src.engine.replay import (
    describe_event,
    event_names,
    render_view,
    view_from_events,
    view_from_record,
)
from src.storage.debates import DebateStore
from src.storage.paths import DataLayout
from tests.engine_helpers import ScriptedDebate, make_engine, make_record, run_to_end


def finished_debate(store: DebateStore) -> tuple[str, str]:
    record = make_record(config=DebateConfig(max_rounds=2, min_turns_per_agent=2, plenary=True))
    script = ScriptedDebate(
        turn=lambda a, n, p: {"red_line": {"index": 1, "explanation": "x | y"}} if a == "ana" and n == 2 else {}
    )
    engine, _, _ = make_engine(script, record, store=store)
    for _ in range(3):
        engine.tick()
    engine.inject_fact("Un hecho | con barra")
    engine.ask("beto", "¿Y tú qué?")
    run_to_end(engine)
    return record.situation_slug, record.debate_id


def test_events_and_record_render_identically_and_deterministically(data_root: Path) -> None:
    store = DebateStore(DataLayout(data_root))
    situation, debate_id = finished_debate(store)

    events = store.load_events(situation, debate_id)
    from_events = render_view(view_from_events(events))
    assert render_view(view_from_events(events)) == from_events  # twice, same text
    assert from_events == render_view(view_from_record(store.load(situation, debate_id)))
    for needle in ("Ronda 1", "Ronda 2", "## Pleno", "Un hecho | con barra", "⚑ línea roja 1", "¿Y tú qué?", "## Votos"):
        assert needle in from_events


def test_replay_needs_no_runtime_cast_or_private_files(data_root: Path, monkeypatch) -> None:
    store = DebateStore(DataLayout(data_root))
    situation, debate_id = finished_debate(store)
    shutil.rmtree(data_root / "cast", ignore_errors=True)
    shutil.rmtree(data_root / "situations" / situation / "private", ignore_errors=True)
    monkeypatch.setattr("src.llm.fake.FakeRuntime.__init__", lambda *a, **k: (_ for _ in ()).throw(AssertionError("runtime")))
    text = render_view(view_from_events(store.load_events(situation, debate_id)))
    assert "Debate:" in text


def test_describe_event_covers_every_event_the_engine_emits(data_root: Path) -> None:
    store = DebateStore(DataLayout(data_root))
    situation, debate_id = finished_debate(store)
    events = store.load_events(situation, debate_id)
    names = event_names(events)
    assert names["ana"] == "Ana"
    silent = {e.type.value for e in events if describe_event(e, names) is None}
    assert silent == {"turn_started"}  # nothing to show until the turn finishes
    lines = [describe_event(e, names) for e in events]
    assert any("HECHO del moderador" in (line or "") for line in lines)


def test_a_debate_cut_short_renders_as_interrumpido(data_root: Path) -> None:
    store = DebateStore(DataLayout(data_root))
    record = make_record(config=DebateConfig(max_rounds=1, min_turns_per_agent=2))
    engine, _, _ = make_engine(record=record, store=store)
    for _ in range(5):
        engine.tick()
    engine.interrupt()
    text = render_view(view_from_events(store.load_events("s", record.debate_id)))
    assert "Estado: interrumpido" in text and "sin resultado" in text
    assert text == render_view(view_from_record(store.load("s", record.debate_id)))


def _lines(store: DebateStore, situation: str, debate_id: str) -> list[str]:
    events = store.load_events(situation, debate_id)
    names = event_names(events)
    pairs: dict[str, tuple[str, str]] = {}
    return [line for line in (describe_event(e, names, pairs) for e in events) if line is not None]


def test_the_event_text_names_the_conversation_and_never_shows_its_id(data_root: Path) -> None:
    store = DebateStore(DataLayout(data_root))
    situation, debate_id = finished_debate(store)
    lines = _lines(store, situation, debate_id)
    text = "\n".join(lines)
    assert any(line.startswith("Conversación 1 (Ana y ") and "empieza en privado (abre " in line for line in lines)
    assert any(line.startswith("Conversación 1 (Ana y ") and " · Ana: " in line for line in lines)
    assert any(line.startswith("Ana se prepara...") for line in lines)
    for old in ("[R1-P1]", "[R1-P2]", "Preparando a", "R1-P1", "R2-P1"):
        assert old not in text
    # Without the pairs the line still names the conversation, only without the names.
    events = store.load_events(situation, debate_id)
    started = next(e for e in events if e.type.value == "discussion_started")
    assert describe_event(started, event_names(events)).startswith("Conversación 1 empieza en privado")


def test_the_new_text_of_the_warnings() -> None:
    from src.domain.events import Event, EventType

    names = {"elena": "Elena", "marcus": "Marcus"}

    def line(kind: EventType, **data: object) -> str | None:
        return describe_event(Event(seq=1, ts="2026-12-13T10:00:00+00:00", type=kind, data=data), names)

    assert line(EventType.PROTOCOL_WARNING, agent="elena", message="x") == (
        "Elena respondió en un formato que el programa no entendió. El programa mantuvo su postura anterior."
    )
    assert line(EventType.SESSION_FAILED, agent="marcus", reason="x") == (
        "Marcus no pudo prepararse. Esto casi siempre es un problema de conexión con la IA."
    )
    assert line(EventType.STALEMATE_DETECTED, round=2) == "En la vuelta 2 nadie cambió de idea."
    assert line(EventType.SESSION_PRIMING_STARTED, agent="elena") == "Elena se prepara..."
