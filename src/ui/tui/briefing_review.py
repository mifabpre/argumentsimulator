"""Step 3 (Preparación): what each character thinks at the start. Decisions, building, review and re-run."""

from __future__ import annotations

import logging

from rich import box
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from ...domain.briefing import Briefing
from ...errors import InvalidInput, NotFound
from ...services import briefing as briefing_service
from ...services import overrides as override_service
from ...services import situations as situation_service
from ...services.briefing import BuildReport
from ...services.debates import prepare_rerun
from ...services.workspace import workspace_status
from .. import console as ui_console
from .. import texts
from ..friendly import ASK_THE_INSTALLER
from ..input import Cancelled
from .context import Context, guarded, went_back
from .guided import GuidedOption, guided_choice
from .names import agent_names, named, style_of

logger = logging.getLogger(__name__)

STANCE_OPTIONS = [("a favor", "a favor"), ("en contra", "en contra"), ("abstencion", "no se decide")]
STANCE_QUESTION = "Si está a favor, en contra o no se decide"
CONFIDENCE_QUESTION = "Cuánta seguridad tiene (0 = ninguna, 100 = total)"

_SOURCE_WORDS = {"override": "tú", "edited": "lo cambiaste tú", "llm": "la IA"}
_FIELD_WORDS = (("opinion", "opina"), ("stance", "postura"), ("confidence", "seguridad"))


def _decided_by(briefing: Briefing) -> str:
    """Who set the values. One word when all fields agree, else each field is named."""
    words = {
        key: _SOURCE_WORDS.get(source.value, "valor inicial")
        for key, source in briefing.sources.items()
        if key in dict(_FIELD_WORDS)
    }
    if not words:
        return "valor inicial"
    if len(set(words.values())) == 1:
        return next(iter(words.values()))
    return ", ".join(f"{words[key]} ({label})" for key, label in _FIELD_WORDS if key in words)


def show_briefing(ctx: Context, briefing: Briefing, name: str, style: str = "") -> None:
    """What one character thinks, in four plain lines. ``style`` is the colour of the character's name."""
    before, _, after = texts.REVIEW_TITLE.partition("{name}")
    title = Text()
    title.append(before, style="title")
    title.append(name, style="title")
    if style:
        title.stylize(style, len(before), len(before) + len(name))
    title.append(after, style="title")
    ctx.console.print(title)
    if not briefing.ok:
        ui_console.warn(ctx.console, "No pudo pensar su punto de partida.")
    stance = texts.stance_phrase(briefing.initial_stance) if briefing.initial_stance else "sin postura"
    ctx.say(texts.REVIEW_OPINION.format(text=briefing.opinion or "(vacío)"))
    ctx.say(texts.REVIEW_STANCE.format(stance=stance, confidence=texts.confidence_phrase(briefing.initial_confidence)))
    ctx.say(texts.REVIEW_DECIDED_BY.format(who=_decided_by(briefing)))
    ctx.say("Ya lo miraste." if briefing.reviewed else "Todavía no lo miraste.")


# ----------------------------------------------------------------------------- decisions (overrides)


def overrides_flow(ctx: Context, slug: str) -> None:
    """Decide stance, confidence and/or opinion per character BEFORE building (partial is fine)."""
    names = agent_names(slug)
    while True:
        overrides = override_service.get_overrides(slug)
        table = Table(title="Lo que decidiste tú", box=box.SIMPLE_HEAD, title_justify="left")
        for column in ("Personaje", "Está", "Seguridad", "Qué opina"):
            table.add_column(column)
        for agent in situation_service.get(slug).agents:
            fixed = overrides.for_agent(agent)
            free = "(lo decide la IA)"
            table.add_row(
                escape(names.get(agent, agent)),
                texts.stance_phrase(fixed.stance) if fixed.stance else free,
                free if fixed.confidence is None else texts.confidence_phrase(fixed.confidence),
                escape(fixed.opinion[:60] + ("…" if len(fixed.opinion) > 60 else "")) if fixed.opinion else free,
            )
        ctx.console.print(table)
        try:
            agent = ctx.prompter.choose(
                "¿Sobre qué personaje decides?", [(a, named(slug, a, names.get(a, a))) for a in situation_service.get(slug).agents]
            )
            name = names.get(agent, agent)
            ctx.say(f"Decide tú lo que piensa {name}. Lo que no decidas, lo decide la IA.")
            field = ctx.prompter.choose(
                f"¿Qué decides sobre {name}?",
                [
                    ("stance", "1) Si está a favor, en contra o no se decide"),
                    ("confidence", "2) Cuánta seguridad tiene (0 = ninguna, 100 = total)"),
                    ("opinion", "3) Qué opina, con sus palabras"),
                    ("clear", "4) Quitar lo que decidí"),
                ],
            )
        except Cancelled:
            return
        guarded(ctx, lambda: _set_override(ctx, slug, agent, field, names))  # noqa: B023 (runs immediately inside this loop turn)


