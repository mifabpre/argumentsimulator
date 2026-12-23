"""Situation use cases: create, edit brief/private text, manage agents."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..domain._util import utc_now_iso
from ..domain.debate import DebateConfig
from ..domain.situation import Situation
from ..errors import AppError, Conflict, InvalidInput
from ..storage.paths import DataLayout, slug_from_input
from ..storage.situations import SituationStore
from ._common import MAX_AGENTS, resolve_layout


@dataclass
class SituationView:
    situation: Situation
    brief: str
    private: dict[str, str] = field(default_factory=dict)


def _clean_agents(agents: list[str]) -> list[str]:
    cleaned: list[str] = []
    for raw in agents:
        slug = slug_from_input(raw)
        if slug not in cleaned:
            cleaned.append(slug)
    if len(cleaned) > MAX_AGENTS:
        raise InvalidInput(f"Una situación admite como máximo {MAX_AGENTS} agentes.")
    return cleaned


def situation_exists(title: str, layout: DataLayout | None = None) -> bool:
    """True when a situation (or a non-empty folder) already uses the slug of ``title``."""
    layout = resolve_layout(layout)
    slug = slug_from_input(title)
    folder = layout.situation_dir(slug)
    return folder.is_dir() and any(folder.iterdir())


def create(
    title: str,
    agents: list[str],
    brief: str | None = None,
    overwrite: bool = False,
    layout: DataLayout | None = None,
    debate_defaults: DebateConfig | None = None,
    template: str | None = None,
    allow_empty: bool = False,
) -> Situation:
    """Create a situation and write ``situation.json`` immediately (save as you go).

    An existing situation is a ``Conflict`` unless ``overwrite`` is set; overwriting keeps
    its runs, ``current_run_id``, creation date and debate defaults (unless ``debate_defaults``
    is given). ``template`` records the template slug; both are set by situation templates.
    ``allow_empty`` lets the TUI save a topic on its name, before any character is chosen
    (a debate still needs at least 2 characters).
    """
    layout = resolve_layout(layout)
    store = SituationStore(layout)
    slug = slug_from_input(title)
    clean_agents = _clean_agents(agents)
    if not clean_agents and not allow_empty:
        raise InvalidInput("Indica al menos un agente para la situación.")

    if situation_exists(title, layout) and not overwrite:
        raise Conflict(f"La situación '{slug}' ya existe.")

    if store.exists(slug):
        situation = store.get(slug)
        situation.title = title.strip() or situation.title
        situation.agents = clean_agents
    else:
        situation = Situation(slug=slug, title=title.strip(), agents=clean_agents)
    if debate_defaults is not None:
        situation.debate_defaults = debate_defaults.model_copy(deep=True)
    if template is not None:
        situation.template = template
    store.save(situation)
    if brief is not None and brief.strip():
        store.write_brief(slug, brief)
    return situation


def get(slug: str, layout: DataLayout | None = None) -> Situation:
    return SituationStore(resolve_layout(layout)).get(slug)


def list_situations(layout: DataLayout | None = None) -> list[Situation]:
    store = SituationStore(resolve_layout(layout))
    return [store.get(slug) for slug in store.list_slugs()]


def list_readable_situations(layout: DataLayout | None = None) -> tuple[list[Situation], list[str]]:
    """Every readable situation, plus the slugs of the folders that could not be read (additive: never raises)."""
    store = SituationStore(resolve_layout(layout))
    found: list[Situation] = []
    unreadable: list[str] = []
    for slug in store.list_slugs():
        try:
            found.append(store.get(slug))
        except AppError:
            unreadable.append(slug)
    return found, unreadable


def show(slug: str, layout: DataLayout | None = None) -> SituationView:
    store = SituationStore(resolve_layout(layout))
    situation = store.get(slug)
    private = {agent: store.read_private(slug, agent) for agent in store.private_agents(slug)}
    return SituationView(situation=situation, brief=store.read_brief(slug), private=private)


def set_brief(slug: str, text: str, layout: DataLayout | None = None) -> None:
    if not text or not text.strip():
        raise InvalidInput("El brief no puede estar vacío.")
    store = SituationStore(resolve_layout(layout))
    store.get(slug)
    store.write_brief(slug, text)


def set_private(slug: str, agent: str, text: str, layout: DataLayout | None = None) -> None:
    store = SituationStore(resolve_layout(layout))
    situation = store.get(slug)
    agent = slug_from_input(agent)
    if agent not in situation.agents:
        raise InvalidInput(
            f"'{agent}' no pertenece a la situación '{slug}'. Añádelo primero con 'add-agent'."
        )
    store.write_private(slug, agent, text)


def get_private(slug: str, agent: str, layout: DataLayout | None = None) -> str:
    return SituationStore(resolve_layout(layout)).read_private(slug, slug_from_input(agent))


def add_agent(slug: str, agent: str, layout: DataLayout | None = None) -> Situation:
    """Add an agent. After a run exists the workspace marks Briefing as pending (re-run)."""
    store = SituationStore(resolve_layout(layout))
    situation = store.get(slug)
    agent = slug_from_input(agent)
    if agent in situation.agents:
        return situation
    if len(situation.agents) >= MAX_AGENTS:
        raise InvalidInput(f"Una situación admite como máximo {MAX_AGENTS} agentes.")
    situation.agents.append(agent)
    store.save(situation)
    return situation


def remove_agent(slug: str, agent: str, layout: DataLayout | None = None) -> Situation:
    """Remove an agent from the situation.

    Its private text, its override and the run data stay on disk (re-adding the agent
    restores them). After a run exists the workspace marks Briefing as stale (re-run).
    """
    store = SituationStore(resolve_layout(layout))
    situation = store.get(slug)
    agent = slug_from_input(agent)
    if agent not in situation.agents:
        raise InvalidInput(f"'{agent}' no pertenece a la situación '{slug}'.")
    situation.agents.remove(agent)
    store.save(situation)
    return situation


def duplicate(
    source_slug: str,
    new_title: str,
    brief: str | None = None,
    layout: DataLayout | None = None,
) -> Situation:
    """Copy a situation under a new title (no LLM, no runs, no debates).

    Keeps agents, debate defaults, extra fields, the brief (or ``brief`` when given),
    ``private/*.md``, ``overrides.json`` and ``relations.json``. The copy has no current run
    and records ``duplicated_from``. A legacy source (no ``situation.json``) is ``NotFound``
    with the migrate hint; an existing target slug is a ``Conflict``. The source never changes.
    """
    layout = resolve_layout(layout)
    store = SituationStore(layout)
    source = store.get(source_slug)  # NotFound (+ migrate hint) for a legacy or missing source
    target_slug = slug_from_input(new_title)
    title = new_title.strip()
    if brief is not None and not brief.strip():
        raise InvalidInput("El brief no puede estar vacío.")
    if situation_exists(new_title, layout):
        raise Conflict(f"La situación '{target_slug}' ya existe.")
    now = utc_now_iso()
    copy = source.model_copy(
        deep=True,
        update={
            "slug": target_slug,
            "title": title,
            "created_at": now,
            "updated_at": now,
            "current_run_id": None,
            "migrated_from": None,
            "duplicated_from": source.slug,
        },
    )
    store.copy_situation(source.slug, target_slug, copy, brief)
    return copy
