"""Step 3 (Briefing): per-situation overrides, building, per-agent review and re-run."""

from __future__ import annotations

import logging

from rich import box
from rich.markup import escape
from rich.table import Table

from ...domain.briefing import Briefing
from ...domain.stance import display_stance
from ...errors import AppError, InvalidInput, NotFound
from ...services import briefing as briefing_service
from ...services import overrides as override_service
from ...services import situations as situation_service
from ...services._common import resolve_layout
from ...services.briefing import BuildReport
from ...services.debates import prepare_rerun
from ...services.workspace import workspace_status
from ...storage.personas import PersonaStore
from ..friendly import ASK_THE_INSTALLER
from ..input import Cancelled
from .context import Context, guarded

logger = logging.getLogger(__name__)

STANCE_OPTIONS = [("a favor", "a favor"), ("en contra", "en contra"), ("abstencion", "abstención")]


def agent_names(slug: str) -> dict[str, str]:
    """Display names for the agents of a situation (falls back to the slug)."""
    store = PersonaStore(resolve_layout())
    names: dict[str, str] = {}
    for agent in situation_service.get(slug).agents:
        try:
            names[agent] = store.load(agent).persona.name
        except AppError:
            names[agent] = agent
    return names


def _source(briefing: Briefing, key: str) -> str:
    source = briefing.sources.get(key)
    return {"override": "fijado", "llm": "IA", "edited": "editado", "default": "por defecto"}.get(
        source.value if source else "", "-"
    )


