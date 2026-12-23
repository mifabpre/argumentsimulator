"""RunStore: ids, persona snapshots and briefing persistence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.domain.briefing import Briefing, BriefingSet
from src.domain.persona import check_persona, persona_hash
from src.errors import InvalidInput, NotFound
from src.storage.paths import DataLayout, validate_run_id
from src.storage.runs import RunStore


@pytest.fixture
def runs(data_root: Path) -> RunStore:
    return RunStore(DataLayout(data_root))


def test_run_ids_count_up_and_ignore_the_legacy_run(runs: RunStore, data_root: Path, persona_payload) -> None:
    persona = check_persona(persona_payload()).persona
    (data_root / "situations" / "s" / "runs" / "r000-legacy").mkdir(parents=True)
    assert runs.next_run_id("s") == "r001"
    first = runs.create_run("s", {persona.slug: persona})
    second = runs.create_run("s", {persona.slug: persona}, reason="rerun")
    assert (first.run_id, second.run_id) == ("r001", "r002") and second.reason == "rerun"


def test_create_run_snapshots_personas_with_hashes(runs: RunStore, data_root: Path, persona_payload) -> None:
    persona = check_persona(persona_payload()).persona
    run = runs.create_run("s", {persona.slug: persona})
    assert run.persona_hashes == {persona.slug: persona_hash(persona)}
    assert runs.load_snapshot("s", "r001", persona.slug).name == persona.name
    assert runs.load_run("s", "r001").run_id == "r001"


def test_an_existing_run_is_never_reused(runs: RunStore, persona_payload) -> None:
    persona = check_persona(persona_payload()).persona
    runs.create_run("s", {persona.slug: persona}, run_id="r005")
    with pytest.raises(FileExistsError):
        runs.create_run("s", {persona.slug: persona}, run_id="r005")


def test_briefings_roundtrip_and_absence(runs: RunStore, persona_payload) -> None:
    persona = check_persona(persona_payload()).persona
    runs.create_run("s", {persona.slug: persona})
    assert runs.load_briefings("s", "r001") is None
    runs.save_briefings("s", BriefingSet(run_id="r001", briefings={"x": Briefing(agent="x", opinion="o")}))
    assert runs.load_briefings("s", "r001").briefings["x"].opinion == "o"


def test_missing_snapshot_and_corrupt_briefings(runs: RunStore, data_root: Path, persona_payload) -> None:
    persona = check_persona(persona_payload()).persona
    runs.create_run("s", {persona.slug: persona})
    with pytest.raises(NotFound):
        runs.load_snapshot("s", "r001", "nadie")
    (data_root / "situations" / "s" / "runs" / "r001" / "briefings.json").write_text("{no", encoding="utf-8")
    with pytest.raises(InvalidInput, match="dañado"):
        runs.load_briefings("s", "r001")


@pytest.mark.parametrize("bad", ["..", "r1", "../r001", "R001", "r001/x"])
def test_run_ids_are_validated(bad: str) -> None:
    with pytest.raises(InvalidInput):
        validate_run_id(bad)


def test_snapshot_persona_adds_to_an_existing_run(runs: RunStore, persona_payload) -> None:
    first = check_persona(persona_payload(slug="uno")).persona
    second = check_persona(persona_payload(slug="dos")).persona
    runs.create_run("s", {"uno": first})
    run = runs.snapshot_persona("s", "r001", second)
    assert set(run.persona_hashes) == {"uno", "dos"} and runs.has_snapshot("s", "r001", "dos")
    data = json.loads((runs.layout.run_json("s", "r001")).read_text(encoding="utf-8"))
    assert set(data["persona_hashes"]) == {"uno", "dos"}
