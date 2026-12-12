"""Relations between personas: model, storage, run snapshot, staleness, prompts, engine, proposal."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from src.domain.briefing import Run
from src.domain.debate import DebateConfig, DebateRecord, Outcome
from src.domain.interview import InterviewContext
from src.domain.relations import (
    Relation,
    RelationKind,
    RelationSet,
    parse_kind,
    relations_hash,
)
from src.errors import InvalidInput
from src.llm import prompts
from src.llm.fake import FakeRuntime, demo_runtime
from src.services import briefing as briefing_service
from src.services import debates as debate_service
from src.services import interview as interview_service
from src.services import relations as rel
from src.services.workspace import RELATIONS_STALE_HINT, workspace_status
from src.storage.debates import DebateStore
from src.storage.paths import DataLayout
from src.storage.personas import PersonaStore
from src.storage.runs import RunStore
from src.storage.situations import SituationStore
from tests.engine_helpers import ScriptedDebate, make_engine, make_record, run_to_end


def brief_reply() -> str:
    return json.dumps({"opinion": "Opinión.", "initial_stance": "a favor", "initial_confidence": 60})


def build(slug: str = "s") -> None:
    briefing_service.build_briefings(slug, FakeRuntime({"one_shot": [brief_reply(), brief_reply()]}))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- model and storage --------------------------------------------------------------------


def test_relation_set_round_trip_keeps_unknown_fields(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    target = data_root / "situations" / "s" / "relations.json"
    target.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "future_root": {"x": 1},
                "relations": [
                    {"source": "alvaro", "target": "pepe", "kind": "rival", "note": "n", "future_field": [1, 2]}
                ],
            }
        ),
        encoding="utf-8",
    )
    store = SituationStore(DataLayout(data_root))
    loaded = store.load_relations("s")
    store.save_relations("s", loaded)
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert saved["future_root"] == {"x": 1}
    assert saved["relations"][0]["future_field"] == [1, 2]


def test_a_missing_file_is_an_empty_set_and_nothing_is_written(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    assert SituationStore(DataLayout(data_root)).load_relations("s").relations == []
    assert rel.get_relations("s").relations == []
    assert not (data_root / "situations" / "s" / "relations.json").exists()


def test_a_damaged_file_is_refused(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    (data_root / "situations" / "s" / "relations.json").write_text("{no", encoding="utf-8")
    with pytest.raises(InvalidInput):
        rel.get_relations("s")


@pytest.mark.parametrize(
    "args",
    [
        ("alvaro", "pepe", "enemigo"),  # invalid kind
        ("alvaro", "alvaro", "rival"),  # to self
        ("alvaro", "marcus-vale", "rival"),  # agent outside the situation
        ("marcus-vale", "alvaro", "rival"),
    ],
)
def test_invalid_relations_are_refused(make_v2: Any, args: tuple[str, str, str]) -> None:
    make_v2("s")
    with pytest.raises(InvalidInput):
        rel.set_relation("s", *args)
    assert rel.get_relations("s").relations == []


def test_a_note_over_300_characters_is_refused_and_300_is_fine(make_v2: Any) -> None:
    make_v2("s")
    with pytest.raises(InvalidInput):
        rel.set_relation("s", "alvaro", "pepe", "rival", "x" * 301)
    assert rel.set_relation("s", "alvaro", "pepe", "rival", "x" * 300).note == "x" * 300


def test_a_second_relation_for_the_same_pair_replaces_the_first(make_v2: Any) -> None:
    make_v2("s")
    rel.set_relation("s", "alvaro", "pepe", "trusts", "uno")
    rel.set_relation("s", "alvaro", "pepe", "rival", "dos")
    rel.set_relation("s", "pepe", "alvaro", "ally")  # the inverse direction is another relation
    stored = rel.get_relations("s")
    assert len(stored.relations) == 2
    held = stored.between("alvaro", "pepe")
    assert held is not None and held.kind is RelationKind.RIVAL and held.note == "dos"


def test_the_kind_can_be_given_by_its_spanish_label() -> None:
    assert parse_kind("Desconfía de") is RelationKind.DISTRUSTS
    assert parse_kind("boss_of") is RelationKind.BOSS_OF
    assert parse_kind("nada") is None


def test_clear_one_and_clear_all(make_v2: Any) -> None:
    make_v2("s")
    rel.set_relation("s", "alvaro", "pepe", "rival")
    rel.set_relation("s", "pepe", "alvaro", "rival")
    assert rel.clear_relation("s", "alvaro", "pepe") is True
    assert rel.clear_relation("s", "alvaro", "pepe") is False
    assert rel.clear_all("s") == 1
    assert rel.get_relations("s").relations == []


def test_hash_ignores_origin_and_empty_set_gives_empty_string() -> None:
    agents = ["a", "b"]
    first = RelationSet(relations=[Relation(source="a", target="b", kind=RelationKind.RIVAL, note="n")])
    second = RelationSet(
        relations=[Relation(source="a", target="b", kind=RelationKind.RIVAL, note="n", origin="llm", updated_at="t")]
    )
    changed = RelationSet(relations=[Relation(source="a", target="b", kind=RelationKind.ALLY, note="n")])
    assert relations_hash(RelationSet(), agents) == ""
    assert relations_hash(first, agents) == relations_hash(second, agents) != ""
    assert relations_hash(first, agents) != relations_hash(changed, agents)


# --- run snapshot and staleness -----------------------------------------------------------


def test_a_new_run_snapshots_the_relations_and_a_later_edit_leaves_it_untouched(
    make_v2: Any, data_root: Path
) -> None:
    make_v2("s")
    rel.set_relation("s", "alvaro", "pepe", "distrusts", "porque sí")
    build()
    layout = DataLayout(data_root)
    snapshot = data_root / "situations" / "s" / "runs" / "r001" / "relations.json"
    run = RunStore(layout).load_run("s", "r001")
    assert snapshot.is_file() and run.relations_hash != ""
    before = digest(snapshot)
    rel.set_relation("s", "alvaro", "pepe", "trusts", "cambio")
    rel.set_relation("s", "pepe", "alvaro", "rival")
    assert digest(snapshot) == before
    assert RunStore(layout).load_run("s", "r001").relations_hash == run.relations_hash
    loaded = RunStore(layout).load_relations("s", "r001")
    held = loaded.between("alvaro", "pepe")
    assert held is not None and held.kind is RelationKind.DISTRUSTS and loaded.between("pepe", "alvaro") is None


def test_no_relations_means_no_snapshot_file_and_an_empty_hash(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    build()
    assert not (data_root / "situations" / "s" / "runs" / "r001" / "relations.json").exists()
    assert RunStore(DataLayout(data_root)).load_run("s", "r001").relations_hash == ""
    assert not workspace_status("s").relations_stale


def test_adding_a_relation_after_the_run_makes_it_stale_and_suggests_a_rerun(
    make_v2: Any, data_root: Path
) -> None:
    make_v2("s")
    build()
    briefing_service.accept("s", "alvaro")
    briefing_service.accept("s", "pepe")
    store = DebateStore(DataLayout(data_root))
    store.save(
        DebateRecord(
            debate_id="20261212T101530123456Z-a3f9", situation_slug="s", run_id="r001",
            status="completed", created_at="2026-12-12T10:15:30", outcome=Outcome(label="a favor"),
        )
    )
    assert workspace_status("s").next_action.key == "view_result" and not workspace_status("s").relations_stale
    rel.set_relation("s", "alvaro", "pepe", "rival")
    status = workspace_status("s")
    assert status.relations_stale
    assert RELATIONS_STALE_HINT in status.step("briefing").details
    assert status.next_action.key == "rerun"
    # A re-run takes the new snapshot and clears the flag.
    debate_service.prepare_rerun("s", FakeRuntime({"one_shot": [brief_reply(), brief_reply()]}))
    assert not workspace_status("s").relations_stale


def test_an_old_run_without_relations_is_not_stale_but_a_relation_added_later_is(
    make_v2: Any, data_root: Path
) -> None:
    make_v2("s")
    build()
    run_json = data_root / "situations" / "s" / "runs" / "r001" / "run.json"
    data = json.loads(run_json.read_text(encoding="utf-8"))
    data.pop("relations_hash", None)  # a run written before relations existed
    run_json.write_text(json.dumps(data), encoding="utf-8")
    assert Run.model_validate(data).relations_hash == ""
    assert not workspace_status("s").relations_stale
    rel.set_relation("s", "alvaro", "pepe", "rival")
    assert workspace_status("s").relations_stale


def test_editing_overrides_never_makes_a_run_stale(make_v2: Any) -> None:
    from src.services import overrides as override_service

    make_v2("s")
    build()
    override_service.set_override("s", "alvaro", stance="en contra")
    assert not workspace_status("s").relations_stale


def test_a_removed_agent_keeps_its_relation_on_disk_but_it_is_inactive(make_v2: Any, data_root: Path) -> None:
    from src.services import situations as situation_service

    make_v2("s", agents=("alvaro", "pepe", "elena-marchetti"))
    rel.set_relation("s", "alvaro", "elena-marchetti", "rival", "x")
    rel.set_relation("s", "alvaro", "pepe", "ally")
    situation_service.remove_agent("s", "elena-marchetti")
    stored = rel.get_relations("s")
    assert len(stored.relations) == 2  # still on disk
    layout = DataLayout(data_root)
    active = stored.active(["alvaro", "pepe"])
    assert [r.pair for r in active.relations] == [("alvaro", "pepe")]
    assert relations_hash(stored, ["alvaro", "pepe"]) == relations_hash(active, ["alvaro", "pepe"])
    build()
    snapshot = RunStore(layout).load_relations("s", "r001")
    assert [r.pair for r in snapshot.relations] == [("alvaro", "pepe")]
    context = interview_service.build_context("s", "alvaro", layout)
    assert [item["partner_slug"] for item in context.relations] == ["pepe"]


def test_prepare_debate_uses_the_run_snapshot_not_the_current_file(make_v2: Any) -> None:
    make_v2("s")
    rel.set_relation("s", "alvaro", "pepe", "distrusts", "original")
    build()
    briefing_service.accept("s", "alvaro")
    briefing_service.accept("s", "pepe")
    rel.set_relation("s", "alvaro", "pepe", "trusts", "editada")
    rel.set_relation("s", "pepe", "alvaro", "rival")
    record = debate_service.prepare_debate("s").record
    held = record.relations.between("alvaro", "pepe")
    assert held is not None and held.note == "original" and held.kind is RelationKind.DISTRUSTS
    assert record.relations.between("pepe", "alvaro") is None


def test_an_old_debate_record_without_relations_loads_and_round_trips() -> None:
    data = make_record().model_dump(mode="json")
    data.pop("relations")
    loaded = DebateRecord.model_validate(data)
    assert loaded.relations.relations == []
    assert DebateRecord.model_validate(loaded.model_dump(mode="json")) == loaded


# --- prompts and the engine ---------------------------------------------------------------

NOTE = "NOTA-PRIVADA-DE-ANA"


def relation_record(**config: Any) -> DebateRecord:
    record = make_record(config=DebateConfig(max_rounds=3, min_turns_per_agent=2, **config))
    record.relations = RelationSet(
        relations=[Relation(source="ana", target="beto", kind=RelationKind.DISTRUSTS, note=NOTE)]
    )
    return record


def test_without_relations_the_first_turn_prompt_is_unchanged() -> None:
    kwargs: dict[str, Any] = dict(
        round_no=1, partner_name="Beto", partner_archetype="x", turn_no=1, min_turns=3,
        stance="a favor", confidence=70, facts=[], waited=False, partner_turns=[],
    )
    plain = prompts.build_first_turn_prompt(**kwargs)
    assert prompts.build_first_turn_prompt(**kwargs, relation=None) == plain
    with_relation = prompts.build_first_turn_prompt(**kwargs, relation=("desconfía de", "nota"))
    assert "Tu relación con Beto: desconfía de." in with_relation and "<<<INICIO RELACIÓN>>>" in with_relation
    # The relation is the only difference.
    assert with_relation.replace("Tu relación con Beto: desconfía de.\n<<<INICIO RELACIÓN>>>\nnota\n<<<FIN RELACIÓN>>>\n\n", "") == plain


def test_a_situation_without_relations_gives_the_same_prompts() -> None:
    plain_script, with_empty = ScriptedDebate(), ScriptedDebate()
    engine, _, _ = make_engine(plain_script, make_record(config=DebateConfig(max_rounds=2, min_turns_per_agent=2)))
    run_to_end(engine)
    record = make_record(config=DebateConfig(max_rounds=2, min_turns_per_agent=2))
    record.relations = RelationSet()
    engine, _, _ = make_engine(with_empty, record)
    run_to_end(engine)
    assert plain_script.prompts_by_agent == with_empty.prompts_by_agent
    assert all("Tu relación" not in p for items in plain_script.prompts_by_agent.values() for _, p in items)


def test_only_the_holder_sees_the_relation_and_only_about_the_partner_it_meets() -> None:
    script = ScriptedDebate()
    engine, _, _ = make_engine(script, relation_record())
    run_to_end(engine)

    # Nobody but ana ever receives the note or a relation line.
    for agent in ("beto", "carla", "dani"):
        for _, prompt in script.prompts_by_agent[agent]:
            assert NOTE not in prompt and "Tu relación con" not in prompt

    first_turns = [p for kind, p in script.prompts_by_agent["ana"] if kind == "turn" and "NUEVA DISCUSIÓN" in p]
    assert len(first_turns) == 3  # one discussion per round
    with_relation = [p for p in first_turns if "Tu relación con Beto: desconfía de." in p]
    with_beto = [p for p in first_turns if "con Beto," in p]
    assert with_beto  # the pairing met Beto at least once
    # Every first turn with Beto carries it (again when they meet in a later round) and no other does.
    assert with_relation == with_beto and all(NOTE in p for p in with_relation)
    for prompt in first_turns:
        if "con Beto," not in prompt:
            assert "Tu relación" not in prompt and NOTE not in prompt
    # Later turns of the same discussion do not repeat it.
    later = [p for kind, p in script.prompts_by_agent["ana"] if kind == "turn" and "NUEVA DISCUSIÓN" not in p]
    assert all(NOTE not in p for p in later)


def test_priming_ask_and_vote_prompts_never_contain_relations() -> None:
    script = ScriptedDebate()
    engine, _, _ = make_engine(script, relation_record())
    run_to_end(engine)
    for agent, items in script.prompts_by_agent.items():
        for kind, prompt in items:
            if kind in ("priming", "vote", "ask"):
                assert NOTE not in prompt and "Tu relación" not in prompt, (agent, kind)
    assert NOTE not in prompts.build_ask_prompt("¿qué opinas?", [])
    assert NOTE not in prompts.build_vote_prompt([])


def test_in_the_plenary_the_holder_gets_the_relation_once_when_the_partner_first_speaks() -> None:
    script = ScriptedDebate()
    engine, _, _ = make_engine(script, relation_record(plenary=True, plenary_turns_per_agent=2))
    run_to_end(engine)
    ana_plenary = [p for kind, p in script.prompts_by_agent["ana"] if kind == "plenary"]
    assert len(ana_plenary) == 2
    holders = [p for p in ana_plenary if "Tu relación con Beto: desconfía de." in p]
    assert len(holders) == 1 and sum(NOTE in p for p in ana_plenary) == 1
    for agent in ("beto", "carla", "dani"):
        assert all(NOTE not in p and "Tu relación" not in p for _, p in script.prompts_by_agent[agent])


# --- interview (Phase 5 slot) --------------------------------------------------------------


def test_the_interview_context_has_the_holders_relations_and_none_of_another_agent(
    make_v2: Any, data_root: Path
) -> None:
    make_v2("s")
    rel.set_relation("s", "alvaro", "pepe", "distrusts", "NOTA-ALVARO")
    rel.set_relation("s", "pepe", "alvaro", "boss_of", "NOTA-PEPE")
    layout = DataLayout(data_root)
    alvaro = interview_service.build_context("s", "alvaro", layout)
    assert [(item["partner_slug"], item["kind"], item["note"]) for item in alvaro.relations] == [
        ("pepe", "distrusts", "NOTA-ALVARO")
    ]
    prompt = prompts.build_interview_priming_prompt(
        interview_service.check_draft(dict(PersonaStore(layout).load("alvaro").raw)).persona,
        900,
        alvaro,
    )
    assert "Tu relación con Pepe: desconfía de." in prompt and "NOTA-ALVARO" in prompt
    assert "NOTA-PEPE" not in prompt
    # No context relations: the block disappears and the prompt matches the Phase 5 text.
    bare = InterviewContext(situation_slug="s", brief="b")
    assert "relaciones" not in prompts.build_interview_priming_prompt(
        interview_service.check_draft({"slug": "x", "name": "X", "archetype": "y"}).persona, 900, bare
    )


# --- LLM proposal --------------------------------------------------------------------------


def proposal(*entries: Any) -> str:
    return json.dumps(list(entries))


def test_the_proposal_prompt_has_the_brief_and_public_traits_but_no_private_text(make_v2: Any) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": [proposal()]})
    rel.propose_relations("s", runtime)
    (_, prompt), = runtime.calls
    assert "Brief compartido." in prompt and "alvaro" in prompt and "pepe" in prompt
    assert "Secreto de alvaro" not in prompt and "Secreto de pepe" not in prompt


def test_a_proposal_never_changes_a_user_relation_and_reports_invalid_entries(make_v2: Any) -> None:
    make_v2("s")
    rel.set_relation("s", "alvaro", "pepe", "trusts", "mía")
    runtime = FakeRuntime(
        {
            "one_shot": [
                proposal(
                    {"source": "alvaro", "target": "pepe", "kind": "rival", "note": "de la IA"},  # user pair
                    {"source": "pepe", "target": "alvaro", "kind": "distrusts", "note": "ok"},
                    {"source": "pepe", "target": "pepe", "kind": "rival"},  # self
                    {"source": "pepe", "target": "fantasma", "kind": "rival"},  # outside
                    {"source": "pepe", "target": "alvaro", "kind": "enemigo"},  # kind
                    {"source": "pepe", "target": "alvaro", "kind": "rival", "note": "x" * 301},  # note
                    "no es un objeto",
                )
            ]
        }
    )
    proposals, warnings = rel.propose_relations("s", runtime)
    assert [(r.source, r.target, r.kind.value, r.origin) for r in proposals] == [
        ("pepe", "alvaro", "distrusts", "llm")
    ]
    assert len(warnings) == 6 and any("ya tiene una relación fijada por ti" in w for w in warnings)
    assert rel.get_relations("s").between("pepe", "alvaro") is None  # proposing saves nothing

    forced = Relation(source="alvaro", target="pepe", kind=RelationKind.RIVAL, note="de la IA", origin="llm")
    saved = rel.accept_proposals("s", [*proposals, forced])
    assert [r.pair for r in saved] == [("pepe", "alvaro")]
    stored = rel.get_relations("s")
    mine = stored.between("alvaro", "pepe")
    assert mine is not None and mine.kind is RelationKind.TRUSTS and mine.origin == "user"
    theirs = stored.between("pepe", "alvaro")
    assert theirs is not None and theirs.origin == "llm"


def test_a_reply_that_is_not_a_list_is_an_llm_error(make_v2: Any) -> None:
    from src.errors import LLMError

    make_v2("s")
    with pytest.raises(LLMError):
        rel.propose_relations("s", FakeRuntime({"one_shot": ["no sé"]}))


def test_the_demo_script_answers_the_proposal(make_v2: Any) -> None:
    make_v2("s")
    proposals, warnings = rel.propose_relations("s", demo_runtime())
    assert warnings == [] and len(proposals) == 1
    assert proposals[0].source == "alvaro" and proposals[0].target == "pepe"


def test_the_demo_proposal_ignores_bullets_in_the_brief(make_v2: Any, data_root: Path) -> None:
    make_v2("s", brief="Lista:" + chr(10) + "- foo (bar)" + chr(10) + "- baz (qux)")
    proposals, _ = rel.propose_relations("s", demo_runtime())
    assert [(r.source, r.target) for r in proposals] == [("alvaro", "pepe")]
