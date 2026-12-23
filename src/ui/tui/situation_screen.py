"""Step 1 (Tema): description, who takes part and what only each character knows. Also the new-topic flow."""

from __future__ import annotations

import re

from rich.text import Text

from ...domain.template import GAP_MARKER, SituationTemplate
from ...errors import AppError
from ...services import cast as cast_service
from ...services import situations as situation_service
from ...services import templates as template_service
from ...services._common import resolve_layout
from ...storage.paths import slug_from_input
from ...storage.situations import SituationStore
from .. import texts
from ..input import Back, Cancelled, resolve_editor
from ..render import persona_table
from .context import Context, guarded, went_back
from .names import agent_names, named, persona_name, plain_warnings, style_of

_GAP = re.compile(r"\[\[(.*?)\]\]", re.DOTALL)
NEW_KEY = "__new__"
SKIP_KEY = "__skip__"
ADVANCED_KEY = "__advanced__"


def _rows(listings: list) -> list[tuple[str, str, str, str]]:
    return [
        (item.persona.slug, item.persona.name, item.persona.archetype, "" if item.reviewed else "falta que la mires")
        for item in listings
    ]


def _topic_title(slug: str) -> str:
    """The title the user typed for a topic (the name as words when it cannot be read)."""
    try:
        situation = situation_service.get(slug)
    except AppError:
        return texts.display_name(slug)
    return situation.title or texts.display_name(slug)


