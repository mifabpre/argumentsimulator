"""One test per confirmed defect fixed in Phase 1 (each failed before its fix)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from src.domain.debate import Turn, Vote
from src.engine.replay import ReplayView, render_view
from src.errors import InvalidInput, LLMError, NotFound
from src.llm.fake import FakeRuntime
from src.main import main
from src.services import briefing as briefing_service
from src.services import cast as cast_service
from src.services.debates import prepare_debate
from src.storage.debates import DebateStore
from src.storage.migration import migrate_legacy
from src.storage.paths import DataLayout
from src.storage.personas import PersonaStore

PARAMS = ("assertiveness", "verbosity", "emotionality", "argument_style")


def migrate(data_root: Path) -> None:
    """Migrate the legacy situations of a temp data root (additive)."""
    migrate_legacy(DataLayout(data_root))


def legacy_store(data_root: Path) -> DebateStore:
    return DebateStore(DataLayout(data_root))


# --- debate record names ------------------------------------------------------


def test_find_latest_record_matches_the_exact_situation_prefix(
    data_root: Path, fixtures_dir: Path
) -> None:
    for name in ("a_20260101T000000Z.json", "a_b_20260102T000000Z.json"):
        shutil.copy(fixtures_dir / "debate_v1.json", data_root / "debates" / name)
    store = legacy_store(data_root)
    latest = store.find_latest_legacy("a")
    assert latest is not None and latest.name == "a_20260101T000000Z.json"
    assert store.find_latest_legacy("zzz") is None


def test_debate_ids_never_collide(data_root: Path, make_v2: Any) -> None:
    make_v2("s")
    store = legacy_store(data_root)
    ids = set()
    for _ in range(50):
        debate_id = store.new_debate_id("s")
        assert debate_id not in ids
        ids.add(debate_id)
    assert len(ids) == 50


def test_two_debates_started_in_the_same_second_get_two_records(
    data_root: Path, make_v2: Any
) -> None:
    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [briefing_reply(), briefing_reply("en contra")]}))
    store = legacy_store(data_root)
    first = prepare_debate("s").record
    second = prepare_debate("s").record
    store.save(first)
    store.save(second)
    assert first.debate_id != second.debate_id
    assert {r.debate_id for r in store.list_records("s")} == {first.debate_id, second.debate_id}


# --- transcript rendering ---------------------------------------------------------


def test_render_tolerates_a_speaker_missing_from_the_participants() -> None:
    from src.domain.debate import RoundInfo
    from src.engine.replay import ReplayDiscussion

    view = ReplayView(
        situation="s",
        rounds=[RoundInfo(round=1, pairs=[("fantasma", "otro")])],
        discussions=[ReplayDiscussion("R1-P1", 1, ("fantasma", "otro"))],
        turns=[Turn(turn_id="t1", discussion_id="R1-P1", round=1, agent="fantasma",
                                                 argument="Hola", stance="a favor", confidence=50)],
    )
    text = render_view(view)
    assert "fantasma" in text and "Hola" in text


def test_a_vote_note_with_a_pipe_and_a_newline_stays_one_table_row() -> None:
    view = ReplayView(situation="s", votes=[Vote(agent="alvaro", choice="a favor", confidence=70, note="a | b\nc")])
    rows = [line for line in render_view(view).splitlines() if line.startswith("| alvaro")]
    assert len(rows) == 1
    assert "a \\| b<br>c" in rows[0]
    assert rows[0].replace("\\|", "").count("|") == 5  # exactly the 4 columns


# --- tolerant loading ------------------------------------------------------------------


def test_a_corrupt_persona_file_is_skipped_with_a_warning(
    real_cast: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (real_cast / "roto.json").write_text("{no json", encoding="utf-8")
    (real_cast / "peligro.json").write_text(
        '{"slug": "../evil", "name": "X", "archetype": "y"}', encoding="utf-8"
    )
    personas, warnings = cast_service.check_all()
    assert sorted(personas) == ["alvaro", "elena-marchetti", "marcus-vale", "pepe"]
    assert len(warnings) == 2 and any("roto.json" in w for w in warnings)
    assert main(["cast", "list"]) == 0
    assert "AVISO" in capsys.readouterr().out


def test_a_corrupt_briefings_file_gives_a_clear_error(
    data_root: Path, make_v2: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    make_v2("s")
    run_dir = data_root / "situations" / "s" / "runs" / "r001"
    run_dir.mkdir(parents=True)
    (run_dir / "briefings.json").write_text("{no json", encoding="utf-8")
    sit = data_root / "situations" / "s" / "situation.json"
    payload = json.loads(sit.read_text(encoding="utf-8"))
    payload["current_run_id"] = "r001"
    sit.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(InvalidInput, match="dañado"):
        briefing_service.load_current_briefings("s")
    assert main(["briefing", "show", "--situation", "s"]) == 1
    assert "dañado" in capsys.readouterr().out


def test_a_corrupt_legacy_opinions_file_does_not_break_the_migration(
    data_root: Path, make_situation: Any
) -> None:
    folder = make_situation("s")
    (folder / "opinions.json").write_text("{no json", encoding="utf-8")
    report = migrate_legacy(DataLayout(data_root))
    assert [m.slug for m in report.migrated] == ["s"]
    assert any("opinions.json" in note for note in report.migrated[0].notes)
    assert (folder / "situation.json").is_file()
    assert not (folder / "runs").exists()
    assert (folder / "opinions.json").read_text(encoding="utf-8") == "{no json"


def test_legacy_opinions_with_one_bad_entry_still_migrate_the_good_ones(
    data_root: Path, make_situation: Any, fixtures_dir: Path
) -> None:
    folder = make_situation("s")
    entries = json.loads((fixtures_dir / "situation" / "opinions_v1.json").read_text(encoding="utf-8"))
    entries.append({"persona": "no es un objeto"})
    (folder / "opinions.json").write_text(json.dumps(entries), encoding="utf-8")
    migrate(data_root)
    briefings = briefing_service.load_current_briefings("s")
    assert len(briefings.briefings) == len(entries) - 1


def test_v1_opinions_without_the_new_parameters_migrate_as_not_reviewed(
    data_root: Path, make_situation: Any, fixtures_dir: Path
) -> None:
    folder = make_situation("s")
    shutil.copy(fixtures_dir / "situation" / "opinions_v1.json", folder / "opinions.json")
    migrate(data_root)
    briefings = briefing_service.load_current_briefings("s")
    assert len(briefings.briefings) == 2
    snapshot = json.loads(
        (folder / "runs" / "r000-legacy" / "personas" / "alvaro.json").read_text(encoding="utf-8")
    )
    assert snapshot["params_reviewed"] is False and snapshot["assertiveness"] == 5


def test_a_corrupt_debate_record_is_skipped_in_listings(
    data_root: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good = data_root / "debates" / "legacy_20260101T000000Z.json"
    shutil.copy(fixtures_dir / "debate_v1.json", good)
    bad = data_root / "debates" / "legacy_20260102T000000Z.json"
    bad.write_text("{no json", encoding="utf-8")
    store = legacy_store(data_root)
    assert store.legacy_files() == [good]
    assert store.find_latest_legacy("legacy") == good
    assert main(["transcript", "list"]) == 0
    out = capsys.readouterr().out
    assert good.name in out and bad.name not in out
    assert main(["transcript", "show", "--situation", "legacy"]) == 0


# --- persona files keep unknown fields ----------------------------------------------------


@pytest.mark.parametrize("slug", ["alvaro", "elena-marchetti", "marcus-vale", "pepe"])
def test_loading_and_resaving_a_real_persona_keeps_its_parameters(
    slug: str, real_cast: Path, fixtures_dir: Path, data_root: Path
) -> None:
    original = json.loads((fixtures_dir / "cast" / f"{slug}.json").read_text(encoding="utf-8"))
    assert all(name in original for name in PARAMS)
    store = PersonaStore(DataLayout(data_root))
    store.save(store.load(slug).persona, overwrite=True)
    saved = json.loads((real_cast / f"{slug}.json").read_text(encoding="utf-8"))
    for name in (*PARAMS, "persuasibility"):
        assert saved[name] == original[name]


def test_unknown_future_fields_survive_a_roundtrip(real_cast: Path, data_root: Path) -> None:
    payload = json.loads((real_cast / "pepe.json").read_text(encoding="utf-8"))
    payload["campo_futuro"] = {"x": [1, 2]}
    (real_cast / "pepe.json").write_text(json.dumps(payload), encoding="utf-8")
    store = PersonaStore(DataLayout(data_root))
    store.save(store.load("pepe").persona, overwrite=True)
    assert json.loads((real_cast / "pepe.json").read_text(encoding="utf-8"))["campo_futuro"] == {"x": [1, 2]}


def test_a_persona_without_the_new_parameters_still_loads(
    data_root: Path, fixtures_dir: Path
) -> None:
    shutil.copy(fixtures_dir / "persona_no_params.json", data_root / "cast" / "legacy-lucia.json")
    check = PersonaStore(DataLayout(data_root)).load("legacy-lucia")
    assert check.persona.persuasibility == 6 and check.persona.model_extra == {}
    assert not check.persona.params_reviewed


# --- briefing --------------------------------------------------------------------------------


def briefing_reply(stance: str = "a favor") -> str:
    return json.dumps({"opinion": "Mi opinión.", "initial_stance": stance, "initial_confidence": 80})


def test_the_payload_private_knowledge_is_never_trusted(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    raw = json.dumps({"opinion": "o", "private_knowledge": "INVENTADO", "initial_stance": "a favor",
                      "initial_confidence": 60})
    runtime = FakeRuntime({"one_shot": [raw, raw]})
    briefing_service.build_briefings("s", runtime)
    saved = (data_root / "situations" / "s" / "runs" / "r001" / "briefings.json").read_text(encoding="utf-8")
    assert "INVENTADO" not in saved


def test_a_failed_briefing_is_not_saved_as_a_fake_abstention(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": [briefing_reply(), "esto no es json"]})

    report = briefing_service.build_briefings("s", runtime)

    assert report.built == ["alvaro"] and list(report.failed) == ["pepe"]
    saved = json.loads(
        (data_root / "situations" / "s" / "runs" / "r001" / "briefings.json").read_text(encoding="utf-8")
    )["briefings"]
    assert saved["alvaro"]["status"] == "ok"
    assert saved["pepe"]["status"] == "failed" and saved["pepe"]["initial_stance"] is None
    assert saved["pepe"]["initial_confidence"] is None


def test_when_every_briefing_fails_nothing_looks_like_a_valid_briefing(
    make_v2: Any, data_root: Path
) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": [LLMError("caído"), "basura"]})
    report = briefing_service.build_briefings("s", runtime)
    assert set(report.failed) == {"alvaro", "pepe"}
    assert all(not b.ok and b.initial_stance is None for b in report.briefing_set.briefings.values())


def test_a_failed_rebuild_keeps_the_existing_good_briefing(make_v2: Any) -> None:
    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [briefing_reply(), briefing_reply("en contra")]}))
    before = briefing_service.review_get("s", "pepe")

    report = briefing_service.build_briefings(
        "s", FakeRuntime({"one_shot": [LLMError("caído")]}), agents=["pepe"]
    )

    assert report.kept == ["pepe"] and "pepe" in report.failed
    after = briefing_service.review_get("s", "pepe")
    assert after.ok and after.model_dump() == before.model_dump()


def test_a_debate_refuses_to_start_while_a_briefing_is_failed_or_missing(make_v2: Any) -> None:
    make_v2("s", agents=("alvaro", "pepe", "marcus-vale"))
    briefing_service.build_briefings(
        "s", FakeRuntime({"one_shot": [briefing_reply(), "basura"]}), agents=["alvaro", "pepe"]
    )
    with pytest.raises(InvalidInput) as error:
        prepare_debate("s")
    message = error.value.message_es
    assert "pepe" in message and "marcus-vale" in message and "alvaro" not in message


def test_briefing_build_rejects_unsafe_agent_slugs_in_the_service(make_v2: Any) -> None:
    make_v2("s")
    with pytest.raises(InvalidInput):
        briefing_service.build_briefings("s", FakeRuntime(), agents=["../x"])


# --- debate startup ----------------------------------------------------------------------


def test_a_failed_session_start_saves_the_record_as_failed(data_root: Path, make_v2: Any) -> None:
    from src.services.debates import start_debate

    make_v2("s")
    briefing_service.build_briefings("s", FakeRuntime({"one_shot": [briefing_reply(), briefing_reply("en contra")]}))

    def always_down(label: str, prompt: str, index: int) -> str:
        raise LLMError("sin servidor")

    runner = start_debate(prepare_debate("s"), FakeRuntime(always_down), retry_delay_s=0.0)
    assert runner.join(10)
    saved = legacy_store(data_root).list_records("s")
    assert len(saved) == 1 and saved[0].status == "failed" and not saved[0].turns


# --- replay path resolution ---------------------------------------------------------------------


def test_resolve_replay_path_rules(data_root: Path, tmp_path: Path) -> None:
    store = legacy_store(data_root)
    inside = data_root / "debates" / "ok_20260101T000000Z.json"
    inside.write_text("{}", encoding="utf-8")
    assert store.resolve_replay_path(str(inside)) == inside.resolve()
    assert store.resolve_replay_path(inside.name) == inside.resolve()

    outside = tmp_path / "x.json"
    outside.write_text("{}", encoding="utf-8")
    not_json = data_root / "debates" / "x.txt"
    not_json.write_text("x", encoding="utf-8")
    nested = data_root / "debates" / "sub"
    nested.mkdir()
    (nested / "deep.json").write_text("{}", encoding="utf-8")
    for bad in (str(outside), str(not_json), str(nested / "deep.json"), "..\\..\\x.json"):
        with pytest.raises(InvalidInput):
            store.resolve_replay_path(bad)
    with pytest.raises(NotFound):
        store.resolve_replay_path(str(data_root / "debates" / "missing.json"))
