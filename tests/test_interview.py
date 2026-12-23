"""Persona test interview: service, prompts, storage of the optional log. Fake runtime only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from src.domain.debate import DebateConfig
from src.domain.interview import InterviewContext
from src.domain.persona import check_persona
from src.engine.protocol import RedLineClaim, parse_interview_answer, red_line_flag
from src.errors import InvalidInput
from src.llm import prompts
from src.llm.fake import FakeRuntime, demo_runtime
from src.services import briefing as briefing_service
from src.services import debates as debate_service
from src.services import interview as svc
from src.services.workspace import workspace_status
from src.storage.interviews import InterviewStore
from src.storage.paths import DataLayout
from src.storage.personas import PersonaStore

PEPE_LABEL = "interview-pepe"


def reply(answer: str = "Mi respuesta.", red_line: Any = None) -> str:
    return json.dumps({"answer": answer, "red_line": red_line})


def pepe_draft(data_root: Path, **changes: Any) -> dict[str, Any]:
    draft = dict(PersonaStore(DataLayout(data_root)).load("pepe").raw)
    draft.update(changes)
    return draft


def tree_digest(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def briefing_reply(opinion: str) -> str:
    return json.dumps({"opinion": opinion, "initial_stance": "en contra", "initial_confidence": 70})


# ---------------------------------------------------------------- calls and limits


def test_two_questions_use_one_session_with_three_calls(real_cast: Path, data_root: Path) -> None:
    runtime = FakeRuntime({PEPE_LABEL: ["listo", reply("Uno."), reply("Dos.")]})
    opened: list[str] = []
    original = runtime.open_session
    runtime.open_session = lambda label: (opened.append(label), original(label))[1]  # type: ignore[method-assign]

    answers = svc.run_interview(pepe_draft(data_root), ["¿Uno?", "¿Dos?"], runtime)

    assert opened == [PEPE_LABEL]
    assert [label for label, _ in runtime.calls] == [PEPE_LABEL] * 3
    assert [a.answer for a in answers] == ["Uno.", "Dos."]
    assert all(a.status == "ok" and a.length == len(a.answer) and a.max_chars > 0 for a in answers)


@pytest.mark.parametrize("questions", [[], ["a", "b", "c", "d"], ["bien", "   "], [""]])
def test_a_bad_number_or_an_empty_question_is_refused_before_any_call(
    real_cast: Path, data_root: Path, questions: list[str]
) -> None:
    runtime = FakeRuntime({PEPE_LABEL: ["listo", reply()]})
    with pytest.raises(InvalidInput):
        svc.run_interview(pepe_draft(data_root), questions, runtime)
    assert runtime.calls == []


def test_the_progress_callback_gets_one_start_per_question(real_cast: Path, data_root: Path) -> None:
    events: list[tuple[int, int, str, str]] = []
    runtime = FakeRuntime({PEPE_LABEL: ["listo", reply(), reply()]})
    svc.run_interview(pepe_draft(data_root), ["a", "b"], runtime, progress=lambda *args: events.append(args))
    assert events == [(1, 2, "pepe", "start"), (2, 2, "pepe", "start")]


def test_the_limits_decide_the_max_chars(real_cast: Path, data_root: Path) -> None:
    runtime = FakeRuntime({PEPE_LABEL: ["listo", reply()]})
    wide = DebateConfig(verbosity_base_chars=1000)
    narrow = svc.run_interview(pepe_draft(data_root), ["a"], runtime)[0].max_chars
    runtime2 = FakeRuntime({PEPE_LABEL: ["listo", reply()]})
    wider = svc.run_interview(pepe_draft(data_root), ["a"], runtime2, limits=wide)[0].max_chars
    assert wider - narrow == 700  # 1000 - 300 base characters


def test_limits_for_uses_the_situation_defaults_only_with_context(make_v2: Any) -> None:
    from src.services import situations as situation_service

    make_v2("s")
    situation = situation_service.get("s")
    situation.debate_defaults.verbosity_base_chars = 777
    from src.services._common import resolve_layout
    from src.storage.situations import SituationStore

    SituationStore(resolve_layout()).save(situation)
    context = svc.build_context("s", "pepe")
    assert svc.limits_for(context).verbosity_base_chars == 777
    assert svc.limits_for(None).verbosity_base_chars == DebateConfig().verbosity_base_chars


# ---------------------------------------------------------------- prompts and context


def test_priming_has_name_numbered_red_lines_and_parameters_but_no_situation_data(
    real_cast: Path, data_root: Path
) -> None:
    runtime = FakeRuntime({PEPE_LABEL: ["listo", reply()]})
    draft = pepe_draft(data_root)
    svc.run_interview(draft, ["¿Hola?"], runtime)
    priming = runtime.calls[0][1]
    assert priming.startswith(prompts.INTERVIEW_HEADER)
    assert "Nombre: Pepe" in priming
    assert "  1. No dejaré de confiar" in priming and "  3. Asumo mis riesgos" in priming
    assert "Persuasibilidad 3/10" in priming and "Asertividad 8/10" in priming
    assert "Estilo argumental:" in priming
    assert "Esto es una entrevista de prueba, no un debate" in priming
    assert "BRIEF" not in priming and "CONOCIMIENTO PRIVADO" not in priming
    assert "<<<INICIO PREGUNTA>>>" in runtime.calls[1][1]


def test_with_context_the_agent_gets_only_its_own_data(make_v2: Any) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": [briefing_reply("OPINION-ALVARO"), briefing_reply("OPINION-PEPE")]})
    briefing_service.build_briefings("s", runtime)

    context = svc.build_context("s", "pepe")
    assert context.brief == "Brief compartido." and context.private == "Secreto de pepe."
    assert context.briefing_opinion == "OPINION-PEPE" and context.briefing_stance == "en contra"
    assert context.relations == []

    draft = dict(PersonaStore(DataLayout(Path(_data_root()))).load("pepe").raw)
    interview = FakeRuntime({PEPE_LABEL: ["listo", reply()]})
    svc.run_interview(draft, ["¿Hola?"], interview, context)
    priming = interview.calls[0][1]
    assert "<<<INICIO BRIEF>>>\nBrief compartido.\n<<<FIN BRIEF>>>" in priming
    assert "<<<INICIO CONOCIMIENTO PRIVADO>>>\nSecreto de pepe.\n<<<FIN CONOCIMIENTO PRIVADO>>>" in priming
    assert "<<<INICIO OPINIÓN>>>\nOPINION-PEPE\n<<<FIN OPINIÓN>>>" in priming
    assert "Secreto de alvaro" not in priming and "OPINION-ALVARO" not in priming


def _data_root() -> str:
    from src.config import load_config

    return str(load_config().data_root)


def test_a_failed_briefing_gives_no_briefing_and_no_stance(make_v2: Any) -> None:
    make_v2("s")
    runtime = FakeRuntime({"one_shot": ["esto no es json", briefing_reply("OPINION-PEPE")]})
    briefing_service.build_briefings("s", runtime)
    context = svc.build_context("s", "alvaro")
    assert context.briefing_opinion is None and context.briefing_stance is None
    assert context.briefing_confidence is None
    assert context.private == "Secreto de alvaro."


def test_an_agent_outside_the_situation_is_refused(make_v2: Any) -> None:
    make_v2("s", agents=("alvaro",))
    with pytest.raises(InvalidInput):
        svc.build_context("s", "pepe")


def test_the_interview_context_has_an_empty_relations_slot() -> None:
    assert InterviewContext().relations == []
    prompt = prompts.build_interview_priming_prompt(
        check_persona({"slug": "x", "name": "X", "archetype": "y"}).persona, 300, InterviewContext(brief="b")
    )
    assert "relaci" not in prompt.lower()


# ---------------------------------------------------------------- replies


def test_a_self_reported_red_line_shows_the_text_of_that_line(real_cast: Path, data_root: Path) -> None:
    runtime = FakeRuntime(
        {PEPE_LABEL: ["listo", reply("Cedo.", {"index": 2, "explanation": "cedí"}), reply("Raro.", {"index": 9})]}
    )
    draft = pepe_draft(data_root)
    first, second = svc.run_interview(draft, ["a", "b"], runtime)
    assert first.red_line is not None and first.red_line.index == 2
    assert first.red_line.text == draft["red_lines"][1] and first.red_line.explanation == "cedí"
    assert second.red_line is not None and second.red_line.index == 0
    assert second.warnings and "no válido" in second.warnings[0]


def test_two_invalid_replies_give_one_corrective_call_then_a_failed_answer(
    real_cast: Path, data_root: Path
) -> None:
    runtime = FakeRuntime({PEPE_LABEL: ["listo", "prosa sin json", "otra vez prosa"]})
    answers = svc.run_interview(pepe_draft(data_root), ["¿Hola?"], runtime)
    assert len(runtime.calls) == 3  # priming, question, ONE corrective
    assert runtime.calls[2][1] == prompts.CORRECTIVE_INTERVIEW
    assert answers[0].status == "failed" and answers[0].answer == "" and answers[0].error


def test_a_valid_second_reply_after_the_corrective_is_accepted(real_cast: Path, data_root: Path) -> None:
    runtime = FakeRuntime({PEPE_LABEL: ["listo", "prosa", reply("Ahora sí.")]})
    answers = svc.run_interview(pepe_draft(data_root), ["¿Hola?"], runtime)
    assert answers[0].status == "ok" and answers[0].answer == "Ahora sí."


def test_parse_and_red_line_flag_helpers() -> None:
    assert parse_interview_answer('{"answer": ""}') is None
    assert parse_interview_answer("nada") is None
    payload = parse_interview_answer('{"answer": "x", "red_line": {"index": 1}}')
    assert payload is not None and payload.red_line == RedLineClaim(1, "")
    persona = check_persona({"slug": "x", "name": "X", "archetype": "y", "red_lines": ["a", "b"]}).persona
    assert red_line_flag(persona, None) == (None, None)
    flag, warning = red_line_flag(persona, RedLineClaim(2, "porque"))
    assert flag is not None and flag.text == "b" and warning is None
    flag, warning = red_line_flag(persona, RedLineClaim(0))
    assert flag is not None and flag.index == 0 and warning


# ---------------------------------------------------------------- nothing is written


def test_an_interview_writes_nothing_and_changes_no_list(make_v2: Any, data_root: Path) -> None:
    make_v2("s")
    briefing_service.build_briefings(
        "s", FakeRuntime({"one_shot": [briefing_reply("A"), briefing_reply("B")]})
    )
    before = tree_digest(data_root)
    debates_before = debate_service.list_debates()
    status_before = workspace_status("s")

    context = svc.build_context("s", "pepe")
    runtime = FakeRuntime({PEPE_LABEL: ["listo", reply(), reply()]})
    svc.run_interview(_draft_from_store(), ["a", "b"], runtime, context, svc.limits_for(context))

    assert tree_digest(data_root) == before
    assert debate_service.list_debates() == debates_before
    assert workspace_status("s") == status_before
    assert not (data_root / "interviews").exists()


def _draft_from_store() -> dict[str, Any]:
    from src.services._common import resolve_layout

    return dict(PersonaStore(resolve_layout()).load("pepe").raw)


def test_an_unsaved_edit_reaches_the_prompt_and_the_cast_file_stays_the_same(
    real_cast: Path, data_root: Path
) -> None:
    before = (real_cast / "pepe.json").read_bytes()
    runtime = FakeRuntime({PEPE_LABEL: ["listo", reply()]})
    svc.run_interview(pepe_draft(data_root, persuasibility=2), ["a"], runtime)
    assert "Persuasibilidad 2/10" in runtime.calls[0][1]
    assert (real_cast / "pepe.json").read_bytes() == before


# ---------------------------------------------------------------- saved log


def test_save_log_writes_a_loadable_file_and_keeps_unknown_fields(real_cast: Path, data_root: Path) -> None:
    runtime = FakeRuntime({PEPE_LABEL: ["listo", reply()]})
    draft = pepe_draft(data_root)
    answers = svc.run_interview(draft, ["a"], runtime)

    path = svc.save_log(draft, answers, None, model="modelo-x")

    assert path.parent == data_root / "interviews" / "pepe" and path.suffix == ".json"
    store = InterviewStore(DataLayout(data_root))
    log = store.load("pepe", path.stem)
    assert log.persona_slug == "pepe" and log.context_used is False and log.model == "modelo-x"
    assert log.answers[0].answer == "Mi respuesta."
    assert log.persona == draft and log.persona_issues == []

    data = json.loads(path.read_text(encoding="utf-8"))
    data["campo_futuro"] = {"x": 1}
    path.write_text(json.dumps(data), encoding="utf-8")
    reloaded = store.load("pepe", path.stem)
    store.save(reloaded)
    assert json.loads(path.read_text(encoding="utf-8"))["campo_futuro"] == {"x": 1}
    assert [item.interview_id for item in store.list_logs("pepe")] == [path.stem]
    assert not (data_root / "cast" / "interviews").exists()


def test_a_path_like_slug_is_refused_when_saving_a_log(real_cast: Path, data_root: Path) -> None:
    with pytest.raises(InvalidInput):
        svc.save_log(pepe_draft(data_root, slug="../x"), [], None)
    assert not (data_root / "interviews").exists()


def test_persona_listing_ignores_the_interviews_folder(real_cast: Path, data_root: Path) -> None:
    runtime = FakeRuntime({PEPE_LABEL: ["listo", reply()]})
    draft = pepe_draft(data_root)
    svc.save_log(draft, svc.run_interview(draft, ["a"], runtime), None)
    checks, warnings = PersonaStore(DataLayout(data_root)).load_all()
    assert sorted(checks) == ["alvaro", "elena-marchetti", "marcus-vale", "pepe"] and warnings == []


# ---------------------------------------------------------------- prompts and demo


def test_build_priming_prompt_is_byte_identical_after_the_persona_block_extraction() -> None:
    persona = check_persona(
        {
            "slug": "lucia", "name": "Lucía", "archetype": "jurista", "values": ["orden", "paz"],
            "speaking_style": "pausado", "red_lines": ["no mentir", "no ceder"], "background": "x",
            "persuasibility": 4, "assertiveness": 6, "verbosity": 3, "emotionality": 2,
            "argument_style": "authority",
        }
    ).persona
    golden = (Path(__file__).parent / "golden" / "priming_prompt.txt").read_text(encoding="utf-8", newline="")
    assert prompts.build_priming_prompt(persona, "Mi opinión", "a favor", 70, "Secreto", "Brief", 420, 6) == golden


def test_the_demo_script_answers_the_interview_prompts(real_cast: Path, data_root: Path) -> None:
    runtime = demo_runtime()
    answers = svc.run_interview(pepe_draft(data_root), ["¿Qué opinas?", "¿Y ahora?"], runtime)
    assert [a.status for a in answers] == ["ok", "ok"]
    assert all(a.red_line is None and a.answer for a in answers)


def test_the_log_keeps_the_raw_draft_and_its_issues(real_cast: Path, data_root: Path) -> None:
    draft = pepe_draft(data_root, persuasibility=15)
    runtime = FakeRuntime({PEPE_LABEL: ["listo", reply()]})
    path = svc.save_log(draft, svc.run_interview(draft, ["a"], runtime), None)
    log = InterviewStore(DataLayout(data_root)).load("pepe", path.stem)
    assert log.persona["persuasibility"] == 15  # not the clamped runtime value
    assert log.persona_issues
