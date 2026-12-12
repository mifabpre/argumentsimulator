"""Step 1 (Situación): brief, agents and private knowledge. Also the new-situation flow."""

from __future__ import annotations

from ...errors import AppError
from ...services import cast as cast_service
from ...services import situations as situation_service
from ...services._common import resolve_layout
from ...storage.paths import slug_from_input
from ...storage.situations import SituationStore
from ..input import Back, Cancelled
from ..render import persona_table
from .context import Context, guarded


def pick_personas(ctx: Context, exclude: list[str] | None = None) -> list[str]:
    """Reuse picker: choose personas of the global elenco by number or slug, or type a new slug."""
    exclude = exclude or []
    listings, _ = cast_service.list_personas()
    available = [item for item in listings if item.persona.slug not in exclude]
    if available:
        rows = [
            (item.persona.slug, item.persona.name, item.persona.archetype, "" if item.reviewed else "sin revisar")
            for item in available
        ]
        ctx.console.print(persona_table(rows, title="Personajes que puedes reutilizar"))
    else:
        ctx.say("No hay personajes disponibles en el elenco (puedes escribir un slug nuevo y crearlo en el paso Elenco).")
    raw = ctx.prompter.ask_line(
        "Elige personajes: números o slugs separados por comas (Enter vacío = cancelar)",
        completions=[item.persona.slug for item in available],
    )
    chosen: list[str] = []
    for token in (part.strip() for part in raw.split(",")):
        if not token:
            continue
        if token.isdigit() and 1 <= int(token) <= len(available):
            slug = available[int(token) - 1].persona.slug
        else:
            slug = slug_from_input(token)
        if slug not in chosen and slug not in exclude:
            chosen.append(slug)
    return chosen


def edit_brief(ctx: Context, slug: str) -> None:
    store = SituationStore(resolve_layout())
    current = store.read_brief(slug)
    text = ctx.prompter.ask_multiline(f"Brief de la situación '{slug}' (contexto compartido por todos)", initial=current)
    if text is None:
        ctx.say("Texto vacío: no se cambió el brief.")
        return
    if current and text != current and not ctx.prompter.confirm("Ya hay un brief. ¿Reemplazarlo?"):
        ctx.say("No se cambió nada.")
        return
    situation_service.set_brief(slug, text)
    ctx.say("Brief guardado.")


def edit_private(ctx: Context, slug: str, agent: str) -> None:
    current = situation_service.get_private(slug, agent)
    text = ctx.prompter.ask_multiline(
        f"Conocimiento privado de '{agent}' (solo este agente lo verá)", initial=current
    )
    if text is None:
        ctx.say("Texto vacío: no se cambió nada.")
        return
    if current and text != current and not ctx.prompter.confirm(f"'{agent}' ya tiene texto privado. ¿Reemplazarlo?"):
        ctx.say("No se cambió nada.")
        return
    situation_service.set_private(slug, agent, text)
    ctx.say(f"Conocimiento privado de '{agent}' guardado.")


def _agent_choice(ctx: Context, slug: str, title: str) -> str:
    situation = situation_service.get(slug)
    if not situation.agents:
        ctx.say("La situación no tiene agentes.")
        raise Cancelled
    options = []
    for agent in situation.agents:
        has = bool(situation_service.get_private(slug, agent))
        options.append((agent, f"{agent}  ({'con texto privado' if has else 'sin texto privado'})"))
    return ctx.prompter.choose(title, options)


def manage_agents(ctx: Context, slug: str) -> None:
    while True:
        situation = situation_service.get(slug)
        ctx.say(f"Agentes: {', '.join(situation.agents) or '(ninguno)'}")
        choice = ctx.prompter.choose(
            "Agentes de la situación",
            [("add", "Añadir personajes del elenco (o un slug nuevo)"), ("remove", "Quitar un agente")],
        )
        if choice == "add":
            for agent in pick_personas(ctx, exclude=situation.agents):
                situation_service.add_agent(slug, agent)
                ctx.say(f"Añadido: {agent}")
        else:
            agent = ctx.prompter.choose("¿A quién quitas?", [(a, a) for a in situation.agents])
            if ctx.prompter.confirm(f"¿Quitar a '{agent}' de la situación? (su texto privado se conserva en disco)"):
                situation_service.remove_agent(slug, agent)
                ctx.say(f"Quitado: {agent}")


