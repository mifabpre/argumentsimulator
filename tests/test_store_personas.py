"""PersonaStore: tolerant reads that never write back, atomic saves, no overwrite by default."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.domain.persona import check_persona
from src.errors import Conflict, InvalidInput, NotFound
from src.storage.paths import DataLayout
from src.storage.personas import PersonaStore


@pytest.fixture
def store(data_root: Path) -> PersonaStore:
    return PersonaStore(DataLayout(data_root))


def test_load_all_returns_the_four_real_personas_reviewed(real_cast: Path, store: PersonaStore) -> None:
    found, warnings = store.load_all()
    assert warnings == [] and sorted(found) == ["alvaro", "elena-marchetti", "marcus-vale", "pepe"]
    assert all(c.persona.params_reviewed and c.clean for c in found.values())


def test_loading_never_writes_to_disk(real_cast: Path, store: PersonaStore) -> None:
    before = {p.name: p.read_bytes() for p in real_cast.glob("*.json")}
    store.load_all()
    store.load("alvaro")
    assert {p.name: p.read_bytes() for p in real_cast.glob("*.json")} == before


def test_a_bad_parameter_on_disk_is_reported_and_left_untouched(data_root: Path, store: PersonaStore) -> None:
    target = data_root / "cast" / "x.json"
    target.write_text(json.dumps({"slug": "x", "name": "X", "archetype": "a", "persuasibility": 99}), encoding="utf-8")
    before = target.read_bytes()
    check = store.load("x")
    assert [i.field for i in check.issues] == ["persuasibility"]
    assert target.read_bytes() == before


def test_missing_and_corrupt_files(data_root: Path, store: PersonaStore) -> None:
    with pytest.raises(NotFound):
        store.load("nadie")
    (data_root / "cast" / "roto.json").write_text("{no", encoding="utf-8")
    with pytest.raises(InvalidInput):
        store.load("roto")
    (data_root / "cast" / "otro.json").write_text(
        json.dumps({"slug": "distinto", "name": "n", "archetype": "a"}), encoding="utf-8"
    )
    with pytest.raises(InvalidInput):
        store.load("otro")
    found, warnings = store.load_all()
    assert found == {} and len(warnings) == 2


def test_save_is_atomic_refuses_overwrite_and_keeps_extras(
    data_root: Path, store: PersonaStore, persona_payload
) -> None:
    persona = check_persona(persona_payload(slug="nuevo", campo_futuro=[1])).persona
    target = store.save(persona)
    assert json.loads(target.read_text(encoding="utf-8"))["campo_futuro"] == [1]
    assert [p.name for p in (data_root / "cast").iterdir()] == ["nuevo.json"]  # no temp leftovers
    with pytest.raises(Conflict):
        store.save(persona)
    store.save(persona, overwrite=True)


def test_traversal_slugs_are_rejected(store: PersonaStore) -> None:
    with pytest.raises(InvalidInput):
        store.load("../x")
