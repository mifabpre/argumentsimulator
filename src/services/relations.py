"""Per-situation relations between agents: the user sets them, the LLM may propose some.

A relation is directed (``source`` holds it about ``target``). Relations live in
``relations.json`` of the situation and are snapshotted into each new run (see
``services.briefing.build_briefings``).
"""

from __future__ import annotations

import logging
from typing import Any

from ..domain._util import utc_now_iso
from ..domain.relations import (
    MAX_NOTE_CHARS,
    Relation,
    RelationKind,
    RelationSet,
    parse_kind,
)
from ..errors import AppError, InvalidInput, LLMError
from ..llm.parsing import extract_json_array
from ..llm.port import LLMRuntime
from ..llm.prompts import build_relations_proposal_prompt
from ..storage.paths import DataLayout, validate_slug
from ..storage.personas import PersonaStore
from ..storage.situations import SituationStore
from ._common import resolve_layout

logger = logging.getLogger(__name__)


def get_relations(situation: str, layout: DataLayout | None = None) -> RelationSet:
    """Every stored relation, including inactive ones (agents no longer in the situation)."""
    store = SituationStore(resolve_layout(layout))
    store.get(situation)
    return store.load_relations(situation)


def _check_pair(agents: list[str], situation: str, source: str, target: str) -> tuple[str, str]:
    source = validate_slug(source)
    target = validate_slug(target)
    for agent in (source, target):
        if agent not in agents:
            raise InvalidInput(f"'{agent}' no pertenece a la situación '{situation}'.")
    if source == target:
        raise InvalidInput("Una relación necesita dos personajes distintos.")
    return source, target


def _check_kind(kind: RelationKind | str) -> RelationKind:
    parsed = parse_kind(kind)
    if parsed is None:
        valid = ", ".join(k.value for k in RelationKind)
        raise InvalidInput(f"Tipo de relación no válido: {kind!r}. Usa uno de: {valid}.")
    return parsed


def _check_note(note: str) -> str:
    text = (note or "").strip()
    if len(text) > MAX_NOTE_CHARS:
        raise InvalidInput(f"La nota de la relación tiene {len(text)} caracteres; el máximo es {MAX_NOTE_CHARS}.")
    return text


def set_relation(
    situation: str,
    source: str,
    target: str,
    kind: RelationKind | str,
    note: str = "",
    origin: str = "user",
    layout: DataLayout | None = None,
) -> Relation:
    """Set the relation ``source`` holds about ``target``; an existing one for the pair is replaced."""
    store = SituationStore(resolve_layout(layout))
    current = store.get(situation)
    source, target = _check_pair(current.agents, situation, source, target)
    relation = Relation(
        source=source,
        target=target,
        kind=_check_kind(kind),
        note=_check_note(note),
        origin="llm" if origin == "llm" else "user",
        updated_at=utc_now_iso(),
    )
    relations = store.load_relations(situation)
    previous = relations.between(source, target)
    if previous is not None:  # keep unknown fields of the replaced entry
        extras = previous.model_extra or {}
        relation = relation.model_copy(update=dict(extras))
    relations.upsert(relation)
    store.save_relations(situation, relations)
    return relation


def clear_relation(situation: str, source: str, target: str, layout: DataLayout | None = None) -> bool:
    """Remove one relation. Returns ``False`` when there was none."""
    store = SituationStore(resolve_layout(layout))
    store.get(situation)
    relations = store.load_relations(situation)
    removed = relations.remove(validate_slug(source), validate_slug(target))
    if removed:
        store.save_relations(situation, relations)
    return removed


def clear_all(situation: str, layout: DataLayout | None = None) -> int:
    """Remove every ACTIVE relation. Inactive ones (removed agents) stay on disk."""
    store = SituationStore(resolve_layout(layout))
    current = store.get(situation)
    relations = store.load_relations(situation)
    active = {r.pair for r in relations.active(current.agents).relations}
    relations.relations = [r for r in relations.relations if r.pair not in active]
    if active:
        store.save_relations(situation, relations)
    return len(active)