def pick_personas(ctx: Context, exclude: list[str] | None = None, topic: str | None = None) -> list[str]:
    """Reuse picker: choose characters by number ("1, 3"). A typed internal name still works."""
    exclude = exclude or []
    listings, warnings = cast_service.list_personas()
    for warning in plain_warnings(warnings):
        ctx.prompter.warn(warning)
    available = [item for item in listings if item.persona.slug not in exclude]
    if not available:
        if not listings and ctx.prompter.confirm(texts.PERSONAS_EMPTY, default=True):
            from .cast_screen import generate_flow

            generate_flow(ctx, None)
            listings, _ = cast_service.list_personas()
            available = [item for item in listings if item.persona.slug not in exclude]
        elif listings:
            ctx.say("Ya participan todos tus personajes.")
        if not available:
            return []
    styles = {item.persona.slug: style_of(topic, item.persona.slug) for item in available}
    ctx.console.print(persona_table(_rows(available), title="Tus personajes", styles=styles))
    advanced_number = len(available) + 1
    ctx.say(f"{advanced_number}) {texts.ADVANCED_NAMES_LABEL}")
    ctx.say(texts.PICK_PERSONAS_HELP)
    raw = ctx.prompter.ask_line("Números", completions=[item.persona.slug for item in available])
    if raw.strip() == str(advanced_number):
        ctx.console.print(persona_table(_rows(available), title="Tus personajes", show_slug=True, styles=styles))
        raw = ctx.prompter.ask_line(
            "Escribe los nombres internos separados por comas (o los números)",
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


def _fill_gaps(ctx: Context, skeleton: str) -> str:
    """Ask one line per ``[[...]]`` gap, in order, and return the text with the gaps filled."""
    gaps = list(_GAP.finditer(skeleton))
    answers = [
        ctx.prompter.ask_line(f"Escribe: {match.group(1).strip() or 'lo que falta'}") for match in gaps
    ]
    parts: list[str] = []
    last = 0
    for match, answer in zip(gaps, answers, strict=True):
        parts.append(skeleton[last:match.start()])
        parts.append(answer)
        last = match.end()
    parts.append(skeleton[last:])
    return "".join(parts)


def edit_brief(ctx: Context, slug: str, confirm_replace: bool = True, from_template: bool = False) -> None:
    store = SituationStore(resolve_layout())
    current = store.read_brief(slug)
    title = _topic_title(slug)
    text: str | None
    if from_template and GAP_MARKER in current:
        ctx.say(texts.TEMPLATE_BRIEF_INTRO)
        block_mode = not ctx.prompter.use_editor or resolve_editor() is None
        if block_mode and ctx.prompter.choose(
            "¿Cómo quieres completarlo?",
            [("fill", "Rellenar hueco por hueco"), ("write", "Escribir todo el texto")],
        ) == "fill":
            text = _fill_gaps(ctx, current)
            situation_service.set_brief(slug, text)
            ctx.say("Descripción guardada.")
            return
    text = ctx.prompter.ask_multiline(f"Descripción del tema '{title}' (todos la conocen)", initial=current)
    if text is None:
        ctx.say("No escribiste nada. No se cambió la descripción.")
        return
    if confirm_replace and current and text != current and not ctx.prompter.confirm("Ya hay una descripción. ¿Reemplazarla?"):
        ctx.say(texts.NOTHING_CHANGED)
        return
    situation_service.set_brief(slug, text)
    ctx.say("Descripción guardada.")


def edit_private(ctx: Context, slug: str, agent: str) -> None:
    current = situation_service.get_private(slug, agent)
    name = persona_name(agent)
    text = ctx.prompter.ask_multiline(f"Lo que solo sabe {name}", initial=current)
    if text is None:
        ctx.say("No escribiste nada. No se cambió nada.")
        return
    if current and text != current and not ctx.prompter.confirm(f"{name} ya tiene un texto propio. ¿Reemplazarlo?"):
        ctx.say(texts.NOTHING_CHANGED)
        return
    situation_service.set_private(slug, agent, text)
    ctx.say(f"Guardé lo que solo sabe {name}.")


def _ask_private_texts(ctx: Context, slug: str) -> None:
    """The private texts, one character at a time (11.4), after saying what they are and why they are asked."""
    ctx.say(texts.PRIVATE_INTRO)
    for agent in situation_service.get(slug).agents:
        if ctx.prompter.confirm(f"¿Escribir ahora lo que solo sabe {persona_name(agent)}?", default=True):
            edit_private(ctx, slug, agent)


def _agent_choice(ctx: Context, slug: str, title: str) -> str:
    situation = situation_service.get(slug)
    if not situation.agents:
        ctx.say("Este tema todavía no tiene personajes.")
        raise Cancelled
    names = agent_names(slug)
    options = []
    for agent in situation.agents:
        has = bool(situation_service.get_private(slug, agent))
        label = named(slug, agent, names.get(agent, agent))
        label.append("  (")
        label.append("ya tiene su texto" if has else "falta su texto", style="ok" if has else "pending")
        label.append(")")
        options.append((agent, label))
    return ctx.prompter.choose(title, options)


def manage_agents(ctx: Context, slug: str) -> None:
    while True:
        situation = situation_service.get(slug)
        names = agent_names(slug)
        who = Text("Participan: ")
        for position, agent in enumerate(situation.agents):
            if position:
                who.append(", ")
            who.append(names.get(agent, agent), style=style_of(slug, agent))
        if not situation.agents:
            who.append("(nadie todavía)")
        ctx.console.print(who)
        choice = ctx.prompter.choose(
            "Quién participa",
            [("add", "Añadir personajes que ya tienes (o crear uno)"), ("remove", "Quitar a alguien")],
        )
        if choice == "add":
            for agent in pick_personas(ctx, exclude=situation.agents, topic=slug):
                situation_service.add_agent(slug, agent)
                ctx.say(f"Añadido: {persona_name(agent)}")
        else:
            agent = ctx.prompter.choose("¿A quién quitas?", [(a, named(slug, a, names.get(a, a))) for a in situation.agents])
            if ctx.prompter.confirm(f"¿Quitar a {names.get(agent, agent)} de este tema? (lo que solo sabe se conserva)"):
                situation_service.remove_agent(slug, agent)
                ctx.say(f"Quitado: {names.get(agent, agent)}")


def situation_screen(ctx: Context, slug: str) -> None:
    """Menu of step 1. Every action saves as it goes."""
    while True:
        ctx.breadcrumb(slug, "situacion")
        try:
            choice = ctx.prompter.choose(
                "Paso 1 · Tema",
                [
                    ("brief", "Descripción del tema (todos la conocen)"),
                    ("agents", "Quién participa"),
                    ("private", "Lo que solo sabe un personaje"),
                ],
                help_text=texts.HELP_BY_SCREEN["situacion"],
            )
        except Cancelled as exc:
            went_back(ctx, exc)
            return
        if choice == "brief":
            guarded(ctx, lambda: edit_brief(ctx, slug))
        elif choice == "agents":
            guarded(ctx, lambda: manage_agents(ctx, slug))
        else:
            guarded(ctx, lambda: edit_private(ctx, slug, _agent_choice(ctx, slug, "¿De qué personaje?")))


def _ask_topic_name(ctx: Context, question: str = "¿Cómo se llama el tema de debate?") -> tuple[str, bool]:
    """Ask the name of a new topic. A name in use asks what to do. Returns ``(title, overwrite)``."""
    prompter = ctx.prompter
    while True:
        title = prompter.ask_line(question)
        slug = slug_from_input(title)
        if not situation_service.situation_exists(title):
            return title, False
        existing = _topic_title(slug)
        choice = prompter.choose(
            f"Ya tienes un tema de debate con ese nombre ('{existing}'). ¿Qué quieres hacer?",
            [
                ("rename", "Poner otro nombre"),
                ("replace", "Reemplazarlo. Se reemplazan sus personajes y puedes cambiar sus textos. "
                            "Sus debates guardados se conservan."),
            ],
        )
        if choice == "replace":
            return title, True


def _confirm_replace(ctx: Context, title: str, from_template: bool) -> bool:
    """The one question before an existing topic is replaced: it names what changes."""
    question = texts.REPLACE_QUESTION_TEMPLATE if from_template else texts.REPLACE_QUESTION
    return ctx.prompter.confirm(question.format(title=title), default=False)


def new_situation(ctx: Context) -> str | None:
    """Create a topic step by step. Each confirmed part is on disk before the next question.

    A new topic is saved on its name. Replacing an existing one writes nothing until the final yes.
    """
    slug = ""
    title = ""
    created = False
    replacing = False
    try:
        title, replacing = _ask_topic_name(ctx)
        slug = slug_from_input(title)
        if not replacing:
            # Saved on its name, before any character: nothing the user confirmed is lost afterwards.
            situation_service.create(title, [], allow_empty=True)
            created = True
            ctx.say(texts.TOPIC_SAVED_ON_NAME.format(title=title))
        agents = pick_personas(ctx)
        if created:
            for agent in agents:
                situation_service.add_agent(slug, agent)
            agents = situation_service.get(slug).agents
        if len(agents) < 2:
            ctx.say(texts.TOPIC_KEPT.format(title=title) if created else texts.TOPIC_UNCHANGED.format(title=title))
            return None
        if replacing:
            if not _confirm_replace(ctx, title, from_template=False):
                ctx.say(texts.TOPIC_UNCHANGED.format(title=title))
                return None
            situation_service.create(title, agents, overwrite=True)
        ctx.say(texts.TOPIC_READY.format(title=title))
    except Cancelled:
        if created:
            ctx.say(texts.TOPIC_KEPT.format(title=title))
        else:
            ctx.say(texts.TOPIC_UNCHANGED.format(title=title) if replacing else "Cancelado: no se creó nada.")
        return None
    except AppError as exc:
        ctx.error(exc)
        if created:
            ctx.say(texts.TOPIC_KEPT.format(title=title))
        elif replacing:
            ctx.say(texts.TOPIC_UNCHANGED.format(title=title))
        return None
    try:
        edit_brief(ctx, slug)
        _ask_private_texts(ctx, slug)
    except Cancelled:
        ctx.say("Interrumpido. Lo guardado hasta ahora se conserva; sigue desde el tema.")
    except AppError as exc:
        ctx.error(exc)
    return slug


def start_new_situation(ctx: Context) -> str | None:
    """The ``n`` entry of the start screen: an empty topic or one from a model."""
    try:
        how = ctx.prompter.choose(
            "¿Cómo empiezas?",
            [("vacia", "Un tema vacío"), ("plantilla", "Desde un modelo (reunión, negociación, juicio)")],
        )
    except (Back, Cancelled):
        return None
    return new_situation_from_template(ctx) if how == "plantilla" else new_situation(ctx)


def show_template(ctx: Context, template: SituationTemplate) -> None:
    """Print a model: title, description, suggested roles and what the debate will be like."""
    ctx.console.print(Text(template.title_es, style="title"))
    if template.description_es:
        ctx.console.print(Text(template.description_es))
    for role in template.roles:
        ctx.console.print(Text(f"  - {role.label_es} (Tipo de persona que encaja: {role.archetype_hint})"))
    config = template.debate_config()
    line = f"Cada persona hablará {config.min_turns_per_agent} veces. Habrá {config.max_rounds} vueltas."
    if config.plenary:
        line += " Al final todos oirán todo lo dicho (reunión general)."
    ctx.console.print(Text(f"  {line}"))


def list_templates(ctx: Context) -> list[SituationTemplate]:
    """Show every built-in model (Herramientas) and return them."""
    templates, warnings = template_service.list_templates()
    for warning in plain_warnings(warnings):
        ctx.prompter.warn(warning)
    if not templates:
        ctx.say("No hay modelos de tema disponibles.")
    for template in templates:
        show_template(ctx, template)
        ctx.say()
    return templates


def _pick_for_role(ctx: Context, role, listings: list, chosen: list[str], slug: str | None) -> None:
    """One role: an existing character, a new one, or nobody. A typed internal name and ``c`` still work.

    The character is added to the topic ``slug`` (and to ``chosen``) as soon as it is saved.
    With ``slug=None`` (replacing an existing topic) it is only added to ``chosen``.
    An AI error is shown and the flow goes on with the next role.
    """
    def keep(agent: str) -> None:
        if slug is not None:
            situation_service.add_agent(slug, agent)
            ctx.say(texts.ADDED_TO_TOPIC.format(name=persona_name(agent)))
        chosen.append(agent)

    options = [
        (item.persona.slug, item.persona.name)
        for item in listings
        if item.persona.slug not in chosen
    ]
    options += [(NEW_KEY, "Crear uno nuevo"), (SKIP_KEY, "Dejarlo vacío")]
    key = ctx.prompter.choose(
        f"¿Quién hace de {role.label_es}? (Tipo de persona que encaja: {role.archetype_hint})",
        options,
        default=SKIP_KEY,
        aliases={"c": NEW_KEY},
    )
    if key == SKIP_KEY:
        return
    if key != NEW_KEY:
        keep(key)
        return
    from .cast_screen import propose_flow

    if role.description_hint:
        ctx.console.print(Text(f"Descripción sugerida: {role.description_hint}"))
    try:
        new_slug = propose_flow(ctx, None, initial=role.description_hint, on_saved=keep)
    except AppError as exc:
        ctx.error(exc)
        return
    if new_slug is None:
        ctx.say(texts.ROLE_NOT_SAVED)


def new_situation_from_template(ctx: Context) -> str | None:
    """Create a topic from a built-in model. Roles only guide the picker (not stored)."""
    prompter = ctx.prompter
    templates, warnings = template_service.list_templates()
    for warning in plain_warnings(warnings):
        prompter.warn(warning)
    if not templates:
        ctx.say("No hay modelos de tema disponibles.")
        return None
    slug = ""
    title = ""
    created = False
    replacing = False
    try:
        key = prompter.choose("¿Qué modelo quieres?", [(t.slug, t.title_es) for t in templates])
        template = next(t for t in templates if t.slug == key)
        show_template(ctx, template)
        title, replacing = _ask_topic_name(ctx)
        slug = slug_from_input(title)
        if not replacing:
            # Saved on its name with the model's debate settings and description skeleton; characters follow one by one.
            template_service.create_from_template(template.slug, title, [], allow_empty=True)
            created = True
            ctx.say(texts.TOPIC_SAVED_ON_NAME.format(title=title))
        listings, list_warnings = cast_service.list_personas()
        for warning in plain_warnings(list_warnings):
            prompter.warn(warning)
        ctx.say(texts.TEMPLATE_AT_LEAST_TWO)
        agents: list[str] = []
        for role in template.roles:
            _pick_for_role(ctx, role, listings, agents, slug if created else None)
            listings, _ = cast_service.list_personas()
        if len(agents) < 2:
            ctx.say(texts.TEMPLATE_AT_LEAST_TWO)
            ctx.say(texts.TOPIC_KEPT.format(title=title) if created else texts.TOPIC_UNCHANGED.format(title=title))
            return None
        if replacing:
            if not _confirm_replace(ctx, title, from_template=True):
                ctx.say(texts.TOPIC_UNCHANGED.format(title=title))
                return None
            template_service.create_from_template(template.slug, title, agents, overwrite=True)
        ctx.say(texts.TOPIC_READY_TEMPLATE.format(title=title, template=template.title_es))
    except Cancelled as exc:
        if created:
            ctx.say(texts.TOPIC_KEPT.format(title=title))
        elif replacing:
            ctx.say(texts.TOPIC_UNCHANGED.format(title=title))
        elif not isinstance(exc, Back):
            ctx.say("Cancelado: no se creó nada.")
        return None
    except AppError as exc:
        ctx.error(exc)
        if created:
            ctx.say(texts.TOPIC_KEPT.format(title=title))
        elif replacing:
            ctx.say(texts.TOPIC_UNCHANGED.format(title=title))
        return None
    try:
        edit_brief(ctx, slug, confirm_replace=False, from_template=True)
        if GAP_MARKER in SituationStore(resolve_layout()).read_brief(slug):
            ctx.say(f"Aviso: {texts.TEMPLATE_GAPS_REASON} El tema seguirá pendiente hasta completarlas.")
        _ask_private_texts(ctx, slug)
    except Cancelled:
        ctx.say("Interrumpido. Lo guardado hasta ahora se conserva; sigue desde el tema.")
    except AppError as exc:
        ctx.error(exc)
    return slug


def duplicate_situation(ctx: Context) -> str | None:
    """Copy a topic (description, private texts, characters, decisions, relations) without debates.

    Nothing is written until the final ``duplicate`` call, so Ctrl+C before it leaves no trace.
    """
    situations = situation_service.list_situations()
    if not situations:
        ctx.say("Todavía no tienes temas de debate para copiar.")
        return None
    prompter = ctx.prompter
    try:
        source = prompter.choose("¿Qué tema copias?", [(s.slug, s.title or texts.display_name(s.slug)) for s in situations])
        title = prompter.ask_line("¿Cómo se llama la copia?")
        slug = slug_from_input(title)
        if situation_service.situation_exists(title):
            ctx.say("Ya tienes un tema con ese nombre: no se reemplaza. Elige otro nombre.")
            return None
        brief: str | None = None
        if prompter.confirm("¿Quieres cambiar la descripción antes de guardar la copia?"):
            current = SituationStore(resolve_layout()).read_brief(source)
            brief = prompter.ask_multiline(f"Descripción de la copia '{title}'", initial=current)
        situation_service.duplicate(source, title, brief=brief)
    except Back:
        return None
    except Cancelled:
        ctx.say("Cancelado: no se creó nada.")
        return None
    except AppError as exc:
        ctx.error(exc)
        return None
    ctx.say(f"La copia '{title}' está lista, sin debates ni preparación. Ábrela y haz la Preparación (paso 3).")
    return slug


__all__ = [
    "Back", "duplicate_situation", "edit_brief", "edit_private", "list_templates", "manage_agents",
    "new_situation", "new_situation_from_template", "pick_personas", "situation_screen",
    "start_new_situation",
]
