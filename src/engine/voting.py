"""Vote tally: plain majority of the valid votes, with quorum."""

from __future__ import annotations

import math
from collections.abc import Iterable

from ..domain.debate import Outcome, Vote

NO_ANSWER = "sin respuesta"


def tally(votes: Iterable[Vote], n_agents: int, closed: bool = False) -> Outcome:
    """Decide the outcome.

    ``cerrado`` when the moderator closed without voting. A failed vote (or a missing one)
    is ``sin respuesta``, never an abstention. Fewer than half of the agents casting a
    non-abstention vote means ``sin quorum``; exactly half is enough (rule A9).
    """
    quorum_needed = math.ceil(n_agents / 2)
    if closed:
        return Outcome(label="cerrado", quorum_needed=quorum_needed)

    ballots = list(votes)
    counts = {"a favor": 0, "en contra": 0, "abstencion": 0, NO_ANSWER: 0}
    weighted = {"a favor": 0, "en contra": 0, "abstencion": 0}
    for vote in ballots:
        if vote.status != "ok" or vote.choice is None:
            counts[NO_ANSWER] += 1
            continue
        counts[vote.choice] += 1
        weighted[vote.choice] += vote.confidence or 0
    counts[NO_ANSWER] += max(n_agents - len(ballots), 0)

    decisive = counts["a favor"] + counts["en contra"]
    if 2 * decisive < n_agents:
        label = "sin quorum"
    elif counts["a favor"] > counts["en contra"]:
        label = "a favor"
    elif counts["en contra"] > counts["a favor"]:
        label = "en contra"
    else:
        label = "empate"
    return Outcome(
        label=label,  # type: ignore[arg-type]
        counts=counts,
        weighted=weighted,
        quorum_needed=quorum_needed,
        decisive_votes=decisive,
    )
