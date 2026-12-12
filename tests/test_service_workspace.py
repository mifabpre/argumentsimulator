"""workspace_status: table-driven over the lifecycle of a situation."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src.domain.debate import DebateRecord, Outcome
from src.domain.situation import Situation
from src.llm.fake import FakeRuntime
from src.services import briefing as briefing_service
from src.services import situations as situation_service
from src.services.workspace import STEP_LABELS, workspace_status
from src.storage.debates import DebateStore
from src.storage.paths import DataLayout
from src.storage.situations import SituationStore

KEYS = [key for key, _ in STEP_LABELS]
H, P, B = "hecho", "pendiente", "bloqueado"


def reply(i: int = 0) -> str:
    return json.dumps({"opinion": f"Opinión {i}.", "initial_stance": "a favor", "initial_confidence": 60})


def build_all(slug: str = "s") -> None:
    briefing_service.build_briefings(slug, FakeRuntime({"one_shot": [reply(1), reply(2)]}))


def save_debate(data_root: Path, slug: str, status: str, label: str | None) -> None:
    run_id = SituationStore(DataLayout(data_root)).get(slug).current_run_id
    DebateStore(DataLayout(data_root)).save(
        DebateRecord(
            debate_id="20261212T101530123456Z-a3f9", situation_slug=slug, run_id=run_id or "r001",
            status=status, created_at="2026-12-12T10:15:30", outcome=Outcome(label=label) if label else None,  # type: ignore[arg-type]
        )
    )


# Each scenario prepares the data and states the expected step states plus the next action key.
def empty(data_root: Path, make_v2: Callable[..., Any]) -> None:
    SituationStore(DataLayout(data_root)).save(Situation(slug="s", title="s"))


def brief_only(data_root: Path, make_v2: Callable[..., Any]) -> None:
    empty(data_root, make_v2)
    SituationStore(DataLayout(data_root)).write_brief("s", "Brief")


def partial_private(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s", private=False)
    situation_service.set_private("s", "alvaro", "Secreto")


def missing_persona(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    (data_root / "cast" / "pepe.json").unlink()


def cast_ok_no_run(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")


def failed_briefing(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [reply(), "basura"]}))


def unreviewed(data_root: Path, make_v2: Callable[..., Any]) -> None:
    make_v2("s")
    build_all()


def reviewed(data_root: Path, make_v2: Callable[..., Any]) -> None:
    unreviewed(data_root, make_v2)
    for agent in ("alvaro", "pepe"):
        briefing_service.accept("s", agent)


def debate_done(data_root: Path, make_v2: Callable[..., Any]) -> None:
    reviewed(data_root, make_v2)
    save_debate(data_root, "s", "completed", "a favor")


def debate_without_label(data_root: Path, make_v2: Callable[..., Any]) -> None:
    reviewed(data_root, make_v2)
    save_debate(data_root, "s", "closed", None)


def edit_alvaro(data_root: Path) -> None:
    path = data_root / "cast" / "alvaro.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["assertiveness"] = 1
    path.write_text(json.dumps(payload), encoding="utf-8")


def unreviewed_and_stale(data_root: Path, make_v2: Callable[..., Any]) -> None:
    unreviewed(data_root, make_v2)
    edit_alvaro(data_root)


def debate_interrupted(data_root: Path, make_v2: Callable[..., Any]) -> None:
    reviewed(data_root, make_v2)
    save_debate(data_root, "s", "interrupted", None)


def debate_died_while_running(data_root: Path, make_v2: Callable[..., Any]) -> None:
    reviewed(data_root, make_v2)
    save_debate(data_root, "s", "running", None)


SCENARIOS = [
    pytest.param(empty, [P, B, B, B, B], "write_brief", id="empty"),
    pytest.param(brief_only, [P, B, B, B, B], "add_agents", id="brief-only"),
    pytest.param(partial_private, [P, H, P, B, B], "write_private", id="partial-private"),
    pytest.param(missing_persona, [H, P, B, B, B], "create_personas", id="private-ok-persona-missing"),
    pytest.param(cast_ok_no_run, [H, H, P, B, B], "build_briefings", id="cast-ok-no-run"),
    pytest.param(failed_briefing, [H, H, P, B, B], "retry_briefings", id="failed-briefing"),
    pytest.param(unreviewed, [H, H, P, P, B], "review_briefings", id="unreviewed"),
    pytest.param(unreviewed_and_stale, [H, H, P, P, B], "rerun", id="unreviewed-and-stale"),
    pytest.param(reviewed, [H, H, H, P, B], "start_debate", id="reviewed"),
    pytest.param(debate_interrupted, [H, H, H, P, B], "start_debate", id="debate-interrupted"),
    pytest.param(debate_died_while_running, [H, H, H, P, B], "start_debate", id="debate-died-running"),
    pytest.param(debate_without_label, [H, H, H, H, P], "view_result", id="debate-without-outcome"),
    pytest.param(debate_done, [H, H, H, H, H], "view_result", id="debate-completed"),
]


@pytest.mark.parametrize(("prepare", "states", "action_key"), SCENARIOS)
def test_each_stage_has_the_expected_states_and_exactly_one_next_action(
    prepare: Callable[..., None], states: list[str], action_key: str,
    data_root: Path, make_v2: Callable[..., Any],
) -> None:
    prepare(data_root, make_v2)

    status = workspace_status("s")

    assert [step.key for step in status.steps] == KEYS
    assert [step.state for step in status.steps] == states
    assert status.next_action.key == action_key and status.next_action.label_es
    assert status.next_action.command_hint


def test_reasons_name_what_is_missing(data_root: Path, make_v2: Callable[..., Any]) -> None:
    partial_private(data_root, make_v2)
    status = workspace_status("s")
    assert "pepe" in status.step("situacion").reason_es
    assert "pepe" in status.next_action.label_es

    (data_root / "cast" / "pepe.json").unlink()
    assert "pepe" in workspace_status("s").step("cast").reason_es


def test_unreviewed_briefings_report_how_many(data_root: Path, make_v2: Callable[..., Any]) -> None:
    unreviewed(data_root, make_v2)
    status = workspace_status("s")
    assert "2 sin revisar" in status.step("briefing").reason_es
    assert status.next_action.label_es == "Revisar 2 briefings"
    assert any("sin revisar" in d for d in status.step("debate").details)


def test_unreviewed_parameters_are_a_warning_detail_not_a_block(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    make_v2("s")
    path = data_root / "cast" / "pepe.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["params_reviewed"] = False
    path.write_text(json.dumps(payload), encoding="utf-8")
    cast = workspace_status("s").step("cast")
    assert cast.state == H and any("pepe" in d and "sin revisar" in d for d in cast.details)


def test_an_edited_persona_makes_the_snapshot_stale_and_suggests_a_rerun(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    debate_done(data_root, make_v2)
    snapshot = data_root / "situations" / "s" / "runs" / "r001" / "personas" / "alvaro.json"
    before = snapshot.read_bytes()
    path = data_root / "cast" / "alvaro.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["assertiveness"] = 1
    path.write_text(json.dumps(payload), encoding="utf-8")

    status = workspace_status("s")

    assert snapshot.read_bytes() == before
    assert status.stale_agents == ["alvaro"]
    assert any("alvaro" in d and "re-ejecuta" in d for d in status.step("cast").details)
    assert status.next_action.key == "rerun"


def test_a_cast_change_after_a_run_asks_for_a_rerun(data_root: Path, make_v2: Callable[..., Any]) -> None:
    reviewed(data_root, make_v2)
    situation_service.add_agent("s", "marcus-vale")
    status = workspace_status("s")
    assert status.step("briefing").state == P and "re-ejecuta" in status.step("briefing").reason_es
    assert status.step("debate").state == B and status.next_action.key == "write_private"


def test_a_debate_of_an_older_run_does_not_count(data_root: Path, make_v2: Callable[..., Any]) -> None:
    from src.services.debates import prepare_rerun

    debate_done(data_root, make_v2)
    prepare_rerun("s", FakeRuntime({"one_shot": [reply(), reply()]}))
    status = workspace_status("s")
    assert status.step("briefing").state == P and status.step("debate").state == P
    assert status.step("resultado").state == B


def test_the_situation_title_and_unknown_situations(data_root: Path) -> None:
    from src.errors import NotFound

    situation_service.create("Mi Título", ["a", "b"])
    assert workspace_status("mi-titulo").situation.title == "Mi Título"
    with pytest.raises(NotFound):
        workspace_status("nada")


def test_removing_an_agent_after_a_run_marks_briefing_stale_and_keeps_the_override(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    from src.services import overrides as override_service

    make_v2("s", agents=("alvaro", "pepe", "marcus-vale"))
    override_service.set_override("s", "marcus-vale", stance="en contra")
    briefing_service.build_briefings(
        "s", FakeRuntime({"one_shot": [reply(1), reply(2), reply(3)]})
    )
    for agent in ("alvaro", "pepe", "marcus-vale"):
        briefing_service.accept("s", agent)
    assert workspace_status("s").step("briefing").state == H

    situation_service.remove_agent("s", "marcus-vale")

    status = workspace_status("s")
    assert status.step("briefing").state == P and "retirados: marcus-vale" in status.step("briefing").reason_es
    assert status.step("debate").state == B
    assert status.next_action.key == "rerun"
    assert override_service.get_overrides("s").agents["marcus-vale"].stance == "en contra"


def test_unreviewed_and_stale_gives_one_rerun_action_without_contradicting_text(
    data_root: Path, make_v2: Callable[..., Any]
) -> None:
    unreviewed_and_stale(data_root, make_v2)
    status = workspace_status("s")
    briefing = status.step("briefing")
    assert status.next_action.key == "rerun" and "alvaro" in status.next_action.label_es
    assert briefing.action is not None and briefing.action.key == "rerun"
    assert "Revisar" not in briefing.action.label_es
    assert "después de re-ejecutar" in briefing.reason_es  # the review is deferred, not suggested


@pytest.mark.parametrize("prepare", [debate_interrupted, debate_died_while_running])
def test_an_interrupted_debate_is_visible_in_the_debate_and_result_steps(
    prepare: Callable[..., None], data_root: Path, make_v2: Callable[..., Any]
) -> None:
    prepare(data_root, make_v2)
    status = workspace_status("s")
    assert any("Hay un debate interrumpido: ver o re-ejecutar" in d for d in status.step("debate").details)
    assert "Hay un debate interrumpido: ver o re-ejecutar" in status.step("resultado").reason_es


def test_a_demo_debate_is_labelled_in_the_workspace(data_root: Path, make_v2: Callable[..., Any]) -> None:
    debate_done(data_root, make_v2)
    store = DebateStore(DataLayout(data_root))
    record = store.load("s", "20261212T101530123456Z-a3f9")
    record.demo = True
    record.model = "demo"
    store.save(record)
    status = workspace_status("s")
    assert "(DEMO)" in status.step("debate").reason_es and "(DEMO)" in status.step("resultado").reason_es
