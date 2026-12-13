"""Briefing use cases: build per run, review and edit, and the debate readiness check."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from ..domain._util import utc_now_iso
from ..domain.briefing import Briefing, BriefingSet, FieldSource
from ..domain.overrides import AgentOverride
from ..domain.persona import Persona
from ..domain.situation import Situation
from ..domain.stance import parse_confidence, try_normalize_stance
from ..errors import InvalidInput, LLMError, NotFound
from ..llm.parsing import extract_json_object
from ..llm.port import LLMRuntime
from ..llm.prompts import build_briefing_prompt
from ..storage.paths import DataLayout, validate_slug
from ..storage.personas import PersonaStore
from ..storage.runs import RunStore
from ..storage.situations import SituationStore
from ._common import ProgressCallback, notify, resolve_layout

logger = logging.getLogger(__name__)

NO_PRIVATE_TEXT = "(sin conocimiento privado)"


@dataclass
class BuildReport:
    """Outcome of one ``build_briefings`` call."""

    run_id: str
    briefing_set: BriefingSet
    built: list[str] = field(default_factory=list)
    from_overrides: list[str] = field(default_factory=list)  # no LLM call was needed
    failed: dict[str, str] = field(default_factory=dict)  # agent -> error
    kept: list[str] = field(default_factory=list)  # failed, but the previous good briefing stayed
    # False when a NEW run produced no usable briefing: the previous run (if any) stays current.
    switched: bool = True
    # True when a new run had some ok briefings but not all: it is kept as a draft.
    draft: bool = False
    previous_run_id: str | None = None


class _BriefingFailure(Exception):
    """One agent's briefing could not be produced (the message is shown to the user)."""


def _fixed_fields(override: AgentOverride) -> dict[str, object]:
    fixed: dict[str, object] = {}
    if override.opinion is not None:
        fixed["opinion"] = override.opinion
    if override.stance is not None:
        fixed["stance"] = override.stance
    if override.confidence is not None:
        fixed["confidence"] = override.confidence
    return fixed


def _produce(
    runtime: LLMRuntime,
    persona: Persona,
    brief: str,
    private: str,
    override: AgentOverride,
) -> tuple[Briefing, bool]:
    """Build one briefing. Returns ``(briefing, llm_used)``; raises ``_BriefingFailure``."""
    stamp = utc_now_iso()
    if override.complete:
        return (
            Briefing(
                agent=persona.slug,
                opinion=override.opinion or "",
                initial_stance=override.stance,
                initial_confidence=override.confidence,
                sources={k: FieldSource.OVERRIDE for k in ("opinion", "stance", "confidence")},
                generated_at=stamp,
            ),
            False,
        )

    prompt = build_briefing_prompt(persona, brief, private or NO_PRIVATE_TEXT, _fixed_fields(override))
    try:
        reply = runtime.one_shot(prompt)
    except LLMError as exc:
        raise _BriefingFailure(str(exc)) from exc
    payload = extract_json_object(reply)
    if payload is None:
        raise _BriefingFailure(
            f"El modelo no devolvió un JSON de briefing válido para '{persona.slug}'."
        )

    sources: dict[str, FieldSource] = {}

    def pick(key: str, fixed_value: object, parsed: object, label: str) -> object:
        if fixed_value is not None:
            sources[key] = FieldSource.OVERRIDE
            return fixed_value  # code guarantees the user's value, whatever the model said
        if parsed is None or parsed == "":
            raise _BriefingFailure(f"El briefing de '{persona.slug}' no incluye {label} válida.")
        sources[key] = FieldSource.LLM
        return parsed

    raw_opinion = payload.get("opinion")
    opinion_text = raw_opinion.strip() if isinstance(raw_opinion, str) else ""
    opinion = pick("opinion", override.opinion, opinion_text, "una opinión")
    stance = pick("stance", override.stance, try_normalize_stance(payload.get("initial_stance")), "una postura")
    confidence = pick(
        "confidence", override.confidence, parse_confidence(payload.get("initial_confidence")), "una confianza"
    )
    return (
        Briefing(
            agent=persona.slug,
            opinion=str(opinion),
            initial_stance=str(stance),
            initial_confidence=int(confidence),  # type: ignore[call-overload]
            sources=sources,
            generated_at=stamp,
        ),
        True,
    )