def _set_override(ctx: Context, slug: str, agent: str, field: str, names: dict[str, str]) -> None:
    name = names.get(agent, agent)
    if field == "clear":
        if ctx.prompter.confirm(f"¿Quitar lo que decidiste sobre {name}?"):
            override_service.clear_override(slug, agent)
            ctx.say("Quitado.")
        return
    if field == "stance":
        stance = ctx.prompter.choose(STANCE_QUESTION, STANCE_OPTIONS)
        override_service.set_override(slug, agent, stance=stance)
    elif field == "confidence":
        override_service.set_override(slug, agent, confidence=ctx.prompter.ask_int(CONFIDENCE_QUESTION, 0, 100))
    else:
        current = override_service.get_overrides(slug).for_agent(agent).opinion or ""
        text = ctx.prompter.ask_multiline(f"Qué opina {name}", initial=current)
        if text is None:
            ctx.say("No escribiste nada. No se cambió nada.")
            return
        override_service.set_override(slug, agent, opinion=text)
    ctx.say("Listo. Se respetará cuando la IA prepare a los personajes.")


# ----------------------------------------------------------------------------- build


def report_build(ctx: Context, report: BuildReport, slug: str = "", names: dict[str, str] | None = None) -> None:
    """Say what a build produced. A failed one gets a plain text; the raw error goes to the log.

    Each failure text has three parts: what happened, what is saved, what to do next (G54).
    """
    names = names or {}
    ctx.say(f"Listo: se guardó lo que piensa cada personaje al empezar ({len(report.briefing_set.briefings)}).")
    for agent, error in report.failed.items():
        logger.warning("briefing of %r failed in situation %r: %s", agent, slug, error)
        count = ctx.briefing_failures.get((slug, agent), 0) + 1
        ctx.briefing_failures[(slug, agent)] = count
        if count >= 2:
            ctx.prompter.warn(f"Sigue sin funcionar. {ASK_THE_INSTALLER}")
        else:
            ctx.prompter.warn(
                f"No pude hacer pensar a {names.get(agent, agent)}. Esto casi siempre es un problema "
                "de conexión con la IA. Lo que ya estaba hecho está guardado. Pulsa Enter para intentarlo otra vez."
            )
    for agent in report.briefing_set.briefings:  # a character that now works starts counting again
        if agent not in report.failed:
            ctx.briefing_failures.pop((slug, agent), None)
    if report.failed:
        ctx.say("Puedes intentarlo otra vez desde esta pantalla.")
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
            ctx.say(f"Voy a preparar solo a los que faltan o fallaron: {', '.join(names.get(a, a) for a in needing)}.")
        elif not ctx.prompter.confirm(
            "Todos los personajes ya están preparados. ¿Quieres prepararlos otra vez? Se pierde lo que cambiaste a mano."
        ):
            return
    elif new_run and not ctx.prompter.confirm(texts.RERUN_QUESTION):
        return
    if status.step("cast").state != "hecho":
        ctx.prompter.warn("Todavía faltan personajes: " + texts.step_reason(status.step("cast"), names))
        return
    try:
        with ctx.runtime() as runtime, ctx.progress(names) as progress:
            if new_run:
                report = prepare_rerun(slug, runtime, progress=progress)
            else:
                report = briefing_service.build_briefings(slug, runtime, progress=progress, agents=agents)
    except KeyboardInterrupt:
        ctx.say(texts.JOB_INTERRUPTED)
        return
    report_build(ctx, report, slug, names)


# ----------------------------------------------------------------------------- review


