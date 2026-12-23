"""Step 2 (Personajes): one screen to generate, create from a description, edit and review characters."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from rich import box
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from ...domain.persona import ALL_PARAMS, check_persona
from ...errors import AppError, Conflict, InvalidInput, NotFound
from ...services import cast as cast_service
from ...services import situations as situation_service
from ...services._common import resolve_layout
from ...storage.paths import validate_slug
from ...storage.personas import PersonaStore
from .. import console as ui_console
from .. import scales, texts
from ..friendly import friendly
from ..input import Cancelled
from .context import Context, guarded, went_back
from .guided import GuidedOption, guided_choice
from .names import named, persona_name, plain_warnings, style_of
from .situation_screen import pick_personas

REVIEW_FIELDS: tuple[str, ...] = (
    "name", "archetype", "description", "values", "speaking_style", "red_lines", "background", *ALL_PARAMS,
)
LONG_TEXT_FIELDS = ("description", "background")
SHORT_TEXT_CHARS = 60  # a long text shows as one short line in the review list
LIST_FIELDS = ("values", "red_lines")
# The numbers after the fields of the review list. The words after "->" stay hidden shortcuts.
REVIEW_ACTIONS: tuple[tuple[str, str], ...] = (
    ("save", texts.REVIEW_SAVE),
    ("try", texts.REVIEW_TRY),
    ("cancel", texts.REVIEW_CANCEL),
    ("advanced", texts.REVIEW_ADVANCED),
)
_ACTION_WORDS: dict[str, str] = {
    "ok": "save", "g": "save", "guardar": "save",
    "entrevista": "try", "p": "try", "probar": "try",
    "q": "cancel", "s": "cancel", "salir": "cancel", "cancelar": "cancel",
    "avanzadas": "advanced", "avanzado": "advanced",
}


def _display(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(str(v) for v in value)
    return "" if value is None else str(value)


def _issue_for(check: Any, name: str) -> Any:
    return next((issue for issue in check.issues if issue.field == name), None)


def _value_in_words(draft: dict[str, Any], check: Any, name: str) -> str:
    """The current value of a field as the user reads it: a word and its number, or the text."""
    persona = check.persona
    issue = _issue_for(check, name)
    if name in scales.SCALES:
        if issue is not None:
            return str(issue.raw_value)
        return scales.describe(name, getattr(persona, name))
    if name == "argument_style":
        if issue is not None:
            return str(issue.raw_value)
        return scales.style_phrase(persona.argument_style.value) or persona.argument_style.value
    text = _display(draft.get(name, persona.model_dump(mode="json").get(name)))
    if name in LONG_TEXT_FIELDS:
        first = text.strip().splitlines()[0] if text.strip() else ""
        if len(first) > SHORT_TEXT_CHARS or first != text.strip():
            return first[:SHORT_TEXT_CHARS].rstrip() + "…"
    return text


def _value_text(draft: dict[str, Any], check: Any, name: str) -> Text:
    """``_value_in_words`` as Text: a scale word emphasised and its number dimmed."""
    if name in scales.SCALES and _issue_for(check, name) is None:
        value = getattr(check.persona, name)
        return ui_console.scale_text(scales.word_for(name, value), value)
    return Text(_value_in_words(draft, check, name))


def review_list(draft: dict[str, Any], check: Any, style: str | None = None) -> list[Text]:
    """The numbered list of the review screen: every field with its value in words, then the actions.

    The numbers are keys, the name has its character colour (``style``) and the fields that need a look are ``pending``.
    """
    persona_name_text = check.persona.name
    heading = Text(f"Revisa a {persona_name_text}", style="title")
    if style:
        heading.stylize(style, len("Revisa a "))
    lines = [heading]
    for number, name in enumerate(REVIEW_FIELDS, start=1):
        bad = _issue_for(check, name) is not None
        note = f"  {texts.REVIEW_DEFAULT_NOTE}" if name in check.defaulted_fields else ""
        line = Text("  ")
        line.append(f"{number})", style="key")
        body = Text(f" {texts.REVIEW_LABELS[name]}: ")
        body.append_text(_value_text(draft, check, name))
        body.append(note)
        if bad or note:
            body.stylize("pending")
        line.append_text(body)
        lines.append(line)
    for offset, (_, label) in enumerate(REVIEW_ACTIONS, start=len(REVIEW_FIELDS) + 1):
        lines.append(ui_console.menu_text(f"{offset}) {label}", indent="  "))
    return lines


def review_table(draft: dict[str, Any], check: Any) -> Table:
    """The table of "Opciones avanzadas": the same fields with their internal names."""
    table = Table(title=texts.REVIEW_ADVANCED_TITLE, box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("Nº", justify="right", no_wrap=True)
    table.add_column("Nombre interno", no_wrap=True)
    table.add_column("Qué es")
    table.add_column("Valor")
    persona_data = check.persona.model_dump(mode="json")
    for number, name in enumerate(REVIEW_FIELDS, start=1):
        value = _display(draft.get(name, persona_data.get(name)))
        bad = _issue_for(check, name) is not None
        note = f"  {texts.REVIEW_DEFAULT_NOTE}" if name in check.defaulted_fields else ""
        table.add_row(
            str(number), name, texts.REVIEW_LABELS[name], f"{escape(value)}{note}",
            style="yellow" if bad or note else None,
        )
    return table


def field_from_answer(answer: str) -> str | None:
    """A field key from a typed number, its plain label, or the internal key (a hidden shortcut), else ``None``."""
    text = answer.strip().lower()
    if text.isdigit():
        return REVIEW_FIELDS[int(text) - 1] if 1 <= int(text) <= len(REVIEW_FIELDS) else None
    if text in REVIEW_FIELDS:
        return text
    for name, label in texts.REVIEW_LABELS.items():
        if text in (label.lower(), label.split(" (")[0].lower()):
            return name
    return None


def action_from_answer(answer: str) -> str | None:
    """``save``, ``try``, ``cancel`` or ``advanced`` from a typed number or a hidden shortcut, else ``None``."""
    text = answer.strip().lower()
    if text.isdigit():
        index = int(text) - len(REVIEW_FIELDS)
        return REVIEW_ACTIONS[index - 1][0] if 1 <= index <= len(REVIEW_ACTIONS) else None
    return _ACTION_WORDS.get(text)


def _issue_lines(check: Any) -> list[str]:
    """What blocks saving, in plain words: the issues and the fields that still have no value."""
    lines: list[str] = []
    for issue in check.issues:
        label = texts.REVIEW_LABELS.get(issue.field, issue.field)
        if issue.field == "argument_style":
            lines.append(texts.style_issue_line(label, issue.raw_value))
        else:
            lines.append(texts.scale_issue_line(label, issue.raw_value))
    lines += [texts.scale_missing_line(texts.REVIEW_LABELS[name]) for name in check.defaulted_fields]
    return lines


def _ask_number(ctx: Context, draft: dict[str, Any], name: str, current: int | None) -> dict[str, Any]:
    """"Ajustar con números": both ends in words, then a number with its word next to it."""
    scale = scales.SCALES[name]
    ctx.say(f"{scale.low_end_es} · {scale.high_end_es}")
    value = ctx.prompter.ask_scaled_int(
        scale.label_es, 0, 10, current, lambda number: scales.word_for(name, number)
    )
    return cast_service.edit_field(draft, name, str(value))


def _edit_scale(ctx: Context, draft: dict[str, Any], check: Any, name: str, direct: bool) -> dict[str, Any]:
    """Edit one of the four numeric parameters by a word, or by a number (``direct``, or "Ajustar con números")."""
    scale = scales.SCALES[name]
    current: int | None = None if _issue_for(check, name) is not None else getattr(check.persona, name)
    if direct:
        return _ask_number(ctx, draft, name, current)
    ctx.say(scale.raise_hint_es)
    if current is not None:
        ctx.console.print(Text(f"{texts.SCALE_NOW}: ").append_text(ui_console.scale_text(scales.word_for(name, current), current)))
    words = [(f"w{index}", word) for index, word in enumerate(scale.words)]
    chosen = ctx.prompter.choose(
        scale.label_es,
        [*words, ("numeros", texts.SCALE_BY_NUMBERS)],
        default=f"w{scales.word_index(name, current)}" if current is not None else None,
        aliases={word: key for key, word in words},
    )
    if chosen == "numeros":
        return _ask_number(ctx, draft, name, current)
    value = scales.value_for_word(name, int(chosen[1:]), current)
    return cast_service.edit_field(draft, name, str(value))


def _edit_style(ctx: Context, draft: dict[str, Any], check: Any) -> dict[str, Any]:
    current = None if _issue_for(check, "argument_style") is not None else check.persona.argument_style.value
    chosen = ctx.prompter.choose(
        scales.STYLE_LABEL_ES, [(token, phrase) for token, phrase in scales.STYLE_CHOICES], default=current
    )
    return cast_service.edit_field(draft, "argument_style", chosen)


def _edit_list(ctx: Context, draft: dict[str, Any], check: Any, name: str) -> dict[str, Any]:
    """One value per line; an empty line ends. A ``;`` inside a line still splits it."""
    current = _display(draft.get(name, check.persona.model_dump(mode="json").get(name)))
    ctx.say(texts.REVIEW_LABELS[name])
    if current:
        ctx.say(f"{texts.SCALE_NOW}: {current}")
    ctx.say(texts.LIST_FIELD_HELP)
    lines: list[str] = []
    while True:
        line = ctx.prompter.ask_line(f"{len(lines) + 1})", required=False)
        if not line:
            break
        lines.append(line)
    if not lines:
        return draft
    return cast_service.edit_field(draft, name, "\n".join(lines))


def _edit_one_field(ctx: Context, draft: dict[str, Any], name: str, direct: bool = False) -> dict[str, Any]:
    """Ask for a new value of one field. Returns the (possibly changed) draft; never saves.

    ``direct`` (the user typed the internal key) asks a numeric parameter straight by its number.
    """
    prompter = ctx.prompter
    try:
        check = check_persona(draft)
        label = texts.REVIEW_LABELS[name]
        if name in scales.SCALES:
            return _edit_scale(ctx, draft, check, name, direct)
        if name == "argument_style":
            return _edit_style(ctx, draft, check)
        if name in LIST_FIELDS:
            return _edit_list(ctx, draft, check, name)
        current = _display(draft.get(name, check.persona.model_dump(mode="json").get(name)))
        if name in LONG_TEXT_FIELDS:
            new_value = prompter.ask_multiline(f"{label} de {check.persona.name}", initial=current)
            if new_value is None:
                return draft
        else:
            new_value = prompter.ask_line(f"Nuevo valor para: {label}", default=current)
        return cast_service.edit_field(draft, name, new_value)
    except Cancelled:
        return draft
    except InvalidInput as exc:
        prompter.warn(friendly(exc).text)
        return draft


def review_persona(
    ctx: Context,
    draft: dict[str, Any],
    existing: bool,
    situation_slug: str | None = None,
    allow_overwrite: bool = True,
    fresh: bool = False,
) -> bool:
    """Edit a draft field by field. Saves only when every value is valid. True when saved.

    ``situation_slug`` only lets the test interview offer the situation context.
    ``allow_overwrite=False`` (duplicates) turns a slug that appeared meanwhile into a refusal.
    """
    prompter = ctx.prompter
    show_list = True
    # A fresh character is already on disk (saved when it was created): leaving only skips the review.
    left_message = (
        texts.REVIEW_LEFT_FRESH.format(name=check_persona(draft).persona.name)
        if fresh
        else "Saliste sin guardar. No se guardó nada."
    )
    while True:
        check = check_persona(draft)
        name = check.persona.name
        if show_list:
            for line in review_list(draft, check, style_of(situation_slug, check.persona.slug)):
                ctx.console.print(line)
            for text in _issue_lines(check):
                prompter.warn(f"! {text}")
        show_list = True
        try:
            answer = prompter.ask_line(
                texts.REVIEW_PROMPT,
                completions=[*REVIEW_FIELDS, "entrevista", "ok", "q"],
            ).lower()
        except Cancelled:
            ctx.say(left_message)
            return False
        action = action_from_answer(answer)
        if action == "cancel":
            ctx.say(left_message)
            return False
        if action == "advanced":
            ctx.console.print(review_table(draft, check))
            ctx.say(texts.REVIEW_ADVANCED_HINT)
            show_list = False
            continue
        if action == "try":
            from .interview_screen import interview_screen

            if not ctx.require_model("interview a character"):
                continue
            try:
                draft = interview_screen(ctx, draft, situation_slug)
            except AppError as exc:
                ctx.error(exc)
            continue
        if action == "save":
            confirmed = dict(draft)
            for field_name in check.defaulted_fields:  # the user saw these defaults and confirmed them
                confirmed[field_name] = check.persona.model_dump(mode="json")[field_name]
            # A character created a moment ago (fresh) is saved without asking; an edit of an old one asks.
            question = f"¿Guardar los cambios de {name}? Reemplaza lo que tenías guardado."
            if existing and not fresh and not prompter.confirm(question):
                continue
            try:
                cast_service.save_reviewed(confirmed, overwrite=existing)
            except Conflict:
                if not allow_overwrite:
                    prompter.warn(f"Ya existe un personaje llamado {name}. No se reemplaza. Sal y elige otro nombre.")
                    continue
                if prompter.confirm(f"Ya existe un personaje llamado {name}. ¿Quieres reemplazarlo?"):
                    cast_service.save_reviewed(confirmed, overwrite=True)
                else:
                    continue
            except InvalidInput as exc:
                prompter.warn(friendly(exc).text)
                continue
            ctx.say(f"Guardé a {name}. Ya está revisado.")
            return True
        field_name = field_from_answer(answer)
        if field_name is None:
            prompter.warn(texts.REVIEW_UNKNOWN)
            continue
        draft = _edit_one_field(ctx, draft, field_name, direct=answer.strip() in REVIEW_FIELDS)


def _status_rows(ctx: Context, slug: str, agents: list[str] | None = None) -> list[tuple[str, str]]:
    store = PersonaStore(resolve_layout())
    rows: list[tuple[str, str]] = []
    for agent in agents if agents is not None else situation_service.get(slug).agents:
        try:
            check = store.load(agent)
        except (NotFound, InvalidInput):
            rows.append((texts.display_name(agent), "Falta crear este personaje."))
            continue
        tags = [check.persona.archetype]
        if not check.persona.params_reviewed:
            tags.append("falta que lo mires")
        rows.append((check.persona.name, " · ".join(tag for tag in tags if tag)))
    return rows


def _show_status(ctx: Context, slug: str) -> None:
    table = Table(title=Text("Personajes de este tema", style="title"), box=box.SIMPLE_HEAD, title_justify="left")
    table.add_column("Nombre", no_wrap=True)
    table.add_column("Estado")
    agents = situation_service.get(slug).agents
    for agent, (name, state) in zip(agents, _status_rows(ctx, slug, agents), strict=False):
        if state.startswith("Falta crear"):
            state_text = Text(state, style="blocked")
        else:
            state_text = Text(state)
            if state.endswith("falta que lo mires"):
                state_text.stylize("pending", len(state) - len("falta que lo mires"))
        table.add_row(Text(name, style=style_of(slug, agent)), state_text)
    ctx.console.print(table)


def generate_flow(ctx: Context, slug: str | None) -> None:
    if not ctx.require_model("generate characters"):
        return
    count = ctx.prompter.ask_int("¿Cuántos personajes quieres que cree la IA?", 1, 12, default=4)
    ctx.say(f"La IA va a inventar {count} personajes. No cierres la ventana.")
    with ctx.runtime() as runtime:
        with ctx.progress(verb="está creando personajes") as progress:
            checks = cast_service.generate(count, runtime, progress=progress)
    ctx.say(f"La IA creó {len(checks)} personajes (todavía sin mirar):")
    for check in checks:
        ctx.say(texts.SAVED_CHARACTER_LINE.format(name=check.persona.name, archetype=check.persona.archetype))
    if slug and ctx.prompter.confirm("¿Añadirlos a este tema?", default=True):
        for check in checks:
            situation_service.add_agent(slug, check.persona.slug)
        ctx.say("Añadidos al tema.")
    ctx.say(texts.GENERATE_DONE)
    try:
        ctx.prompter.read("")
    except Cancelled:
        ctx.say("Cuando quieras, míralos desde 'Mirar los personajes que faltan'.")
        return
    for position, check in enumerate(checks):
        if not review_persona(ctx, dict(check.raw), existing=True, situation_slug=slug, fresh=True):
            rest = len(checks) - position - 1
            if rest and not ctx.prompter.confirm(
                f"¿Quieres seguir mirando a los demás ({rest})? Si dices que no, los miras después en Personajes.",
                default=True,
            ):
                ctx.say("Está bien. Los demás quedan para revisar después.")
                return


def propose_flow(
    ctx: Context,
    slug: str | None,
    initial: str = "",
    on_saved: Callable[[str], None] | None = None,
) -> str | None:
    """Propose a character, save it at once, then offer the review. Returns its slug, else None.

    The character is saved (not reviewed) as soon as the AI proposes it. ``on_saved`` runs right
    after that, so a caller can keep it even if the review is left.
    """
    if not ctx.require_model("propose a character"):
        return None
    description = ctx.prompter.ask_multiline("Describe al personaje con tus palabras", initial=initial)
    if description is None:
        ctx.say("No escribiste nada. No se creó nada.")
        return None
    with ctx.runtime() as runtime:
        with ctx.progress(verb="está inventando al personaje") as progress:
            progress(1, 1, "personaje", "start")
            check = cast_service.propose_from_description(description, runtime)
    cast_service.save_new_unreviewed(dict(check.raw))
    new_slug = check.persona.slug
    ctx.say(texts.SAVED_CHARACTER.format(name=check.persona.name))
    if on_saved is not None:
        on_saved(new_slug)
    if slug and ctx.prompter.confirm("¿Añadirlo a este tema?", default=True):
        situation_service.add_agent(slug, new_slug)
    ctx.say(texts.REVIEW_AFTER_SAVE)
    review_persona(ctx, dict(check.raw), existing=True, situation_slug=slug, fresh=True)
    return new_slug


def edit_flow(ctx: Context, slug: str | None, only_unreviewed: bool = False) -> None:
    listings, warnings = cast_service.list_personas()
    for warning in plain_warnings(warnings):
        ctx.prompter.warn(warning)
    candidates = [item for item in listings if not only_unreviewed or not item.reviewed]
    if not candidates:
        ctx.say("No hay personajes que mirar." if only_unreviewed else "Todavía no tienes personajes.")
        return
    options = [
        (item.persona.slug, named(slug, item.persona.slug, item.persona.name, "" if item.reviewed else "  (falta mirarlo)"))
        for item in candidates
    ]
    chosen = ctx.prompter.choose("¿Qué personaje?", options)
    check = PersonaStore(resolve_layout()).load(validate_slug(chosen))
    review_persona(ctx, dict(check.raw), existing=True, situation_slug=slug)


def _content(draft: dict[str, Any]) -> dict[str, Any]:
    """A draft without review bookkeeping, to tell a real change from a re-submitted value."""
    return {k: v for k, v in draft.items() if k not in ("params_reviewed", "updated_at")}


def duplicate_flow(ctx: Context, slug: str | None) -> None:
    """Clone a saved character under a new name; the copy is reviewed and saved only by the review flow."""
    listings, warnings = cast_service.list_personas()
    for warning in plain_warnings(warnings):
        ctx.prompter.warn(warning)
    if not listings:
        ctx.say("Todavía no tienes personajes para copiar.")
        return
    options = [(item.persona.slug, named(slug, item.persona.slug, item.persona.name)) for item in listings]
    source = ctx.prompter.choose("¿Qué personaje copias?", options)
    source_name = persona_name(source)
    new_name = ctx.prompter.ask_line("¿Cómo se llamará el nuevo personaje?")
    draft = cast_service.duplicate_draft(source, new_name)
    ctx.say(f"El nuevo personaje se llamará '{draft['name']}'.")
    ctx.say(
        f"Haz una copia de {source_name} y cambia lo que quieras. "
        "Por ejemplo, haz que se deje convencer menos."
    )
    cast_service.save_new_unreviewed(draft)
    ctx.say(texts.SAVED_CHARACTER.format(name=draft["name"]))
    if slug and ctx.prompter.confirm("¿Añadirlo a este tema?", default=True):
        situation_service.add_agent(slug, str(draft["slug"]))
        ctx.say(texts.ADDED_TO_TOPIC_SHORT)
    ctx.say(texts.REVIEW_AFTER_SAVE)
    review_persona(ctx, draft, existing=True, situation_slug=slug, fresh=True)


def interview_flow(ctx: Context, slug: str) -> None:
    """Interview one character of the topic (a test: nothing is saved unless the user asks)."""
    from .interview_screen import interview_screen

    if not ctx.require_model("interview a character"):
        return
    store = PersonaStore(resolve_layout())
    options: list[tuple[str, str | Text]] = []
    for agent in situation_service.get(slug).agents:
        try:
            options.append((agent, named(slug, agent, store.load(agent).persona.name)))
        except (NotFound, InvalidInput):
            continue
    if not options:
        ctx.say("Este tema todavía no tiene personajes para probar.")
        return
    chosen = ctx.prompter.choose("¿A quién le haces preguntas?", options)
    original = dict(store.load(chosen).raw)
    edited = interview_screen(ctx, original, situation_slug=slug)
    if _content(edited) != _content(original) and ctx.prompter.confirm(
        "Cambiaste al personaje. ¿Quieres mirarlo y guardarlo ahora?", default=True
    ):
        review_persona(ctx, edited, existing=True, situation_slug=slug)


def pick_flow(ctx: Context, slug: str) -> None:
    situation = situation_service.get(slug)
    for agent in pick_personas(ctx, exclude=situation.agents, topic=slug):
        situation_service.add_agent(slug, agent)
        ctx.say(f"Añadido: {persona_name(agent)}")


def _create_with_ai(ctx: Context, slug: str) -> None:
    """"Crear personajes con ayuda de la IA": invent several, or describe one in your own words."""
    how = ctx.prompter.choose(
        texts.CAST_HOW_QUESTION,
        [("generar", texts.CAST_HOW_INVENT), ("crear", texts.CAST_HOW_DESCRIBE)],
        help_text=texts.HELP_BY_SCREEN["cast"],
    )
    if how == "generar":
        generate_flow(ctx, slug)
    else:
        propose_flow(ctx, slug)


# Old letters and old words keep working as hidden shortcuts (research.md 11.5).
CAST_ALIASES = {
    "g": "generar", "c": "crear", "e": "editar", "v": "revisar", "s": "elegir", "i": "entrevistar",
    "d": "duplicar", "generar": "generar", "crear": "crear", "editar": "editar", "revisar": "revisar",
    "elegir": "elegir", "entrevistar": "entrevistar", "duplicar": "duplicar",
}


def cast_screen(ctx: Context, slug: str) -> None:
    """Menu of step 2 for a topic."""
    while True:
        ctx.breadcrumb(slug, "cast")
        try:
            _show_status(ctx, slug)
            choice = guided_choice(
                ctx,
                "cast",
                [GuidedOption("ia", texts.CAST_MAKE_WITH_AI), GuidedOption("elegir", texts.CAST_USE_EXISTING)],
                [
                    GuidedOption("editar", texts.CAST_EDIT),
                    GuidedOption("revisar", texts.CAST_PENDING),
                    GuidedOption("entrevistar", texts.CAST_INTERVIEW),
                    GuidedOption("duplicar", texts.CAST_COPY),
                ],
                CAST_ALIASES,
                title=texts.CAST_TITLE,
            )
        except Cancelled as exc:
            went_back(ctx, exc)
            return
        flows = {
            "ia": lambda: _create_with_ai(ctx, slug),
            "generar": lambda: generate_flow(ctx, slug),
            "crear": lambda: propose_flow(ctx, slug),
            "editar": lambda: edit_flow(ctx, slug),
            "revisar": lambda: edit_flow(ctx, slug, only_unreviewed=True),
            "elegir": lambda: pick_flow(ctx, slug),
            "entrevistar": lambda: interview_flow(ctx, slug),
            "duplicar": lambda: duplicate_flow(ctx, slug),
        }
        try:
            guarded(ctx, flows[choice])
        except KeyboardInterrupt:
            ctx.say(texts.INTERRUPTED_LINE)