def _load_personas_for_run(personas: PersonaStore, agents: list[str]) -> dict[str, Persona]:
    loaded: dict[str, Persona] = {}
    missing: list[str] = []
    for agent in agents:
        try:
            loaded[agent] = personas.load(agent).persona
        except NotFound:
            missing.append(agent)
    if missing:
        raise NotFound(
            "Faltan personajes en el cast para: " + ", ".join(missing)
            + ". Créalos o genéralos antes de preparar los briefings.",
            code="persona_not_found",
            params={"agents": missing},
        )
    return loaded


def build_briefings(
    situation_slug: str,
    runtime: LLMRuntime,
    progress: ProgressCallback | None = None,
    agents: list[str] | None = None,
    new_run: bool = False,
    reason: str = "initial",
    layout: DataLayout | None = None,
) -> BuildReport:
    """Build briefings for ``agents`` (default: every agent of the situation).

    - Without a current run (or with ``new_run``) a run is created and the current global
      personas are snapshotted into it; later builds reuse that snapshot.
    - Fully overridden agents need no LLM call; partly overridden ones get a prompt listing
      the fixed fields, and code overwrites them in the result.
    - A failure is stored as ``status="failed"`` without a stance, UNLESS the agent already
      has a good briefing in this run: then the good one is kept and the failure is only
      reported.
    - ``briefings.json`` is rewritten after every agent.
    """
    layout = resolve_layout(layout)
    situations = SituationStore(layout)
    personas = PersonaStore(layout)
    runs = RunStore(layout)

    situation = situations.get(situation_slug)
    brief = situations.read_brief(situation_slug)
    if not brief:
        raise InvalidInput(f"La situación '{situation_slug}' no tiene brief. Escríbelo primero.")
    if not situation.agents:
        raise InvalidInput(f"La situación '{situation_slug}' no tiene agentes.")

    if agents is None:
        targets = list(situation.agents)
    else:
        targets = [validate_slug(a) for a in agents]
        unknown = [a for a in targets if a not in situation.agents]
        if unknown:
            raise InvalidInput(
                f"No pertenecen a la situación '{situation_slug}': {', '.join(unknown)}."
            )
    if not targets:
        raise InvalidInput("No hay agentes para los que generar briefing.")

    overrides = situations.load_overrides(situation_slug)

    run_id = situation.current_run_id
    previous_run_id = run_id
    activate_on_first_success = False
    if new_run or run_id is None:
        snapshot = _load_personas_for_run(personas, list(situation.agents))
        run = runs.create_run(
            situation_slug, snapshot, reason=reason, relations=situations.load_relations(situation_slug)
        )
        run_id = run.run_id
        # With a previous run, the new one becomes current only when EVERY agent has an ok
        # briefing (checked after the loop), so a partial or failed run never replaces a
        # complete one. Without a previous run it becomes current at the first success so the
        # failed agents can be retried inside it.
        activate_on_first_success = previous_run_id is None
        activate_when_complete = previous_run_id is not None
    else:
        activate_when_complete = False
    if not (new_run or previous_run_id is None):
        for agent in targets:
            if not runs.has_snapshot(situation_slug, run_id, agent):
                runs.snapshot_persona(situation_slug, run_id, personas.load(agent).persona)

    briefing_set = runs.load_briefings(situation_slug, run_id) or BriefingSet(run_id=run_id)
    report = BuildReport(
        run_id=run_id,
        briefing_set=briefing_set,
        switched=not (activate_on_first_success or activate_when_complete),
        previous_run_id=previous_run_id,
    )

    total = len(targets)
    for index, agent in enumerate(targets, start=1):
        notify(progress, index, total, agent, "start")
        persona = runs.load_snapshot(situation_slug, run_id, agent)
        private = situations.read_private(situation_slug, agent)
        override = overrides.for_agent(agent)
        try:
            briefing, llm_used = _produce(runtime, persona, brief, private, override)
        except _BriefingFailure as exc:
            message = str(exc)
            logger.warning("briefing failed for %s: %s", agent, message)
            report.failed[agent] = message
            previous = briefing_set.briefings.get(agent)
            if previous is not None and previous.ok:
                report.kept.append(agent)  # a failed retry must not destroy a good briefing
            else:
                briefing_set.briefings[agent] = Briefing(
                    agent=agent, status="failed", error=message, generated_at=utc_now_iso()
                )
            runs.save_briefings(situation_slug, briefing_set)
            notify(progress, index, total, agent, "failed")
            continue

        briefing_set.briefings[agent] = briefing
        (report.built if llm_used else report.from_overrides).append(agent)
        runs.save_briefings(situation_slug, briefing_set)
        if activate_on_first_success:
            situation.current_run_id = run_id
            situations.save(situation)
            activate_on_first_success = False
            report.switched = True
        notify(progress, index, total, agent, "ok" if llm_used else "override")

    if activate_when_complete:
        if all(briefing_set.briefings.get(a) is not None and briefing_set.briefings[a].ok for a in situation.agents):
            situation.current_run_id = run_id
            situations.save(situation)
            report.switched = True
        elif report.built or report.from_overrides:
            report.draft = True  # partial success: kept as a draft, the previous run stays current

    return report


