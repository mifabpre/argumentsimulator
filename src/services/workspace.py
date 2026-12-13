"""Workspace status: the five steps of a situation and ONE suggested next action."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from ..domain.briefing import BriefingSet, Run
from ..domain.persona import persona_hash
from ..domain.relations import RelationSet, relations_hash
from ..domain.situation import Situation
from ..domain.template import GAP_MARKER
from ..errors import InvalidInput, NotFound
from ..storage.debates import DebateStore
from ..storage.paths import DataLayout
from ..storage.personas import PersonaStore
from ..storage.runs import RunStore
from ..storage.situations import SituationStore
from ._common import resolve_layout
from .briefing import blocking_agents

# A record still 'running' on disk means the process died, so it counts as interrupted too.
_UNFINISHED = ("interrupted", "failed", "running", "paused", "voting")
INTERRUPTED_HINT = "Hay un debate interrumpido: ver o re-ejecutar."
RELATIONS_STALE_HINT = "Las relaciones cambiaron desde la instantánea de la ejecución; re-ejecuta para aplicarlas."

StepState = Literal["hecho", "pendiente", "bloqueado"]

STEP_LABELS: tuple[tuple[str, str], ...] = (
    ("situacion", "Situación"),
    ("cast", "Elenco"),
    ("briefing", "Briefing"),
    ("debate", "Debate"),
    ("resultado", "Resultado"),
)


@dataclass(frozen=True)
class Action:
    key: str
    label_es: str
    command_hint: str


@dataclass
class StepStatus:
    key: str
    label_es: str
    state: StepState
    reason_es: str = ""
    details: list[str] = field(default_factory=list)
    action: Action | None = None


@dataclass
class WorkspaceStatus:
    situation: Situation
    steps: list[StepStatus]
    next_action: Action
    stale_agents: list[str] = field(default_factory=list)
    relations_stale: bool = False

    def step(self, key: str) -> StepStatus:
        return next(step for step in self.steps if step.key == key)

    @property
    def done_count(self) -> int:
        return sum(1 for step in self.steps if step.state == "hecho")


def _is_demo(record) -> bool:
    return bool(getattr(record, "demo", False)) or record.model == "demo"


def _join(names: list[str]) -> str:
    return ", ".join(names)


def workspace_status(slug: str, layout: DataLayout | None = None) -> WorkspaceStatus:
    layout = resolve_layout(layout)
    situations = SituationStore(layout)
    situation = situations.get(slug)
    slug = situation.slug
    agents = list(situation.agents)
    cmd = "python main.py"

    # -- 1. Situación ----------------------------------------------------------------
    brief = situations.read_brief(slug)
    no_private = [a for a in agents if not situations.read_private(slug, a)]
    problems: list[str] = []
    s1_action: Action | None = None
    if not brief:
        problems.append("falta el brief")
        s1_action = Action("write_brief", "Escribir el brief de la situación", f"{cmd} situation edit --name {slug}")
    # Only a situation that started from a template has gaps to fill (R-TPL-7).
    if brief and situation.template and GAP_MARKER in brief:
        problems.append("el brief aún tiene huecos de la plantilla ([[...]])")
        s1_action = s1_action or Action(
            "write_brief", "Rellenar los huecos [[...]] del brief", f"{cmd} situation edit --name {slug}"
        )
    if len(agents) < 2:
        problems.append(f"hacen falta al menos 2 agentes (hay {len(agents)})")
        s1_action = s1_action or Action(
            "add_agents", "Añadir agentes a la situación (mínimo 2)",
            f"{cmd} situation add-agent --name {slug} --agent <slug>",
        )
    if no_private:
        problems.append(f"sin conocimiento privado: {_join(no_private)}")
        s1_action = s1_action or Action(
            "write_private",
            f"Escribir el conocimiento privado de {no_private[0]}",
            f"{cmd} situation private edit --situation {slug} --agent {no_private[0]}",
        )
    situacion = StepStatus(
        "situacion", "Situación", "pendiente" if problems else "hecho",
        "; ".join(problems).capitalize() if problems else "Brief, agentes y conocimiento privado listos.",
        action=s1_action,
    )

    # -- 2. Cast ----------------------------------------------------------------------
    personas = PersonaStore(layout)
    runs = RunStore(layout)
    loaded = {}
    missing_personas: list[str] = []
    for agent in agents:
        try:
            loaded[agent] = personas.load(agent).persona
        except (NotFound, InvalidInput):
            missing_personas.append(agent)

    run: Run | None = None
    if situation.current_run_id:
        try:
            run = runs.load_run(slug, situation.current_run_id)
        except (NotFound, InvalidInput):
            run = None
    stale = [
        a for a, persona in loaded.items()
        if run is not None and a in run.persona_hashes and run.persona_hashes[a] != persona_hash(persona)
    ]

    # Relations are snapshotted per run like personas; overrides are not (they never make a run stale).
    relations_stale = False
    if run is not None:
        try:
            current_relations = situations.load_relations(slug)
        except InvalidInput:
            current_relations = RelationSet()  # a damaged file must not break the workspace view
        relations_stale = run.relations_hash != relations_hash(current_relations, agents)

    if not agents:
        cast = StepStatus("cast", "Elenco", "bloqueado", "Primero define los agentes de la situación.")
    elif missing_personas:
        cast = StepStatus(
            "cast", "Elenco", "pendiente", f"Faltan personajes en el elenco: {_join(missing_personas)}.",
            action=Action(
                "create_personas",
                f"Crear o generar los personajes que faltan: {_join(missing_personas)}",
                f"{cmd} cast propose   (o: cast generate --count N)",
            ),
        )
    else:
        cast = StepStatus("cast", "Elenco", "hecho", "Todos los agentes tienen personaje.")
    unreviewed_params = [a for a, p in loaded.items() if not p.params_reviewed]
    if unreviewed_params:
        cast.details.append(f"Parámetros sin revisar: {_join(unreviewed_params)} (usa 'cast review').")
    if stale:
        cast.details.append(
            f"Cambiaron desde la instantánea de la ejecución: {_join(stale)}; re-ejecuta para aplicarlo."
        )

    # -- 3. Briefing ---------------------------------------------------------------------
    briefing_set: BriefingSet | None = None
    if run is not None:
        try:
            briefing_set = runs.load_briefings(slug, run.run_id)
        except InvalidInput:
            briefing_set = None
    failed, missing_b = blocking_agents(situation, briefing_set)
    if run is None:
        failed, missing_b = [], list(agents)
    not_in_snapshot = [a for a in agents if run is not None and a not in run.persona_hashes]
    removed = [a for a in (run.persona_hashes if run is not None else {}) if a not in agents]
    unreviewed = [
        a for a in agents
        if briefing_set and a in briefing_set.briefings
        and briefing_set.briefings[a].ok and not briefing_set.briefings[a].reviewed
    ]

    if cast.state != "hecho":
        briefing = StepStatus("briefing", "Briefing", "bloqueado", "Primero completa el elenco.")
    elif run is None or briefing_set is None:
        briefing = StepStatus(
            "briefing", "Briefing", "pendiente", "Todavía no hay briefings.",
            action=Action("build_briefings", "Generar los briefings", f"{cmd} briefing build --situation {slug}"),
        )
    else:
        reasons: list[str] = []
        action: Action | None = None
        if failed:
            reasons.append(f"{len(failed)} fallido(s): {_join(failed)}")
            action = Action(
                "retry_briefings", f"Regenerar los briefings fallidos: {_join(failed)}",
                f"{cmd} briefing build --situation {slug} --agents {','.join(failed)}",
            )
        if missing_b:
            if not_in_snapshot:
                reasons.append(f"el elenco cambió; re-ejecuta (nuevos: {_join(not_in_snapshot)})")
                action = action or Action(
                    "rerun", "Re-ejecutar con el elenco actual", f"{cmd} briefing build --situation {slug} --new-run"
                )
            else:
                reasons.append(f"sin briefing: {_join(missing_b)}")
                action = action or Action(
                    "build_missing", f"Generar los briefings que faltan: {_join(missing_b)}",
                    f"{cmd} briefing build --situation {slug} --agents {','.join(missing_b)}",
                )
        if removed:
            reasons.append(f"el elenco cambió; re-ejecuta (retirados: {_join(removed)})")
            action = action or Action(
                "rerun", "Re-ejecutar con el elenco actual", f"{cmd} briefing build --situation {slug} --new-run"
            )
        if unreviewed:
            if stale and not action:
                # Stale snapshot AND unreviewed: reviewing now would be thrown away by the re-run.
                reasons.append(f"{len(unreviewed)} sin revisar (revísalos después de re-ejecutar)")
                action = Action(
                    "rerun", "Re-ejecutar con el elenco actual (cambiaron: " + _join(stale) + ")",
                    f"{cmd} briefing build --situation {slug} --new-run",
                )
            else:
                reasons.append(f"{len(unreviewed)} sin revisar")
            action = action or Action(
                "review_briefings", f"Revisar {len(unreviewed)} briefings",
                f"{cmd} briefing review --situation {slug}",
            )
        briefing = StepStatus(
            "briefing", "Briefing", "pendiente" if reasons else "hecho",
            "; ".join(reasons).capitalize() if reasons else "Todos los briefings están revisados.",
            action=action,
        )
        if stale:
            briefing.details.append(
                f"Cambiaron desde la instantánea de la ejecución: {_join(stale)}; re-ejecuta para aplicarlo."
            )
        if relations_stale:
            briefing.details.append(RELATIONS_STALE_HINT)

    # -- 4. Debate and 5. Resultado ---------------------------------------------------------
    finished = None
    interrupted: list = []
    if run is not None:
        records = [
            r for r in DebateStore(layout).list_records(slug)
            if r.run_id == run.run_id and r.status in ("completed", "closed")
        ]
        finished = records[-1] if records else None
        interrupted = [
            r for r in DebateStore(layout).list_records(slug)
            if r.run_id == run.run_id and r.status in _UNFINISHED
        ]

    if run is None or failed or missing_b or removed:
        why = "Hay briefings fallidos o sin generar." if run is not None else "Todavía no hay briefings."
        if run is not None and removed and not (failed or missing_b):
            why = "El elenco cambió desde la ejecución actual; re-ejecuta."
        debate = StepStatus("debate", "Debate", "bloqueado", why)
    elif finished is not None:
        debate = StepStatus(
            "debate", "Debate", "hecho",
            f"Debate '{finished.debate_id}' terminado." + (" (DEMO)" if _is_demo(finished) else ""),
        )
    else:
        debate = StepStatus(
            "debate", "Debate", "pendiente", "Listo para iniciar.",
            action=Action("start_debate", "Iniciar el debate", f"{cmd} debate --situation {slug}"),
        )
        if unreviewed:
            debate.details.append(f"{len(unreviewed)} briefing(s) sin revisar; se pedirá confirmación.")
        if interrupted:
            debate.details.append(INTERRUPTED_HINT)

    view = Action("view_result", "Ver el resultado", f"{cmd} transcript show --situation {slug}")
    if finished is None:
        resultado = StepStatus(
            "resultado", "Resultado", "bloqueado",
            "Todavía no hay un debate terminado." + (f" {INTERRUPTED_HINT}" if interrupted else ""),
        )
    elif finished.outcome is not None and finished.outcome.label is not None:
        resultado = StepStatus("resultado", "Resultado", "hecho", f"Resultado: {finished.outcome.label}." + (" (DEMO)" if _is_demo(finished) else ""), action=view)
    else:
        resultado = StepStatus("resultado", "Resultado", "pendiente", "El debate no tiene resultado.", action=view)

    steps = [situacion, cast, briefing, debate, resultado]
    pending = next((step for step in steps if step.state != "hecho"), None)
    if pending is not None and pending.action is not None:
        next_action = pending.action
    elif pending is not None:  # defensive: a non-done step should always carry an action
        next_action = Action("fix", f"Resolver el paso '{pending.label_es}'", f"{cmd} situation status --name {slug}")
    elif stale or relations_stale:
        next_action = Action(
            "rerun",
            "Re-ejecutar con los personajes actuales" if stale else "Re-ejecutar para aplicar las relaciones",
            f"{cmd} briefing build --situation {slug} --new-run",
        )
    else:
        next_action = view
    return WorkspaceStatus(
        situation=situation, steps=steps, next_action=next_action, stale_agents=stale, relations_stale=relations_stale
    )