def situation_screen(ctx: Context, slug: str) -> None:
    """Menu of step 1. Every action saves as it goes."""
    while True:
        ctx.breadcrumb(slug, "situacion")
        try:
            choice = ctx.prompter.choose(
                "Paso 1 · Situación",
                [
                    ("brief", "Editar el brief (editor)"),
                    ("agents", "Gestionar agentes"),
                    ("private", "Escribir el conocimiento privado de un agente (editor)"),
                ],
            )
        except Cancelled:
            return
        if choice == "brief":
            guarded(ctx, lambda: edit_brief(ctx, slug))
        elif choice == "agents":
            guarded(ctx, lambda: manage_agents(ctx, slug))
        else:
            guarded(ctx, lambda: edit_private(ctx, slug, _agent_choice(ctx, slug, "¿Qué agente?")))


def new_situation(ctx: Context) -> str | None:
    """Create a situation step by step. Each confirmed part is on disk before the next question."""
    prompter = ctx.prompter
    try:
        title = prompter.ask_line("Nombre de la situación")
        slug = slug_from_input(title)
        overwrite = False
        if situation_service.situation_exists(title):
            if not prompter.confirm(f"La situación '{slug}' ya existe. ¿Sobrescribirla? (se conservan sus debates)"):
                ctx.say("No se cambió nada.")
                return None
            overwrite = True
        agents = pick_personas(ctx)
        if not agents:
            ctx.say("Hacen falta agentes para crear la situación.")
            return None
        situation_service.create(title, agents, overwrite=overwrite)
        ctx.say(f"Situación '{slug}' creada. Lo siguiente se guarda sobre la marcha.")
    except Cancelled:
        ctx.say("Cancelado: no se creó nada.")
        return None
    except AppError as exc:
        ctx.error(exc)
        return None
    try:
        edit_brief(ctx, slug)
        for agent in situation_service.get(slug).agents:
            if prompter.confirm(f"¿Escribir ahora el conocimiento privado de '{agent}'?", default=True):
                edit_private(ctx, slug, agent)
    except Cancelled:
        ctx.say("Interrumpido. Lo guardado hasta ahora se conserva; continúa desde el espacio de trabajo.")
    except AppError as exc:
        ctx.error(exc)
    return slug


def duplicate_situation(ctx: Context) -> str | None:
    """Copy a situation (brief, private texts, agents, overrides, relations) without runs or debates.

    Nothing is written until the final ``duplicate`` call, so Ctrl+C before it leaves no trace.
    """
    situations = situation_service.list_situations()
    if not situations:
        ctx.say("No hay situaciones para duplicar.")
        return None
    prompter = ctx.prompter
    try:
        source = prompter.choose("¿Qué situación duplicas?", [(s.slug, f"{s.slug}: {s.title or s.slug}") for s in situations])
        title = prompter.ask_line("Nombre de la copia")
        slug = slug_from_input(title)
        if situation_service.situation_exists(title):
            ctx.say(f"La situación '{slug}' ya existe: no se sobrescribe. Elige otro nombre.")
            return None
        brief: str | None = None
        if prompter.confirm("¿Editar el brief antes de guardar la copia?"):
            current = SituationStore(resolve_layout()).read_brief(source)
            brief = prompter.ask_multiline(f"Brief de la copia '{slug}'", initial=current)
        situation_service.duplicate(source, title, brief=brief)
    except Back:
        return None
    except Cancelled:
        ctx.say("Cancelado: no se creó nada.")
        return None
    except AppError as exc:
        ctx.error(exc)
        return None
    ctx.say(f"Copia '{slug}' creada sin ejecuciones ni debates. Genera los briefings en el paso 3.")
    return slug


__all__ = ["Back", "duplicate_situation", "edit_brief", "edit_private", "manage_agents", "new_situation", "pick_personas", "situation_screen"]