def regenerate_agent(
    situation_slug: str,
    agent: str,
    runtime: LLMRuntime,
    progress: ProgressCallback | None = None,
    layout: DataLayout | None = None,
) -> BuildReport:
    """Rebuild one agent's briefing inside the current run (uses the run's snapshot)."""
    layout = resolve_layout(layout)
    situation = SituationStore(layout).get(situation_slug)
    if situation.current_run_id is None:
        raise InvalidInput("Todavía no hay briefings: genera primero los briefings de la situación.")
    return build_briefings(
        situation_slug, runtime, progress=progress, agents=[agent], new_run=False, layout=layout
    )


# -- review -------------------------------------------------------------------------


def _current_set(layout: DataLayout, situation_slug: str) -> tuple[Situation, BriefingSet]:
    situation = SituationStore(layout).get(situation_slug)
    if situation.current_run_id is None:
        raise NotFound(f"La situación '{situation_slug}' todavía no tiene briefings.")
    found = RunStore(layout).load_briefings(situation_slug, situation.current_run_id)
    if found is None:
        raise NotFound(f"La situación '{situation_slug}' todavía no tiene briefings.")
    return situation, found


def load_current_briefings(situation_slug: str, layout: DataLayout | None = None) -> BriefingSet:
    return _current_set(resolve_layout(layout), situation_slug)[1]


def review_get(situation_slug: str, agent: str, layout: DataLayout | None = None) -> Briefing:
    agent = validate_slug(agent)
    briefing = load_current_briefings(situation_slug, layout).briefings.get(agent)
    if briefing is None:
        raise NotFound(
            f"No hay briefing de '{agent}' en la situación '{situation_slug}'.",
            code="briefing_not_found",
            params={"agents": [agent]},
        )
    return briefing