def review_flow(ctx: Context, slug: str) -> None:
    """Look at each character: accept, change what they think, think again, or move on."""
    names = agent_names(slug)
    agents = list(situation_service.get(slug).agents)
    for agent in agents:
        while True:
            try:
                briefing = briefing_service.review_get(slug, agent)
            except NotFound:
                ctx.prompter.warn("Todavía no se preparó a este personaje.")
                break
            show_briefing(ctx, briefing, names.get(agent, agent), style_of(slug, agent))
            choice = ctx.prompter.choose(
                f"Mira lo que piensa {names.get(agent, agent)}",
                [
                    ("accept", f"a) {texts.REVIEW_OK}"),
                    ("opinion", f"e) {texts.REVIEW_CHANGE_OPINION}"),
                    ("stance", f"p) {texts.REVIEW_CHANGE_STANCE}"),
                    ("confidence", f"c) {texts.REVIEW_CHANGE_CONFIDENCE}"),
                    ("regen", f"g) {texts.REVIEW_THINK_AGAIN}"),
                    ("next", f"s) {texts.REVIEW_NEXT}"),
                ],
                help_text=texts.HELP_BY_SCREEN["review"],
            )
            if choice == "next":
                break
            result = guarded(ctx, lambda c=choice: _review_action(ctx, slug, agent, names, c))  # noqa: B023 (runs immediately inside this loop turn)
            if result == "accepted":
                break


def _review_action(ctx: Context, slug: str, agent: str, names: dict[str, str], choice: str) -> str | None:
    briefing = briefing_service.review_get(slug, agent)
    name = names.get(agent, agent)
    if choice == "accept":
        briefing_service.accept(slug, agent)
        ctx.say("Listo, está bien así.")
        return "accepted"
    if choice == "opinion":
        text = ctx.prompter.ask_multiline(f"Qué opina {name}", initial=briefing.opinion)
        if text is None:
            ctx.say("No escribiste nada. No se cambió nada.")
            return None
        briefing_service.review_update(slug, agent, opinion=text)
    elif choice == "stance":
        briefing_service.review_update(slug, agent, stance=ctx.prompter.choose(STANCE_QUESTION, STANCE_OPTIONS))
    elif choice == "confidence":
        briefing_service.review_update(slug, agent, confidence=ctx.prompter.ask_int(CONFIDENCE_QUESTION, 0, 100))
    elif choice == "regen":
        if not ctx.require_model("regenerate a briefing"):
            return None
        if briefing.reviewed and not ctx.prompter.confirm(
            f"Ya miraste lo que piensa {name}. ¿Quieres que la IA lo piense otra vez? Perderás tus cambios."
        ):
            return None
        with ctx.runtime() as runtime, ctx.progress(names) as progress:
            report = briefing_service.regenerate_agent(slug, agent, runtime, progress=progress)
        report_build(ctx, report, slug, names)
        return None
    ctx.say("Guardado.")
    return None


# ----------------------------------------------------------------------------- screen


# Old letters and old words keep working as hidden shortcuts (research.md 11.5).
BRIEFING_ALIASES = {
    "o": "overrides", "l": "relations", "g": "build", "r": "review", "n": "rerun",
    "overrides": "overrides", "relations": "relations", "build": "build", "review": "review", "rerun": "rerun",
}


def briefing_screen(ctx: Context, slug: str) -> None:
    """Menu of step 3."""
    from .relations_screen import (
        relations_screen,  # late import: that screen reuses ``agent_names`` from here
    )

    while True:
        ctx.breadcrumb(slug, "briefing")
        try:
            status = workspace_status(slug)
            names = agent_names(slug)
            step = status.step("briefing")
            ctx.say(f"Preparación: {step.state}. {texts.step_reason(step, names)}")
            for index, raw in enumerate(step.details):
                key, params = step.detail_keys[index] if index < len(step.detail_keys) else ("", {})
                ctx.say(f"! {texts.detail_text(key, params, names) or raw}")
            ctx.say(texts.BRIEFING_EXPLANATION)
            choice = guided_choice(
                ctx,
                "briefing",
                [GuidedOption("build", texts.BRIEFING_BUILD)],
                [
                    GuidedOption("overrides", texts.BRIEFING_OVERRIDES),
                    GuidedOption("relations", texts.BRIEFING_RELATIONS),
                    GuidedOption("review", texts.BRIEFING_REVIEW),
                    GuidedOption("rerun", texts.BRIEFING_RERUN),
                ],
                BRIEFING_ALIASES,
                title=texts.BRIEFING_TITLE,
            )
        except Cancelled as exc:
            went_back(ctx, exc)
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
