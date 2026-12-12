"""SituationStore and the situations service."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.domain.overrides import AgentOverride, OverrideSet
from src.errors import Conflict, InvalidInput, NotFound
from src.services import situations as svc
from src.storage.paths import DataLayout
from src.storage.situations import SituationStore


def test_create_writes_situation_json_immediately(data_root: Path) -> None:
    situation = svc.create("Mi Situación", ["Álvaro", "pepe", "alvaro"], brief="Brief")
    folder = data_root / "situations" / "mi-situacion"
    assert situation.agents == ["alvaro", "pepe"] and situation.title == "Mi Situación"
    assert json.loads((folder / "situation.json").read_text(encoding="utf-8"))["slug"] == "mi-situacion"
    assert (folder / "brief.md").read_text(encoding="utf-8") == "Brief\n"


def test_create_conflicts_unless_overwrite_and_overwrite_keeps_the_run(data_root: Path) -> None:
    svc.create("s", ["a", "b"], brief="uno")
    with pytest.raises(Conflict):
        svc.create("s", ["a", "b"])
    store = SituationStore(DataLayout(data_root))
    stored = store.get("s")
    stored.current_run_id = "r001"
    store.save(stored)
    again = svc.create("s", ["c", "d"], brief="dos", overwrite=True)
    assert again.agents == ["c", "d"] and again.current_run_id == "r001"
    assert store.read_brief("s") == "dos"


@pytest.mark.parametrize("bad", ["../x", "..\\x", "a/b", "C:x"])
def test_path_like_names_are_rejected(data_root: Path, bad: str) -> None:
    with pytest.raises(InvalidInput):
        svc.create(bad, ["a"])
    with pytest.raises(InvalidInput):
        svc.create("ok", [bad])


def test_agents_are_required_and_bounded(data_root: Path) -> None:
    with pytest.raises(InvalidInput):
        svc.create("s", [])
    with pytest.raises(InvalidInput):
        svc.create("s", [f"a{i}" for i in range(13)])


def test_set_private_requires_membership_and_saves_atomically(data_root: Path) -> None:
    svc.create("s", ["a", "b"])
    svc.set_private("s", "a", "secreto")
    assert svc.get_private("s", "a") == "secreto"
    with pytest.raises(InvalidInput):
        svc.set_private("s", "zz", "x")
    assert not list((data_root / "situations" / "s" / "private").glob("*.tmp"))


def test_brief_cannot_be_blank_and_unknown_situations_are_not_found(data_root: Path) -> None:
    svc.create("s", ["a", "b"])
    with pytest.raises(InvalidInput):
        svc.set_brief("s", "   ")
    with pytest.raises(NotFound):
        svc.get("nada")


def test_legacy_folders_say_to_migrate(data_root: Path) -> None:
    (data_root / "situations" / "viejo").mkdir()
    with pytest.raises(NotFound, match="migrate"):
        svc.get("viejo")


def test_removing_an_agent_keeps_its_override(data_root: Path) -> None:
    svc.create("s", ["a", "b"])
    svc.add_agent("s", "c")
    store = SituationStore(DataLayout(data_root))
    store.save_overrides("s", OverrideSet(agents={"c": AgentOverride(stance="a favor")}))
    situation = svc.remove_agent("s", "c")
    assert situation.agents == ["a", "b"]
    assert store.load_overrides("s").agents["c"].stance == "a favor"
    with pytest.raises(InvalidInput):
        svc.remove_agent("s", "c")


def test_empty_overrides_are_dropped_on_save(data_root: Path) -> None:
    svc.create("s", ["a", "b"])
    store = SituationStore(DataLayout(data_root))
    store.save_overrides("s", OverrideSet(agents={"a": AgentOverride(), "b": AgentOverride(confidence=5)}))
    assert list(store.load_overrides("s").agents) == ["b"]


def test_list_situations_only_returns_migrated_ones(data_root: Path) -> None:
    svc.create("uno", ["a", "b"])
    (data_root / "situations" / "viejo").mkdir()
    assert [s.slug for s in svc.list_situations()] == ["uno"]
