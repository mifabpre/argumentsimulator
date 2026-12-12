"""Characterization tests for the model layer.

Model output is untrusted, so every model normalizes leniently instead of
rejecting the payload. These tests pin that behaviour for the stance/vote models.
Persona parameters are the exception: they are reported, never clamped silently
(see ``test_domain_persona.py``).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.domain.legacy import LegacyAgentBriefing as AgentBriefing
from src.domain.legacy import LegacyDebateRecord as DebateRecord
from src.domain.legacy import LegacyStance as Stance
from src.domain.legacy import LegacyTurn as Turn
from src.domain.legacy import LegacyVote as Vote
from src.domain.persona import Persona
from src.domain.stance import coerce_confidence, display_stance, normalize_stance

# --- normalize_stance -------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("a favor", "a favor"),
        ("favor", "a favor"),
        ("in favor", "a favor"),
        ("en contra", "en contra"),
        ("contra", "en contra"),
        ("against", "en contra"),
        ("abstencion", "abstencion"),
        ("abstention", "abstencion"),
        ("abstain", "abstencion"),
    ],
)
def test_normalize_stance_accepts_known_aliases(raw: str, expected: str) -> None:
    assert normalize_stance(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["A FAVOR", "a  favor", " A Favor ", "a\tfavor", "EN CONTRA", "Abstención"],
)
def test_normalize_stance_folds_case_accents_and_whitespace(raw: str) -> None:
    assert normalize_stance(raw) in {"a favor", "en contra", "abstencion"}
    assert normalize_stance(raw) == normalize_stance(" ".join(raw.split()).lower())


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("estoy EN CONTRA de eso", "en contra"),
        ("me declaro a favor de la propuesta", "a favor"),
        ("prefiero la abstention en este caso", "abstencion"),
    ],
)
def test_normalize_stance_matches_phrases_inside_longer_text(raw: str, expected: str) -> None:
    assert normalize_stance(raw) == expected


@pytest.mark.parametrize("raw", ["", None, "no lo se", "quizas", 42])
def test_normalize_stance_falls_back_to_abstencion(raw: object) -> None:
    assert normalize_stance(raw) == "abstencion"


def test_display_stance_only_restores_the_accent() -> None:
    assert display_stance("abstencion") == "abstención"
    assert display_stance("ABSTENCION") == "abstención"
    assert display_stance("a favor") == "a favor"
    assert display_stance("en contra") == "en contra"


# --- coerce_confidence ------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (0, 0),
        (50, 50),
        (100, 100),
        (150, 100),
        (-20, 0),
        (65.4, 65),
        (65.5, 66),
        ("72", 72),
        ("72%", 72),
        ("confidence: 88", 88),
        ("sin numero", 50),
        ("-5", 0),
    ],
)
def test_coerce_confidence_clamps_numbers_and_reads_strings(raw: object, expected: int) -> None:
    assert coerce_confidence(raw) == expected


@pytest.mark.parametrize("raw", [None, True, False])
def test_coerce_confidence_uses_the_default_for_none_and_bools(raw: object) -> None:
    assert coerce_confidence(raw) == 50
    assert coerce_confidence(raw, default=30) == 30


# --- Stance -----------------------------------------------------------------


def test_stance_defaults() -> None:
    assert Stance().model_dump() == {
        "stance": "abstencion",
        "confidence": 50,
        "argument": "",
        "reaction": "",
    }


def test_stance_normalizes_a_loose_payload() -> None:
    stance = Stance(
        stance="favor",
        confidence="88",
        argument=["primera linea", None, "segunda linea"],
        reaction=None,
    )

    assert stance.stance == "a favor"
    assert stance.confidence == 88
    assert stance.argument == "primera linea\nsegunda linea"
    assert stance.reaction == ""


def test_stance_turns_an_unknown_vocabulary_into_abstencion() -> None:
    assert Stance(stance="rotundamente en desacuerdo").stance == "abstencion"


# --- AgentBriefing ----------------------------------------------------------


def test_agent_briefing_defaults_when_the_payload_is_missing_keys() -> None:
    briefing = AgentBriefing(persona=Persona(slug="s", name="N", archetype="A"))

    assert briefing.opinion == ""
    assert briefing.private_knowledge == ""
    assert briefing.initial_stance == "abstencion"
    assert briefing.initial_confidence == 50


def test_agent_briefing_normalizes_a_model_payload() -> None:
    briefing = AgentBriefing(
        persona={"slug": "s", "name": "N", "archetype": "A"},
        opinion="  una opinion  ",
        initial_stance="FAVOR",
        initial_confidence="90",
    )

    assert isinstance(briefing.persona, Persona)
    assert briefing.persona.persuasibility == 5
    assert briefing.opinion == "una opinion"
    assert briefing.initial_stance == "a favor"
    assert briefing.initial_confidence == 90


# --- Turn, Vote, DebateRecord ----------------------------------------------


def test_turn_defaults_and_nested_stance() -> None:
    turn = Turn(speaker="elena", stance={"stance": "favor"})

    assert turn.round == 1
    assert turn.speaker == "elena"
    assert turn.stance.stance == "a favor"
    assert turn.stance.confidence == 50


def test_vote_normalizes_choice_and_note() -> None:
    vote = Vote(agent="elena", choice="EN CONTRA", note="  porque si  ")

    assert vote.choice == "en contra"
    assert vote.note == "porque si"


def test_vote_defaults_when_the_payload_is_empty() -> None:
    vote = Vote(agent="elena")

    assert vote.choice == "abstencion"
    assert vote.note == ""


def test_debate_record_defaults_when_only_the_situation_is_known() -> None:
    record = DebateRecord(situation_name="carrera")

    assert record.situation_name == "carrera"
    assert record.cast_slugs == []
    assert record.brief == ""
    assert record.turns == []
    assert record.votes == []
    assert record.outcome == "sin consenso"
    assert record.saved_at == ""
    assert record.transcript_md == ""


def test_debate_record_accepts_a_loose_payload() -> None:
    record = DebateRecord(
        situation_name="carrera",
        cast_slugs=["elena", "marcus"],
        turns=[{"speaker": "elena", "stance": {"stance": "favor", "confidence": "70"}}],
        votes=[{"agent": "elena", "choice": "a favor"}],
    )

    assert record.cast_slugs == ["elena", "marcus"]
    assert record.turns[0].stance.confidence == 70
    assert record.votes[0].choice == "a favor"


# --- Persona ----------------------------------------------------------------


def test_persona_defaults(persona_payload) -> None:
    persona = Persona.model_validate(persona_payload())

    assert persona.values == []
    assert persona.persuasibility == 5
    assert persona.speaking_style == ""
    assert persona.red_lines == []
    assert persona.background == ""


def test_persona_requires_slug_name_and_archetype() -> None:
    with pytest.raises(ValidationError) as error:
        Persona(slug="solo-slug")

    missing = {item["loc"][0] for item in error.value.errors()}
    assert missing == {"name", "archetype"}


def test_persona_cleans_text_and_splits_list_fields(persona_payload) -> None:
    persona = Persona.model_validate(
        persona_payload(
            slug="  Elena  ",
            values="honestidad; pragmatismo\n\nresultados",
            red_lines="mentir; atacar a un ausente",
            background=None,
        )
    )

    assert persona.slug == "Elena"
    assert persona.values == ["honestidad", "pragmatismo", "resultados"]
    assert persona.red_lines == ["mentir", "atacar a un ausente"]
    assert persona.background == ""


def test_the_model_rejects_an_out_of_range_persuasibility_instead_of_clamping(
    persona_payload,
) -> None:
    """The silent clamp is gone: bad values are reported by ``check_persona`` (see
    ``test_domain_persona.py``) and rejected loudly by the bare model."""
    with pytest.raises(ValidationError):
        Persona.model_validate(persona_payload(persuasibility=99))


def test_out_of_range_persuasibility_is_reported(persona_payload) -> None:
    from src.domain.persona import check_persona

    check = check_persona(persona_payload(persuasibility=99))

    assert [issue.field for issue in check.issues] == ["persuasibility"]
    assert "persuasibilidad" in check.issues[0].message_es
    assert check.issues[0].raw_value == 99 and check.issues[0].applied_value == 10
    assert check.persona.persuasibility == 10 and not check.persona.params_reviewed
