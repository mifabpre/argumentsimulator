"""Vote tally table from PLAN 3.9."""

from __future__ import annotations

import pytest

from src.domain.debate import Vote
from src.engine.voting import tally

F, C, A = "a favor", "en contra", "abstencion"


def vote(agent: str, choice: str | None, confidence: int = 50) -> Vote:
    if choice is None:
        return Vote(agent=agent, status="failed")
    return Vote(agent=agent, choice=choice, confidence=confidence)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("n", "choices", "label"),
    [
        (4, [F, F, C, A], "a favor"),
        (4, [F, C, A, A], "empate"),
        (5, [F, A, A, A, None], "sin quorum"),
        (3, [F, C, None], "empate"),
        (2, [None, None], "sin quorum"),
        (3, [C, C, F], "en contra"),
    ],
)
def test_the_outcome_labels(n: int, choices: list[str | None], label: str) -> None:
    votes = [vote(f"v{i}", choice) for i, choice in enumerate(choices)]
    assert tally(votes, n).label == label


def test_closed_means_cerrado_without_counts() -> None:
    outcome = tally([], 4, closed=True)
    assert outcome.label == "cerrado" and outcome.counts == {}


def test_a_failed_vote_is_sin_respuesta_never_an_abstention() -> None:
    outcome = tally([vote("a", F), vote("b", None), vote("c", A)], 3)
    assert outcome.counts["sin respuesta"] == 1 and outcome.counts["abstencion"] == 1


def test_missing_ballots_count_as_sin_respuesta() -> None:
    assert tally([vote("a", F)], 4).counts["sin respuesta"] == 3


def test_the_weighted_tally_sums_confidence_for_information_only() -> None:
    outcome = tally([vote("a", F, 90), vote("b", C, 20), vote("c", C, 30)], 3)
    assert outcome.label == "en contra" and outcome.weighted == {"a favor": 90, "en contra": 50, "abstencion": 0}
    assert outcome.quorum_needed == 2 and outcome.decisive_votes == 3