def show_briefing(ctx: Context, briefing: Briefing, name: str) -> None:
    table = Table(title=f"Briefing de {name}", box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("Campo", no_wrap=True)
    table.add_column("Valor")
    table.add_column("Origen", no_wrap=True)
    if not briefing.ok:
        table.add_row("estado", "no pudo pensar", "", style="red")
    stance = display_stance(briefing.initial_stance) if briefing.initial_stance else "sin postura"
    confidence = "-" if briefing.initial_confidence is None else str(briefing.initial_confidence)
    table.add_row("opinión", escape(briefing.opinion or "(vacía)"), _source(briefing, "opinion"))
    table.add_row("postura", stance, _source(briefing, "stance"))
    table.add_row("confianza", confidence, _source(briefing, "confidence"))
    table.add_row("revisado", "sí" if briefing.reviewed else "no", "")
    ctx.console.print(table)


# ----------------------------------------------------------------------------- overrides


def overrides_flow(ctx: Context, slug: str) -> None:
    """Fix stance, confidence and/or opinion per agent BEFORE building (partial is fine)."""
    names = agent_names(slug)
    while True:
        overrides = override_service.get_overrides(slug)
        table = Table(title="Opiniones fijadas", box=box.SIMPLE_HEAD, title_justify="left")
        for column in ("Agente", "Postura", "Confianza", "Opinión"):
            table.add_column(column)
        for agent in situation_service.get(slug).agents:
            fixed = overrides.for_agent(agent)
            table.add_row(
                escape(names.get(agent, agent)),
                display_stance(fixed.stance) if fixed.stance else "(libre)",
                "(libre)" if fixed.confidence is None else str(fixed.confidence),
                escape(fixed.opinion[:60] + ("…" if len(fixed.opinion) > 60 else "")) if fixed.opinion else "(libre)",
            )
        ctx.console.print(table)
        ctx.say("Lo que dejes libre lo decide la IA; lo que fijes se respeta.")
        try:
            agent = ctx.prompter.choose(
                "¿De qué agente fijas algo?", [(a, names.get(a, a)) for a in situation_service.get(slug).agents]
            )
            field = ctx.prompter.choose(
                f"¿Qué fijas para {names.get(agent, agent)}?",
                [("stance", "postura"), ("confidence", "confianza"), ("opinion", "opinión (editor)"), ("clear", "quitar todo lo fijado")],
            )
        except Cancelled:
            return
        guarded(ctx, lambda: _set_override(ctx, slug, agent, field))  # noqa: B023 (runs immediately inside this loop turn)


def _set_override(ctx: Context, slug: str, agent: str, field: str) -> None:
    if field == "clear":
        if ctx.prompter.confirm(f"¿Quitar lo fijado para '{agent}'?"):
            override_service.clear_override(slug, agent)
            ctx.say("Quitado.")
        return
    if field == "stance":
        stance = ctx.prompter.choose("Postura", STANCE_OPTIONS)
        override_service.set_override(slug, agent, stance=stance)
    elif field == "confidence":
        override_service.set_override(slug, agent, confidence=ctx.prompter.ask_int("Confianza", 0, 100))
    else:
        current = override_service.get_overrides(slug).for_agent(agent).opinion or ""
        text = ctx.prompter.ask_multiline(f"Opinión fijada de '{agent}'", initial=current)
        if text is None:
            ctx.say("Texto vacío: no se cambió nada.")
            return
        override_service.set_override(slug, agent, opinion=text)
    ctx.say("Fijado. Se aplicará al generar los briefings.")


# ----------------------------------------------------------------------------- build


def report_build(ctx: Context, report: BuildReport, slug: str = "", names: dict[str, str] | None = None) -> None:
    """Say what a build produced. A failed briefing gets a plain text; the raw error goes to the log."""
    names = names or {}
    ctx.say(f"Ejecución {report.run_id}: {len(report.briefing_set.briefings)} briefing(s) guardado(s).")
    for agent, error in report.failed.items():
        logger.warning("briefing of %r failed in situation %r: %s", agent, slug, error)
        count = ctx.briefing_failures.get((slug, agent), 0) + 1
        ctx.briefing_failures[(slug, agent)] = count
        if count >= 2:
            ctx.prompter.warn(f"Sigue sin funcionar. {ASK_THE_INSTALLER}")
        else:
            ctx.prompter.warn(
                f"No pude hacer pensar a {names.get(agent, agent)}. Esto casi siempre es un problema "
                "de conexión con la IA. Pulsa Enter para intentarlo otra vez."
            )
    for agent in report.briefing_set.briefings:  # a character that now works starts counting again
        if agent not in report.failed:
            ctx.briefing_failures.pop((slug, agent), None)
    if report.failed:
        ctx.say("Puedes reintentarlo desde este mismo paso (b) o regenerar un agente al revisar.")
    if report.draft:
        ctx.prompter.warn(
            "Algunos personajes no pudieron pensar su punto de partida. Lo que salió bien está guardado."
        )
    if not report.switched:
        ctx.prompter.warn(
            "Ningún personaje pudo pensar su punto de partida. Sigue valiendo la preparación anterior."
        )


def build_flow(ctx: Context, slug: str, new_run: bool = False) -> None:
    if not ctx.require_model("build the briefings"):
        return
    status = workspace_status(slug)
    names = agent_names(slug)
    situation = situation_service.get(slug)
    agents: list[str] | None = None
    if not new_run and situation.current_run_id:
        briefing_set = briefing_service.load_current_briefings(slug)
        needing = [
            a for a in situation.agents
            if a not in briefing_set.briefings or not briefing_set.briefings[a].ok
        ]
        if needing:
            agents = needing
            ctx.say(f"Se generarán solo los que faltan o fallaron: {', '.join(needing)}.")
        elif not ctx.prompter.confirm(
            "Todos los briefings ya existen. ¿Regenerarlos todos? (se pierden las ediciones y revisiones)"
        ):
            return
    elif new_run and not ctx.prompter.confirm(
        "Re-ejecutar crea una ejecución NUEVA con los personajes actuales y rehace todos los briefings. "
        "El brief, el texto privado y lo fijado se conservan; los debates anteriores no se tocan. ¿Continuar?"
    ):
        return
    if status.step("cast").state != "hecho":
        ctx.prompter.warn("El elenco no está completo todavía: " + status.step("cast").reason_es)
        return
    try:
        with ctx.runtime() as runtime, ctx.progress(names) as progress:
            if new_run:
                report = prepare_rerun(slug, runtime, progress=progress)
            else:
                report = briefing_service.build_briefings(slug, runtime, progress=progress, agents=agents)
    except KeyboardInterrupt:
        ctx.say("Interrumpido. Los briefings ya generados quedaron guardados.")
        return
    report_build(ctx, report, slug, names)


# ----------------------------------------------------------------------------- review


def review_flow(ctx: Context, slug: str) -> None:
    """Review each agent: accept, edit opinion/stance/confidence, regenerate, or move on."""
    names = agent_names(slug)
    agents = list(situation_service.get(slug).agents)
    for agent in agents:
        while True:
            try:
                briefing = briefing_service.review_get(slug, agent)
            except NotFound as exc:
                ctx.prompter.warn(exc.message_es)
                break
            show_briefing(ctx, briefing, names.get(agent, agent))
            choice = ctx.prompter.choose(
                f"Revisar a {names.get(agent, agent)}",
                [
                    ("accept", "a) Aceptar tal cual"),
                    ("opinion", "e) Editar la opinión (editor)"),
                    ("stance", "p) Cambiar la postura"),
                    ("confidence", "c) Cambiar la confianza"),
                    ("regen", "g) Regenerar este agente"),
                    ("next", "s) Siguiente"),
                ],
            )
            if choice == "next":
                break
            result = guarded(ctx, lambda c=choice: _review_action(ctx, slug, agent, names, c))  # noqa: B023 (runs immediately inside this loop turn)
            if result == "accepted":
                break


def _review_action(ctx: Context, slug: str, agent: str, names: dict[str, str], choice: str) -> str | None:
    briefing = briefing_service.review_get(slug, agent)
    if choice == "accept":
        briefing_service.accept(slug, agent)
        ctx.say("Aceptado.")
        return "accepted"
    if choice == "opinion":
        text = ctx.prompter.ask_multiline(f"Opinión de '{agent}'", initial=briefing.opinion)
        if text is None:
            ctx.say("Texto vacío: no se cambió nada.")
            return None
        briefing_service.review_update(slug, agent, opinion=text)
    elif choice == "stance":
        briefing_service.review_update(slug, agent, stance=ctx.prompter.choose("Postura", STANCE_OPTIONS))
    elif choice == "confidence":
        briefing_service.review_update(slug, agent, confidence=ctx.prompter.ask_int("Confianza", 0, 100))
    elif choice == "regen":
        if not ctx.require_model("regenerate a briefing"):
            return None
        if briefing.reviewed and not ctx.prompter.confirm("Este briefing ya está revisado. ¿Regenerarlo y perder los cambios?"):
            return None
        with ctx.runtime() as runtime, ctx.progress(names) as progress:
            report = briefing_service.regenerate_agent(slug, agent, runtime, progress=progress)
        report_build(ctx, report, slug, names)
        return None
    ctx.say("Guardado.")
    return None


# ----------------------------------------------------------------------------- screen


def briefing_screen(ctx: Context, slug: str) -> None:
    """Menu of step 3."""
    from .relations_screen import (
        relations_screen,  # late import: that screen reuses ``agent_names`` from here
    )

    while True:
        ctx.breadcrumb(slug, "briefing")
        try:
            status = workspace_status(slug)
            step = status.step("briefing")
            ctx.say(f"Briefing: {step.state}. {step.reason_es}")
            choice = ctx.prompter.choose(
                "Paso 3 · Briefing",
                [
                    ("overrides", "o) Fijar opiniones (postura, confianza u opinión) antes de generar"),
                    ("relations", "l) Relaciones entre personajes (opcional)"),
                    ("build", "g) Generar briefings"),
                    ("review", "r) Revisar briefings"),
                    ("rerun", "n) Re-ejecutar con el elenco actual (ejecución nueva)"),
                ],
            )
        except Cancelled:
            return
        except InvalidInput as exc:
            ctx.error(exc)
            return
        actions = {
            "overrides": lambda: overrides_flow(ctx, slug),
            "relations": lambda: relations_screen(ctx, slug),
            "build": lambda: build_flow(ctx, slug),
            "review": lambda: review_flow(ctx, slug),
            "rerun": lambda: build_flow(ctx, slug, new_run=True),
        }
        guarded(ctx, actions[choice])
