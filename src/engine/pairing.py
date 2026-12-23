"""Automatic pairing by opposing stance (isolated so the weight function is a one-file change).

Always pairs. With an odd number of agents one waits; the waiter rotates so nobody waits
two rounds in a row. Everything is deterministic: the same input gives the same output.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cache

from ..domain.stance import signed_score

MAX_AGENTS = 12
REPEAT_PENALTY = 60


@dataclass(frozen=True)
class PairingAgent:
    slug: str
    stance: str
    confidence: int
    assertiveness: int = 5


@dataclass
class PairHistory:
    """What happened in earlier rounds (all counters keyed by slug)."""

    meets: dict[frozenset[str], int] = field(default_factory=dict)
    waits: dict[str, int] = field(default_factory=dict)
    opened: dict[str, int] = field(default_factory=dict)
    last_waiter: str | None = None

    def record_round(self, pairs: list[tuple[str, str]], waiting: str | None, openers: list[str]) -> None:
        for a, b in pairs:
            key = frozenset((a, b))
            self.meets[key] = self.meets.get(key, 0) + 1
        for opener in openers:
            self.opened[opener] = self.opened.get(opener, 0) + 1
        if waiting is not None:
            self.waits[waiting] = self.waits.get(waiting, 0) + 1
        self.last_waiter = waiting


@dataclass
class PairingResult:
    pairs: list[tuple[str, str]]
    waiting: str | None
    openers: list[str]
    note: str = ""


def _eligible_waiters(slugs: list[str], history: PairHistory, round_no: int) -> list[str]:
    """Candidates in rotated order; the previous round's waiter is excluded."""
    ordered = sorted(slugs)
    shift = round_no % len(ordered)
    rotated = ordered[shift:] + ordered[:shift]
    return [s for s in rotated if s != history.last_waiter] or rotated


def _weight(a: PairingAgent, b: PairingAgent, history: PairHistory) -> int:
    opposition = abs(signed_score(a.stance, a.confidence) - signed_score(b.stance, b.confidence))
    repeats = history.meets.get(frozenset((a.slug, b.slug)), 0)
    balance = 10 - abs(a.assertiveness + b.assertiveness - 10)
    return opposition - REPEAT_PENALTY * repeats + balance


def _best_matching(agents: list[PairingAgent], history: PairHistory) -> tuple[int, list[tuple[int, int]]]:
    count = len(agents)
    weights = [[_weight(agents[i], agents[j], history) for j in range(count)] for i in range(count)]

    @cache
    def solve(mask: int) -> tuple[int, tuple[tuple[int, int], ...]]:
        if mask == (1 << count) - 1:
            return 0, ()
        first = next(i for i in range(count) if not mask & (1 << i))
        best: tuple[int, tuple[tuple[int, int], ...]] | None = None
        for other in range(first + 1, count):
            if mask & (1 << other):
                continue
            sub_weight, sub_pairs = solve(mask | (1 << first) | (1 << other))
            total = sub_weight + weights[first][other]
            # Strictly greater keeps the lexicographically smallest matching among ties.
            if best is None or total > best[0]:
                best = (total, ((first, other), *sub_pairs))
        assert best is not None
        return best

    total, pairs = solve(0)
    return total, list(pairs)


def _opener(a: PairingAgent, b: PairingAgent, history: PairHistory) -> str:
    key_a = (-a.assertiveness, history.opened.get(a.slug, 0), a.slug)
    key_b = (-b.assertiveness, history.opened.get(b.slug, 0), b.slug)
    return a.slug if key_a <= key_b else b.slug


def form_pairs(agents: list[PairingAgent], history: PairHistory, round_no: int) -> PairingResult:
    """Pair ``agents`` for ``round_no`` (1-based)."""
    if len(agents) < 2:
        raise ValueError("se necesitan al menos 2 agentes para formar parejas")
    if len(agents) > MAX_AGENTS:
        raise ValueError(f"como máximo {MAX_AGENTS} agentes")

    by_slug = {a.slug: a for a in agents}
    waiting: str | None = None
    pool = sorted(agents, key=lambda a: a.slug)
    index_pairs: list[tuple[int, int]]
    if len(pool) % 2:
        # Choose the waiter jointly with the matching: the best total weight wins; ties go to
        # the agent with fewest waits, then to the rotated order (so nobody waits twice in a row).
        best: tuple[int, int, int] | None = None
        chosen_pool: list[PairingAgent] = []
        index_pairs = []
        for order, slug in enumerate(_eligible_waiters([a.slug for a in pool], history, round_no)):
            candidate = [a for a in pool if a.slug != slug]
            total, candidate_pairs = _best_matching(candidate, history)
            key = (-total, history.waits.get(slug, 0), order)
            if best is None or key < best:
                best, waiting, chosen_pool, index_pairs = key, slug, candidate, candidate_pairs
        pool = chosen_pool
    else:
        _, index_pairs = _best_matching(pool, history)

    note = ""
    if len({a.stance for a in pool}) == 1:
        note = "sin posturas opuestas"
    pairs = [(pool[i].slug, pool[j].slug) for i, j in index_pairs]
    openers = [_opener(by_slug[a], by_slug[b], history) for a, b in pairs]
    return PairingResult(pairs=pairs, waiting=waiting, openers=openers, note=note)
