"""Step 1 (Situación): brief, agents and private knowledge. Also the new-situation flow."""

from __future__ import annotations

from rich.text import Text

from ...domain.template import GAP_MARKER, SituationTemplate
from ...errors import AppError
from ...services import cast as cast_service
from ...services import situations as situation_service
from ...services import templates as template_service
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


def edit_brief(ctx: Context, slug: str, confirm_replace: bool = True) -> None:
    store = SituationStore(resolve_layout())
    current = store.read_brief(slug)
    text = ctx.prompter.ask_multiline(f"Brief de la situación '{slug}' (contexto compartido por todos)", initial=current)
    if text is None:
        ctx.say("Texto vacío: no se cambió el brief.")
        return
    if confirm_replace and current and text != current and not ctx.prompter.confirm("Ya hay un brief. ¿Reemplazarlo?"):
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


def start_new_situation(ctx: Context) -> str | None:
    """The ``n`` entry of the start screen: an empty situation or one from a template."""
    try:
        how = ctx.prompter.choose(
            "¿Cómo empiezas?",
            [("vacia", "Situación vacía"), ("plantilla", "Desde una plantilla (reunión, negociación, juicio)")],
        )
    except (Back, Cancelled):
        return None
    return new_situation_from_template(ctx) if how == "plantilla" else new_situation(ctx)


def show_template(ctx: Context, template: SituationTemplate) -> None:
    """Print a template: title, description, suggested roles and debate defaults."""
    ctx.console.print(Text(f"{template.title_es} ({template.slug})", style="title"))
    if template.description_es:
        ctx.console.print(Text(template.description_es))
    for role in template.roles:
        ctx.console.print(Text(f"  - {role.label_es} (arquetipo sugerido: {role.archetype_hint})"))
    config = template.debate_config()
    ctx.console.print(
        Text(
            f"  Debate: {config.min_turns_per_agent} turnos por agente, {config.max_rounds} rondas, "
            f"plenario {'sí' if config.plenary else 'no'}"
        )
    )


def list_templates(ctx: Context) -> list[SituationTemplate]:
    """Show every built-in template (Herramientas) and return them."""
    templates, warnings = template_service.list_templates()
    for warning in warnings:
        ctx.prompter.warn(warning)
    if not templates:
        ctx.say("No hay plantillas de situación disponibles.")
    for template in templates:
        show_template(ctx, template)
        ctx.say()
    return templates


def _pick_for_role(ctx: Context, role, cast_slugs: list[str], chosen: list[str]) -> str | None:
    """One role: an existing persona, 'c' to create one from a description, Enter to skip.

    An unknown slug or an already chosen persona is explained and asked again.
    """
    while True:
        raw = ctx.prompter.ask_line(
            f"Rol '{role.label_es}' (arquetipo sugerido: {role.archetype_hint}): elige un personaje "
            "existente, 'c' para crearlo desde una descripción o Enter para saltarlo",
            required=False,
            completions=cast_slugs,
        ).strip()
        if not raw:
            return None
        if raw.lower() == "c":
            from .cast_screen import propose_flow

            if role.description_hint:
                ctx.console.print(Text(f"Descripción sugerida: {role.description_hint}"))
            new_slug = propose_flow(ctx, None, initial=role.description_hint)
            if new_slug in chosen:
                ctx.say(f"'{new_slug}' ya elegido: se salta este rol.")
                return None
            return new_slug
        if raw.isdigit() and 1 <= int(raw) <= len(cast_slugs):
            slug = cast_slugs[int(raw) - 1]
        else:
            slug = slug_from_input(raw)
            if slug not in cast_slugs:
                ctx.say(f"'{slug}' no existe en el elenco. Elige otro, 'c' para crearlo o Enter para saltarlo.")
                continue
        if slug in chosen:
            ctx.say(f"'{slug}' ya elegido. Elige otro personaje o Enter para saltar el rol.")
            continue
        return slug


def new_situation_from_template(ctx: Context) -> str | None:
    """Create a situation from a built-in template. Roles only guide the picker (not stored)."""
    prompter = ctx.prompter
    templates, warnings = template_service.list_templates()
    for warning in warnings:
        prompter.warn(warning)
    if not templates:
        ctx.say("No hay plantillas de situación disponibles.")
        return None
    try:
        key = prompter.choose("¿Qué plantilla?", [(t.slug, t.title_es) for t in templates])
        template = next(t for t in templates if t.slug == key)
        show_template(ctx, template)
        title = prompter.ask_line("Nombre de la situación")
        slug = slug_from_input(title)
        overwrite = False
        if situation_service.situation_exists(title):
            if not prompter.confirm(f"La situación '{slug}' ya existe. ¿Sobrescribirla? (se conservan sus debates)"):
                ctx.say("No se cambió nada.")
                return None
            overwrite = True
        listings, _ = cast_service.list_personas()
        if listings:
            ctx.console.print(
                persona_table(
                    [(i.persona.slug, i.persona.name, i.persona.archetype, "" if i.reviewed else "sin revisar") for i in listings],
                    title="Personajes que puedes reutilizar",
                )
            )
        cast_slugs = [item.persona.slug for item in listings]
        agents: list[str] = []
        for role in template.roles:
            picked = _pick_for_role(ctx, role, cast_slugs, agents)
            if picked:
                agents.append(picked)
        if len(agents) < 2:
            ctx.say("Hacen falta al menos 2 agentes para crear la situación.")
            return None
        template_service.create_from_template(template.slug, title, agents, overwrite=overwrite)
        ctx.say(f"Situación '{slug}' creada desde la plantilla '{template.title_es}'. Lo siguiente se guarda sobre la marcha.")
    except Back:
        return None
    except Cancelled:
        ctx.say("Cancelado: no se creó nada.")
        return None
    except AppError as exc:
        ctx.error(exc)
        return None
    try:
        edit_brief(ctx, slug, confirm_replace=False)
        if GAP_MARKER in SituationStore(resolve_layout()).read_brief(slug):
            ctx.say("Aviso: el brief aún tiene huecos [[...]]; el paso Situación seguirá pendiente hasta rellenarlos.")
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


__all__ = [
    "Back", "duplicate_situation", "edit_brief", "edit_private", "list_templates", "manage_agents",
    "new_situation", "new_situation_from_template", "pick_personas", "situation_screen",
    "start_new_situation",
]