def _parse_entry(entry: Any, agents: list[str]) -> Relation:
    """One proposed relation, or ``InvalidInput`` with the reason it is dropped."""
    if not isinstance(entry, dict):
        raise InvalidInput("la entrada no es un objeto")
    source, target = entry.get("source"), entry.get("target")
    if not isinstance(source, str) or not isinstance(target, str):
        raise InvalidInput("falta source o target")
    source, target = source.strip(), target.strip()
    for agent in (source, target):
        if agent not in agents:
            raise InvalidInput(f"'{agent}' no pertenece a la situación")
    if source == target:
        raise InvalidInput("una relación consigo mismo")
    kind = parse_kind(entry.get("kind"))
    if kind is None:
        raise InvalidInput(f"tipo desconocido {entry.get('kind')!r}")
    note = entry.get("note", "")
    note = note.strip() if isinstance(note, str) else ""
    if len(note) > MAX_NOTE_CHARS:
        raise InvalidInput(f"nota de {len(note)} caracteres (máximo {MAX_NOTE_CHARS})")
    return Relation(source=source, target=target, kind=kind, note=note, origin="llm")


def propose_relations(
    situation: str,
    runtime: LLMRuntime,
    layout: DataLayout | None = None,
) -> tuple[list[Relation], list[str]]:
    """Ask the model for relations. One ``one_shot`` call; nothing is saved.

    The prompt has the brief and the name, archetype and values of each agent, and NO private
    text. Pairs that already hold a relation set by the user are dropped (and reported), so a
    proposal never replaces a user relation. Invalid entries are dropped and reported.
    """
    layout = resolve_layout(layout)
    store = SituationStore(layout)
    current = store.get(situation)
    brief = store.read_brief(situation)
    if not brief:
        raise InvalidInput(f"La situación '{situation}' no tiene brief. Escríbelo primero.")
    if len(current.agents) < 2:
        raise InvalidInput("Hacen falta al menos 2 agentes para proponer relaciones.")
    personas_store = PersonaStore(layout)
    personas = []
    for agent in current.agents:
        try:
            personas.append(personas_store.load(agent).persona)
        except AppError as exc:
            raise InvalidInput(f"Falta el personaje '{agent}' en el elenco: {exc}") from exc

    reply = runtime.one_shot(build_relations_proposal_prompt(brief, personas))
    entries = extract_json_array(reply)
    if entries is None:
        raise LLMError("El modelo no devolvió una lista de relaciones válida.")

    existing = store.load_relations(situation)
    accepted: list[Relation] = []
    warnings: list[str] = []
    seen: set[tuple[str, str]] = set()
    for number, entry in enumerate(entries, start=1):
        try:
            relation = _parse_entry(entry, current.agents)
        except InvalidInput as exc:
            warnings.append(f"Propuesta {number} descartada: {exc}.")
            continue
        held = existing.between(relation.source, relation.target)
        if held is not None and held.origin == "user":
            warnings.append(
                f"Propuesta {number} descartada: {relation.source} → {relation.target} ya tiene una relación fijada por ti."
            )
            continue
        if relation.pair in seen:
            warnings.append(f"Propuesta {number} descartada: el par {relation.source} → {relation.target} se repite.")
            continue
        seen.add(relation.pair)
        accepted.append(relation)
    return accepted, warnings


def accept_proposals(
    situation: str,
    relations: list[Relation],
    layout: DataLayout | None = None,
) -> list[Relation]:
    """Save proposals keeping each one's origin (``llm`` unless the user edited it); never over a user relation."""
    store = SituationStore(resolve_layout(layout))
    current = store.get(situation)
    stored = store.load_relations(situation)
    saved: list[Relation] = []
    for proposal in relations:
        source, target = _check_pair(current.agents, situation, proposal.source, proposal.target)
        held = stored.between(source, target)
        if held is not None and held.origin == "user":
            continue
        relation = Relation(
            source=source,
            target=target,
            kind=_check_kind(proposal.kind),
            note=_check_note(proposal.note),
            origin="user" if proposal.origin == "user" else "llm",  # an edited proposal is the user's text
            updated_at=utc_now_iso(),
        )
        stored.upsert(relation)
        saved.append(relation)
    if saved:
        store.save_relations(situation, stored)
    return saved
