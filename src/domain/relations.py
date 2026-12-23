"""Directed relations between the agents of a situation.

A relation is held by ``source`` about ``target`` (for example "A distrusts B"). Relations
are optional, stored per situation (``relations.json``) and snapshotted per run. Only the
holder ever sees a relation, and only about a partner it meets.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_NOTE_CHARS = 300


class RelationKind(StrEnum):
    TRUSTS = "trusts"
    DISTRUSTS = "distrusts"
    BOSS_OF = "boss_of"
    REPORTS_TO = "reports_to"
    ALLY = "ally"
    RIVAL = "rival"
    OTHER = "other"


RELATION_KIND_ES: dict[RelationKind, str] = {
    RelationKind.TRUSTS: "confía en",
    RelationKind.DISTRUSTS: "desconfía de",
    RelationKind.BOSS_OF: "es jefe de",
    RelationKind.REPORTS_TO: "depende de",
    RelationKind.ALLY: "aliado de",
    RelationKind.RIVAL: "rival de",
    RelationKind.OTHER: "otra relación",
}

# Kinds whose inverse is naturally the same kind (the UI offers to create it).
SYMMETRIC_KINDS = frozenset({RelationKind.ALLY, RelationKind.RIVAL})


def kind_label(kind: RelationKind | str) -> str:
    """The Spanish label of a kind."""
    return RELATION_KIND_ES[RelationKind(kind)]


def parse_kind(value: object) -> RelationKind | None:
    """A ``RelationKind`` from its key or Spanish label (case-insensitive); ``None`` when unknown."""
    if isinstance(value, RelationKind):
        return value
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    for kind in RelationKind:
        if text in (kind.value, RELATION_KIND_ES[kind]):
            return kind
    return None


class Relation(BaseModel):
    model_config = ConfigDict(extra="allow")

    source: str
    target: str
    kind: RelationKind
    note: str = ""
    origin: Literal["user", "llm"] = "user"
    updated_at: str = ""

    @property
    def pair(self) -> tuple[str, str]:
        return (self.source, self.target)


class RelationSet(BaseModel):
    model_config = ConfigDict(extra="allow")

    schema_version: int = 1
    relations: list[Relation] = Field(default_factory=list)

    def between(self, source: str, target: str) -> Relation | None:
        """The relation that ``source`` holds about ``target`` (at most one)."""
        return next((r for r in self.relations if r.source == source and r.target == target), None)

    def held_by(self, source: str) -> list[Relation]:
        return [r for r in self.relations if r.source == source]

    def active(self, agents: Iterable[str]) -> RelationSet:
        """A copy with only the relations whose two agents are in ``agents``."""
        members = set(agents)
        return self.model_copy(
            update={"relations": [r for r in self.relations if r.source in members and r.target in members]}
        )

    def upsert(self, relation: Relation) -> None:
        """Add ``relation``, replacing the one for the same (source, target) pair."""
        for position, current in enumerate(self.relations):
            if current.pair == relation.pair:
                self.relations[position] = relation
                return
        self.relations.append(relation)

    def remove(self, source: str, target: str) -> bool:
        before = len(self.relations)
        self.relations = [r for r in self.relations if r.pair != (source, target)]
        return len(self.relations) < before

    def __bool__(self) -> bool:  # an empty set is falsy: "no relations"
        return bool(self.relations)


def relations_hash(relations: RelationSet, agents: Iterable[str]) -> str:
    """SHA-256 of the canonical JSON of the ACTIVE relations. An empty set gives ``""``.

    Only what reaches a prompt counts (pair, kind, note), so changing ``origin`` or
    ``updated_at`` does not make a run stale.
    """
    active = relations.active(agents).relations
    if not active:
        return ""
    rows = sorted(
        ({"source": r.source, "target": r.target, "kind": r.kind.value, "note": r.note} for r in active),
        key=lambda row: (row["source"], row["target"]),
    )
    canonical = json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


__all__ = [
    "MAX_NOTE_CHARS",
    "RELATION_KIND_ES",
    "SYMMETRIC_KINDS",
    "Relation",
    "RelationKind",
    "RelationSet",
    "kind_label",
    "parse_kind",
    "relations_hash",
]