def review_update(
    situation_slug: str,
    agent: str,
    opinion: str | None = None,
    stance: str | None = None,
    confidence: int | None = None,
    layout: DataLayout | None = None,
) -> Briefing:
    """Edit a briefing by hand: marks the edited fields as ``edited`` and the briefing as reviewed."""
    layout = resolve_layout(layout)
    agent = validate_slug(agent)
    if opinion is None and stance is None and confidence is None:
        raise InvalidInput("Indica qué cambiar: opinión, postura o confianza.")
    _, briefing_set = _current_set(layout, situation_slug)
    briefing = briefing_set.briefings.get(agent)
    if briefing is None:
        raise NotFound(
            f"No hay briefing de '{agent}' en la situación '{situation_slug}'.",
            code="briefing_not_found",
            params={"agents": [agent]},
        )

    updates: dict[str, object] = {}
    sources = dict(briefing.sources)
    if opinion is not None:
        if not opinion.strip():
            raise InvalidInput("La opinión no puede estar vacía.")
        updates["opinion"] = opinion.strip()
        sources["opinion"] = FieldSource.EDITED
    if stance is not None:
        token = try_normalize_stance(stance)
        if token is None:
            raise InvalidInput(
                f"Postura no válida: {stance!r}. Usa 'a favor', 'en contra' o 'abstencion'."
            )
        updates["initial_stance"] = token
        sources["stance"] = FieldSource.EDITED
    if confidence is not None:
        if isinstance(confidence, bool) or not isinstance(confidence, int) or not 0 <= confidence <= 100:
            raise InvalidInput(
                f"Confianza no válida: {confidence!r}. Debe ser un entero de 0 a 100."
            )
        updates["initial_confidence"] = confidence
        sources["confidence"] = FieldSource.EDITED

    updated = briefing.model_copy(update=updates)
    if not updated.opinion or updated.initial_stance is None or updated.initial_confidence is None:
        raise InvalidInput(
            "El briefing sigue incompleto: hace falta opinión, postura y confianza "
            "(edita los tres campos para repararlo).",
            code="briefing_incomplete",
        )
    updated.sources = sources
    updated.status = "ok"
    updated.error = ""
    updated.reviewed = True
    updated.edited_at = utc_now_iso()
    briefing_set.briefings[agent] = updated
    RunStore(layout).save_briefings(situation_slug, briefing_set)
    return updated


def accept(situation_slug: str, agent: str, layout: DataLayout | None = None) -> Briefing:
    """Mark a briefing as reviewed without changing it (a failed briefing cannot be accepted)."""
    layout = resolve_layout(layout)
    agent = validate_slug(agent)
    _, briefing_set = _current_set(layout, situation_slug)
    briefing = briefing_set.briefings.get(agent)
    if briefing is None:
        raise NotFound(
            f"No hay briefing de '{agent}' en la situación '{situation_slug}'.",
            code="briefing_not_found",
            params={"agents": [agent]},
        )
    if not briefing.ok:
        raise InvalidInput(
            f"El briefing de '{agent}' falló y no se puede aceptar. Regenéralo o edítalo.",
            code="briefing_failed",
            params={"agents": [agent]},
        )
    briefing.reviewed = True
    RunStore(layout).save_briefings(situation_slug, briefing_set)
    return briefing


# -- debate readiness ----------------------------------------------------------------


def blocking_agents(situation: Situation, briefing_set: BriefingSet | None) -> tuple[list[str], list[str]]:
    """``(failed, missing)`` agents of the situation for the given briefings."""
    failed: list[str] = []
    missing: list[str] = []
    for agent in situation.agents:
        briefing = briefing_set.briefings.get(agent) if briefing_set else None
        if briefing is None:
            missing.append(agent)
        elif not briefing.ok:
            failed.append(agent)
    return failed, missing


def require_ready_for_debate(situation_slug: str, layout: DataLayout | None = None) -> BriefingSet:
    """Return the current briefings, or raise naming the agents that block the debate."""
    layout = resolve_layout(layout)
    situation = SituationStore(layout).get(situation_slug)
    found = (
        RunStore(layout).load_briefings(situation_slug, situation.current_run_id)
        if situation.current_run_id
        else None
    )
    failed, missing = blocking_agents(situation, found)
    if found is None or failed or missing:
        parts = []
        if failed:
            parts.append("briefing fallido: " + ", ".join(failed))
        if missing:
            parts.append("sin briefing: " + ", ".join(missing))
        raise InvalidInput(
            f"No se puede iniciar el debate de '{situation_slug}' ({'; '.join(parts)}). "
            f"Ejecuta 'briefing build --situation {situation_slug}' para esos agentes.",
            code="briefings_not_ready",
            params={"agents": [*failed, *missing], "slug": situation_slug},
        )
    assert found is not None
    return found
