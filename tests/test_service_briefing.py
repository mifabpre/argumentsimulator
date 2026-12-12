"""services.briefing: build per run, save as you go, review, regenerate, readiness."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from src.errors import InvalidInput, LLMError, NotFound
from src.llm.fake import FakeRuntime
from src.services import briefing as svc
from src.services.workspace import workspace_status


def reply(stance: str = "a favor", confidence: int = 80, opinion: str = "Mi opinión.") -> str:
    return json.dumps({"opinion": opinion, "initial_stance": stance, "initial_confidence": confidence})


def test_the_first_build_creates_a_run_with_a_persona_snapshot(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    report = svc.build_briefings("s", FakeRuntime({"one_shot": [reply(), reply("en contra", 60)]}))

    folder = data_root / "situations" / "s"
    assert report.run_id == "r001" and report.failed == {}
    assert json.loads((folder / "situation.json").read_text(encoding="utf-8"))["current_run_id"] == "r001"
    assert sorted(p.name for p in (folder / "runs" / "r001" / "personas").iterdir()) == ["alvaro.json", "pepe.json"]
    briefing = svc.review_get("s", "alvaro")
    assert briefing.ok and not briefing.reviewed and briefing.initial_confidence == 80
    assert {v.value for v in briefing.sources.values()} == {"llm"}


def test_a_second_build_reuses_the_run_snapshot(make_v2: Any, real_cast: Path, data_root: Path) -> None:
    make_v2("s")
    svc.build_briefings("s", FakeRuntime({"one_shot": [reply(), reply()]}))
    snapshot = data_root / "situations" / "s" / "runs" / "r001" / "personas" / "alvaro.json"
    original = snapshot.read_bytes()
    persona = json.loads((real_cast / "alvaro.json").read_text(encoding="utf-8"))
    persona["assertiveness"] = 1
    (real_cast / "alvaro.json").write_text(json.dumps(persona), encoding="utf-8")

    runtime = FakeRuntime({"one_shot": [reply()]})
    report = svc.regenerate_agent("s", "alvaro", runtime)

    assert report.run_id == "r001" and snapshot.read_bytes() == original
    assert "Asertividad: 7/10" in runtime.calls[0][1]  # the snapshot, not the edited file


def test_briefings_json_exists_after_the_first_agent_even_if_the_second_is_interrupted(
    make_v2: Any, data_root: Path
) -> None:
    make_v2("s", agents=("alvaro", "pepe", "marcus-vale"))
    runtime = FakeRuntime({"one_shot": [reply(), KeyboardInterrupt()]})
    with pytest.raises(KeyboardInterrupt):
        svc.build_briefings("s", runtime)
    saved = json.loads(
        (data_root / "situations" / "s" / "runs" / "r001" / "briefings.json").read_text(encoding="utf-8")
    )
    assert list(saved["briefings"]) == ["alvaro"]


def test_progress_reports_index_total_agent_and_phase(make_v2: Any) -> None:
    make_v2("s")
    events: list[tuple[int, int, str, str]] = []
    svc.build_briefings("s", FakeRuntime({"one_shot": [reply(), LLMError("x")]}),
                        progress=lambda *a: events.append(a))
    assert events == [(1, 2, "alvaro", "start"), (1, 2, "alvaro", "ok"),
                      (2, 2, "pepe", "start"), (2, 2, "pepe", "failed")]


def test_a_failed_briefing_shows_in_the_workspace_and_blocks_the_debate(make_v2: Any) -> None:
    make_v2("s")
    svc.build_briefings("s", FakeRuntime({"one_shot": [reply(), "basura"]}))
    status = workspace_status("s")
    assert status.step("briefing").state == "pendiente" and "1 fallido" in status.step("briefing").reason_es
    assert status.step("debate").state == "bloqueado"


def test_build_requires_brief_agents_and_known_personas(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    (data_root / "cast" / "pepe.json").unlink()
    with pytest.raises(NotFound, match="pepe"):
        svc.build_briefings("s", FakeRuntime())
    assert not (data_root / "situations" / "s" / "runs").exists()  # nothing half-created
    make_v2("sin-brief", brief="  ")
    with pytest.raises(InvalidInput, match="brief"):
        svc.build_briefings("sin-brief", FakeRuntime())


def test_review_update_marks_fields_as_edited_and_the_briefing_as_reviewed(make_v2: Any) -> None:
    make_v2("s")
    svc.build_briefings("s", FakeRuntime({"one_shot": [reply(), reply()]}))
    updated = svc.review_update("s", "alvaro", opinion="Nueva.", stance="En contra", confidence=12)
    assert (updated.opinion, updated.initial_stance, updated.initial_confidence) == ("Nueva.", "en contra", 12)
    assert updated.reviewed and updated.edited_at
    assert {v.value for v in updated.sources.values()} == {"edited"}
    assert svc.review_get("s", "alvaro").reviewed


@pytest.mark.parametrize(
    "kwargs", [{"stance": "quizás"}, {"confidence": 150}, {"confidence": "x"}, {"opinion": ""}, {}]
)
def test_review_update_rejects_bad_values(make_v2: Any, kwargs: dict[str, Any]) -> None:
    make_v2("s")
    svc.build_briefings("s", FakeRuntime({"one_shot": [reply(), reply()]}))
    with pytest.raises(InvalidInput):
        svc.review_update("s", "alvaro", **kwargs)
    assert not svc.review_get("s", "alvaro").reviewed


def test_a_failed_briefing_can_be_repaired_by_hand_but_not_accepted(make_v2: Any) -> None:
    make_v2("s")
    svc.build_briefings("s", FakeRuntime({"one_shot": [reply(), "basura"]}))
    with pytest.raises(InvalidInput):
        svc.accept("s", "pepe")
    with pytest.raises(InvalidInput, match="incompleto"):
        svc.review_update("s", "pepe", opinion="Solo opinión")
    fixed = svc.review_update("s", "pepe", opinion="Mía", stance="a favor", confidence=50)
    assert fixed.ok and fixed.error == "" and fixed.reviewed


def test_accept_keeps_the_values(make_v2: Any) -> None:
    make_v2("s")
    svc.build_briefings("s", FakeRuntime({"one_shot": [reply(), reply()]}))
    before = svc.review_get("s", "alvaro")
    accepted = svc.accept("s", "alvaro")
    assert accepted.reviewed and accepted.opinion == before.opinion


def test_readiness_names_the_agents_that_block_the_debate(make_v2: Any) -> None:
    make_v2("s", agents=("alvaro", "pepe", "marcus-vale"))
    with pytest.raises(InvalidInput, match="sin briefing: alvaro, pepe, marcus-vale"):
        svc.require_ready_for_debate("s")
    svc.build_briefings("s", FakeRuntime({"one_shot": [reply(), "basura"]}), agents=["alvaro", "pepe"])
    with pytest.raises(InvalidInput) as error:
        svc.require_ready_for_debate("s")
    assert "briefing fallido: pepe" in error.value.message_es
    assert "sin briefing: marcus-vale" in error.value.message_es
    svc.build_briefings("s", FakeRuntime({"one_shot": [reply(), reply()]}), agents=["pepe", "marcus-vale"])
    assert set(svc.require_ready_for_debate("s").briefings) == {"alvaro", "pepe", "marcus-vale"}


def test_regenerate_needs_an_existing_run(make_v2: Any) -> None:
    make_v2("s")
    with pytest.raises(InvalidInput):
        svc.regenerate_agent("s", "alvaro", FakeRuntime())
    with pytest.raises(NotFound):
        svc.review_get("s", "alvaro")
