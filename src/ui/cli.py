"""argparse CLI entry point for the debate simulator (a thin front end over ``src.services``)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager

from .. import cast_dir, cast_file, data_layout, ensure_dirs, ui
from ..config import load_config, set_cli_overrides
from ..domain.persona import (
    ALL_PARAMS,
    ARGUMENT_STYLE_ES,
    PARAM_LABELS_ES,
    Persona,
    PersonaCheck,
    check_persona,
    parse_argument_style,
)
from ..domain.relations import RelationKind, kind_label
from ..domain.stance import display_stance
from ..errors import AppError, Conflict, InvalidInput, LLMError, NotFound
from ..llm.opencode_adapter import OpencodeError
from ..logging_setup import configure_logging
from ..services import briefing as briefing_service
from ..services import cast as cast_service
from ..services import debates as debate_service
from ..services import interview as interview_service
from ..services import overrides as override_service
from ..services import relations as relation_service
from ..services import situations as situation_service
from ..services import templates as template_service
from ..services.debates import prepare_rerun
from ..services.workspace import workspace_status
from ..storage.debates import DebateStore
from ..storage.migration import MigrationReport, migrate_legacy
from ..storage.paths import safe_join, slug_from_input, validate_slug
from ..storage.personas import PersonaStore
from ..storage.situations import SituationStore

EOF_MARKER = "EOF"
MAX_AGENTS = 12

_slug_from_input = slug_from_input  # name kept for the hub and older callers


def _stdio_utf8() -> None:
    """Make stdin, stdout and stderr UTF-8 so accents survive on any Windows console."""
    for stream, errors in ((sys.stdout, "replace"), (sys.stderr, "replace"), (sys.stdin, "replace")):
        try:
            stream.reconfigure(encoding="utf-8", errors=errors)
        except (AttributeError, ValueError, OSError):
            pass


def _confirm(prompt: str) -> bool:
    """Ask a yes/no question (default no). EOF counts as no."""
    print(f"{prompt} [s/N]")
    try:
        answer = input().strip().lower()
    except EOFError:
        return False
    return answer in ("s", "si", "sí", "y", "yes")


def _count_arg(value: str) -> int:
    """argparse type for ``--count``: an integer between 1 and MAX_AGENTS."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"'{value}' no es un número entero (se esperaba entre 1 y {MAX_AGENTS})."
        ) from None
    if not 1 <= number <= MAX_AGENTS:
        raise argparse.ArgumentTypeError(
            f"el número de agentes debe estar entre 1 y {MAX_AGENTS} (recibido: {number})."
        )
    return number


def _read_block(prompt: str) -> str:
    """Read multi-line input until a line containing only EOF, or stdin ends."""
    print(prompt)
    lines: list[str] = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line.strip() == EOF_MARKER:
            break
        lines.append(line)
    return "\n".join(lines).strip()


def _read_line(prompt: str) -> str:
    print(prompt)
    try:
        return input().strip()
    except EOFError:
        return ""


def _read_edit_block(prompt: str) -> str | None:
    """Read replacement text for an edit, or None to keep the current content.

    Uses the same EOF-terminated block pattern as ``_read_block``: type the new
    content, then a line containing only ``EOF``. Submitting an empty first line
    means "keep the current content", which is the safe default for edits.
    """
    print(prompt)
    lines: list[str] = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if line.strip() == EOF_MARKER:
            break
        if not lines and not line.strip():
            return None
        lines.append(line)
    text = "\n".join(lines).strip()
    return text or None


# -- runtime and progress -----------------------------------------------------------------


def _open_runtime(model: str | None):
    """Create the LLM runtime (started lazily on the first call). Tests replace this."""
    if load_config().demo:  # --fake: nothing reaches a real model, in any command
        from ..llm.fake import demo_runtime

        return demo_runtime()
    from ..llm.opencode_adapter import OpencodeRuntime

    return OpencodeRuntime(model)


@contextmanager
def _runtime_scope(model: str | None) -> Iterator[object]:
    runtime = _open_runtime(model)
    try:
        yield runtime
    finally:
        runtime.close()


def _print_progress(index: int, total: int, label: str, phase: str) -> None:
    if phase == "start":
        print(f"[{index}/{total}] {label}: pensando...")
    elif phase == "override":
        print(f"[{index}/{total}] {label}: todo fijado por el usuario (sin llamada al modelo)")
    elif phase == "failed":
        print(ui.warn(f"[{index}/{total}] {label}: falló"))


# -- situation ------------------------------------------------------------------------------


def _print_cast_picker() -> list[str]:
    """Show the existing cast so its personas can be reused; returns their slugs in order."""
    listings, _ = cast_service.list_personas()
    if not listings:
        return []
    print("Personajes del cast que puedes reutilizar:")
    for index, item in enumerate(listings, start=1):
        tag = "" if item.reviewed else "  (sin revisar)"
        print(f"  {index}) {item.persona.slug}  {item.persona.name} ({item.persona.archetype}){tag}")
    return [item.persona.slug for item in listings]


def _resolve_agent_tokens(raw: str, cast_slugs: list[str]) -> list[str]:
    agents: list[str] = []
    for token in (t.strip() for t in raw.split(",")):
        if not token:
            continue
        if token.isdigit() and 1 <= int(token) <= len(cast_slugs):
            agents.append(cast_slugs[int(token) - 1])
        else:
            agents.append(slug_from_input(token))
    return agents


def cmd_situation_templates(args: argparse.Namespace) -> int:
    templates, warnings = template_service.list_templates()
    for warning in warnings:
        print(ui.warn(f"[template] {warning}"))
    if not templates:
        print("No hay plantillas de situación disponibles.")
        return 0
    for template in templates:
        config = template.debate_config()
        print(f"  {ui.cyan(template.slug)}  {template.title_es}: {template.description_es}")
        print(f"      roles: {', '.join(role.label_es for role in template.roles)}")
        print(
            f"      debate: {config.min_turns_per_agent} turnos por agente, {config.max_rounds} rondas, "
            f"plenario {'sí' if config.plenary else 'no'}"
        )
    print("Usa 'situation init --name <nombre> --template <slug>' para crear una situación desde una plantilla.")
    return 0


def cmd_situation_init(args: argparse.Namespace) -> int:
    ensure_dirs()
    title = args.name.strip()
    template = template_service.get_template(args.template) if args.template else None
    name = slug_from_input(title)
    overwrite = False
    if situation_service.situation_exists(title):
        if not _confirm(
            f"La situación '{name}' ya existe. ¿Sobrescribir el brief y el conocimiento privado?"
        ):
            print(ui.warn("[situation] cancelado — no se cambió nada."))
            return 1
        overwrite = True

    print(f"Inicializando la situación '{name}' en {data_layout().situation_dir(name)}")
    if template is not None:
        print(f"Plantilla '{template.slug}': {template.title_es}. Roles sugeridos (solo orientan la elección):")
        for role in template.roles:
            print(f"  - {role.label_es} (arquetipo sugerido: {role.archetype_hint})")
        print("El brief de la plantilla marca los huecos como [[texto]]; rellénalos con 'situation edit'.")
        brief = template.brief_skeleton
    else:
        brief = _read_block(
            "Pega el brief de la situación (contexto compartido para todos los agentes). "
            f"Termina con una línea que contenga solo '{EOF_MARKER}', o pulsa Ctrl+Z y luego Enter:"
        )
    if not brief:
        print(ui.error("Brief vacío — no se escribió nada."))
        return 1

    cast_slugs = _print_cast_picker()
    slugs_raw = _read_line(
        "Agentes, separados por comas (slug o número de la lista; p. ej. mara, theo):"
    )
    slugs = _resolve_agent_tokens(slugs_raw, cast_slugs)
    if not slugs:
        print(ui.error("No se proporcionaron slugs de agentes."))
        return 1

    # Written as it goes: an interruption keeps everything already confirmed.
    if template is not None:
        situation = template_service.create_from_template(template.slug, title, slugs, overwrite=overwrite)
    else:
        situation = situation_service.create(title, slugs, brief=brief, overwrite=overwrite)
    for slug in situation.agents:
        text = _read_block(
            f"Conocimiento privado para '{slug}' (solo este agente lo verá). "
            f"Termina con una línea que contenga solo '{EOF_MARKER}', o pulsa Ctrl+Z y luego Enter:"
        )
        if text:
            situation_service.set_private(name, slug, text)
        else:
            print(ui.warn(f"[situation] '{slug}' se queda sin conocimiento privado por ahora."))

    layout = data_layout()
    print(ui.success(f"[situation] '{name}' escrito:"))
    print(f"  - {layout.situation_json(name)}")
    print(f"  - {layout.brief_path(name)}")
    print("[situation] siguiente: 'cast propose' (si faltan personajes) y 'briefing build'.")
    return 0


def cmd_situation_list(args: argparse.Namespace) -> int:
    ensure_dirs()
    situations = situation_service.list_situations()
    if not situations:
        print("Aún no hay situaciones. Crea una con 'situation init --name <nombre>'.")
        return 0
    store = SituationStore(data_layout())
    for situation in situations:
        has_brief = bool(store.read_brief(situation.slug))
        has_run = situation.current_run_id is not None
        brief_status = ui.green("sí") if has_brief else ui.yellow("no")
        run_status = ui.green(situation.current_run_id) if has_run else ui.yellow("no")
        print(f"  {ui.cyan(situation.slug)}  (brief={brief_status}, briefings={run_status})")
    return 0


def cmd_situation_show(args: argparse.Namespace) -> int:
    view = situation_service.show(validate_slug(args.name))
    print(ui.c(f"# Situación: {view.situation.slug}", "bold", "cyan") + "\n")
    print(f"Agentes: {', '.join(view.situation.agents) or '(ninguno)'}\n")
    if view.brief:
        print(ui.bold("## Brief de la situación"))
        print(view.brief)
    if view.private:
        print(ui.bold("\n## Conocimiento privado"))
        for agent, text in view.private.items():
            print(ui.cyan(f"\n--- {agent} ---"))
            print(text)
    return 0


def cmd_situation_status(args: argparse.Namespace) -> int:
    status = workspace_status(validate_slug(args.name))
    print(ui.c(f"# {status.situation.title or status.situation.slug}", "bold", "cyan"))
    symbols = {"hecho": ui.green("✔ hecho"), "pendiente": ui.yellow("… pendiente"), "bloqueado": ui.c("✖ bloqueado", "red")}
    for number, step in enumerate(status.steps, start=1):
        print(f"{number}. {step.label_es:<10} {symbols[step.state]}  {step.reason_es}")
        for detail in step.details:
            print(f"     ! {detail}")
    print(f"\nSiguiente paso sugerido: {ui.bold(status.next_action.label_es)}")
    print(f"  {status.next_action.command_hint}")
    return 0


def cmd_situation_edit(args: argparse.Namespace) -> int:
    """Replace a situation's shared brief.md via the EOF-block input pattern."""
    view = situation_service.show(validate_slug(args.name))
    name = view.situation.slug
    print(ui.c(f"Editando el brief de '{name}'", "bold", "cyan"))
    if view.brief:
        print(ui.dim("--- brief actual ---"))
        print(view.brief)
    else:
        print(ui.warn("[brief] la situación no tiene brief — el reemplazo lo creará."))

    replacement = _read_edit_block(
        f"Pega el nuevo brief. Termina con una línea que contenga solo '{EOF_MARKER}'.\n"
        "Envía una línea vacía para CONSERVAR el contenido actual:"
    )
    if replacement is None:
        print(ui.warn("[situation] sin cambios."))
        return 0
    situation_service.set_brief(name, replacement)
    print(ui.success(f"[situation] brief escrito en {data_layout().brief_path(name)}"))
    return 0


def cmd_situation_private_edit(args: argparse.Namespace) -> int:
    """Replace one agent's private knowledge file via the EOF-block pattern."""
    name = validate_slug(args.situation)
    slug = validate_slug(args.agent)
    situation = situation_service.get(name)
    if slug not in situation.agents:
        situation_service.add_agent(name, slug)
        print(ui.warn(f"[private] '{slug}' no estaba en la situación; se ha añadido."))
    current = situation_service.get_private(name, slug)
    print(ui.c(f"Editando el conocimiento privado de '{slug}' en '{name}'", "bold", "cyan"))
    if current:
        print(ui.dim("--- conocimiento privado actual ---"))
        print(current)
    else:
        print(ui.warn("[private] todavía no hay texto — se creará."))

    replacement = _read_edit_block(
        "Pega el nuevo conocimiento privado. Termina con una línea que contenga solo "
        f"'{EOF_MARKER}'.\n"
        "Envía una línea vacía para CONSERVAR el contenido actual:"
    )
    if replacement is None:
        print(ui.warn("[private] sin cambios."))
        return 0
    situation_service.set_private(name, slug, replacement)
    print(ui.success(f"[private] escrito en {data_layout().private_file(name, slug)}"))
    return 0


def cmd_situation_add_agent(args: argparse.Namespace) -> int:
    situation = situation_service.add_agent(validate_slug(args.name), args.agent)
    print(ui.success(f"[situation] agentes de '{situation.slug}': {', '.join(situation.agents)}"))
    return 0


def cmd_situation_remove_agent(args: argparse.Namespace) -> int:
    situation = situation_service.remove_agent(validate_slug(args.name), args.agent)
    print(ui.success(f"[situation] agentes de '{situation.slug}': {', '.join(situation.agents) or '(ninguno)'}"))
    return 0


def cmd_situation_duplicate(args: argparse.Namespace) -> int:
    """Copy a situation (no runs, no debates, no LLM). The brief can come from a file under the data root."""
    ensure_dirs()
    brief = None
    if args.brief_file:
        target = safe_join(data_layout().root, args.brief_file)
        if not target.is_file():
            raise NotFound(f"No existe el archivo del brief: {args.brief_file}")
        try:
            brief = target.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            raise InvalidInput(f"El archivo del brief no es texto UTF-8: {args.brief_file}") from None
    copy = situation_service.duplicate(args.source, args.title, brief=brief)
    print(ui.success(f"[situation] '{copy.slug}' creada como copia de '{args.source}' (sin ejecuciones ni debates)."))
    print(f"[situation] siguiente: 'briefing build --name {copy.slug}'.")
    return 0


# -- cast ---------------------------------------------------------------------------------------


def _persona_line(persona: Persona) -> str:
    reviewed = ui.green("revisado") if persona.params_reviewed else ui.yellow("sin revisar")
    return (
        f"persuasibilidad={persona.persuasibility} asertividad={persona.assertiveness} "
        f"verbosidad={persona.verbosity} emocionalidad={persona.emotionality} "
        f"estilo={ARGUMENT_STYLE_ES[persona.argument_style]} [{reviewed}]"
    )


def cmd_cast_generate(args: argparse.Namespace) -> int:
    count = _count_arg(str(args.count))
    try:
        with _runtime_scope(args.model) as runtime:
            checks = cast_service.generate(count, runtime, progress=_print_progress)
    except LLMError as exc:
        print(ui.error(exc))
        return 1
    for check in checks:
        persona = check.persona
        print(f"[cast] {persona.slug}: {persona.name} ({persona.archetype}) {_persona_line(persona)}")
        for line in cast_service.describe_issues(check):
            print(ui.warn(f"[cast] AVISO {persona.slug}: {line}"))
    print(f"[cast] escritos {len(checks)} archivo(s) de personaje en {cast_dir()}")
    print("[cast] Los parámetros están sin revisar: usa 'cast review --slug <slug>' para confirmarlos.")
    return 0


def _read_param(label: str) -> int:
    """Ask for a 0-10 parameter until the answer is valid (empty means 5)."""
    while True:
        raw = _read_line(f"{label} 0-10 (por defecto 5):")
        if not raw:
            return 5
        try:
            value = int(raw)
        except ValueError:
            value = -1
        if 0 <= value <= 10:
            return value
        print(ui.warn(f"[cast] '{raw}' no es válido: escribe un entero entre 0 y 10."))


def _read_style() -> str:
    options = ", ".join(f"{k.value} ({v})" for k, v in ARGUMENT_STYLE_ES.items())
    while True:
        raw = _read_line(f"Estilo argumental: {options} (por defecto logical):")
        if not raw:
            return "logical"
        style = parse_argument_style(raw)
        if style is not None:
            return style.value
        print(ui.warn(f"[cast] '{raw}' no es un estilo válido."))


def cmd_cast_create(args: argparse.Namespace) -> int:
    """Interactively create one persona, field by field (no LLM)."""
    ensure_dirs()
    print(ui.c("Crear un nuevo personaje (manual, sin LLM)", "bold", "cyan"))

    raw_slug = _read_line("Slug (kebab-case, p. ej. alvaro):")
    if not raw_slug:
        print(ui.warn("[cast] cancelado — no se proporcionó slug."))
        return 1
    slug = slug_from_input(raw_slug)
    if cast_file(slug).exists():
        print(ui.error(
            f"el personaje '{slug}' ya existe — usa 'cast review --slug {slug}' para modificarlo"
        ))
        return 1

    name = _read_line("Nombre (p. ej. Alvaro Ruiz):")
    if not name:
        print(ui.warn("[cast] cancelado — el nombre es obligatorio."))
        return 1

    archetype = _read_line("Arquetipo (p. ej. ingeniero de pista):")
    if not archetype:
        print(ui.warn("[cast] cancelado — el arquetipo es obligatorio."))
        return 1

    values_raw = _read_line("Valores, separados por comas, en orden de prioridad (opcional):")
    values = [value.strip() for value in values_raw.split(",") if value.strip()]

    params: dict[str, object] = {
        "persuasibility": _read_param("Persuasibilidad"),
        "assertiveness": _read_param("Asertividad"),
        "verbosity": _read_param("Verbosidad"),
        "emotionality": _read_param("Emocionalidad"),
        "argument_style": _read_style(),
    }

    speaking_style = _read_line("Estilo al hablar (opcional):")
    red_lines_raw = _read_line("Líneas rojas, separadas por comas (opcional):")
    red_lines = [line.strip() for line in red_lines_raw.split(",") if line.strip()]
    background = _read_line("Antecedentes (opcional):")

    persona = cast_service.save_reviewed(
        {
            "slug": slug,
            "name": name,
            "archetype": archetype,
            "values": values,
            "speaking_style": speaking_style,
            "red_lines": red_lines,
            "background": background,
            **params,
        },
        overwrite=False,
    )
    print(f"[cast] {persona.slug}: {persona.name} ({persona.archetype}) {_persona_line(persona)}")
    print(ui.success(f"[cast] escrito en {cast_file(slug)}"))
    return 0


def _print_persona_summary(check: PersonaCheck) -> None:
    """Human-readable persona overview (all fields, with parameter problems flagged)."""
    persona = check.persona
    print(ui.c(f"{persona.name} ({persona.slug})", "bold", "cyan"))
    print(f"  arquetipo:        {ui.cyan(persona.archetype)}")
    print(f"  descripción:      {persona.description or '(ninguna)'}")
    print(f"  valores:          {', '.join(persona.values) or '(ninguno)'}")
    print(f"  estilo al hablar: {persona.speaking_style or '(ninguno)'}")
    print(f"  líneas rojas:     {', '.join(persona.red_lines) or '(ninguna)'}")
    print(f"  antecedentes:     {persona.background or '(ninguno)'}")
    print(f"  parámetros:       {_persona_line(persona)}")
    for line in cast_service.describe_issues(check):
        print(ui.warn(f"  ! {line}"))


def cmd_cast_list(args: argparse.Namespace) -> int:
    listings, warnings = cast_service.list_personas()
    for warning in warnings:
        print(ui.warn(f"[cast] AVISO: {warning}"))
    if not listings:
        print(f"No hay personajes en {cast_dir()}. Ejecuta 'cast generate --count N' primero.")
        return 0
    for item in listings:
        persona = item.persona
        slug = ui.c(f"{persona.slug:<20}", "cyan")
        name = ui.c(f"{persona.name:<24}", "bold")
        archetype = ui.dim(persona.archetype)
        print(f"  {slug} {name} ({archetype}) {_persona_line(persona)}")
    return 0


def cmd_cast_edit(args: argparse.Namespace) -> int:
    """Replace a persona's JSON, validated; any parameter problem rejects the replacement."""
    slug = validate_slug(args.slug)
    target = cast_file(slug)
    store = PersonaStore(data_layout())
    if not target.exists():
        print(ui.error(f"el personaje '{slug}' no se encuentra en {cast_dir()}. "
                       "Ejecuta 'cast generate' primero."))
        return 1

    print(ui.c(f"Editando el personaje '{slug}' ({target.name})", "bold", "cyan"))
    try:
        _print_persona_summary(store.load(slug))
    except AppError as exc:
        # A corrupt file must not block the repair: show the raw text and let
        # the user paste a valid replacement below.
        print(ui.warn(f"[cast] el archivo actual no se pudo analizar: {exc}"))
    print(ui.dim("--- JSON actual ---"))
    print(target.read_text(encoding="utf-8").strip())

    raw = _read_edit_block(
        "Pega el nuevo JSON del personaje. Termina con una línea que contenga solo "
        f"'{EOF_MARKER}'.\n"
        "Envía una línea vacía para CONSERVAR el personaje actual:"
    )
    if raw is None:
        print(ui.warn("[cast] sin cambios."))
        return 0

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(ui.error(f"JSON no válido: {exc}"))
        print(ui.warn("[cast] el personaje original se mantiene sin cambios."))
        return 1
    if not isinstance(payload, dict):
        print(ui.error("el JSON debe ser un objeto de personaje."))
        return 1

    if str(payload.get("slug", "")).strip() != slug:
        print(ui.error(
            f"el slug no coincide: el archivo es '{slug}' pero el JSON dice "
            f"'{payload.get('slug', '')}'."
        ))
        print(ui.warn("[cast] el personaje original se mantiene sin cambios; "
                      "mantén el slug sin cambios."))
        return 1

    try:
        cast_service.save_reviewed(payload, overwrite=True)
    except InvalidInput as exc:
        print(ui.error("falló la validación del personaje:"))
        print(exc.message_es)
        print(ui.warn("[cast] el personaje original se mantiene sin cambios."))
        return 1
    print(ui.success(f"[cast] personaje '{slug}' escrito en {target}"))
    return 0


_REVIEW_FIELDS: tuple[str, ...] = (
    "name", "archetype", "description", "values", "speaking_style", "red_lines",
    "background", *ALL_PARAMS,
)
_FIELD_LABELS: dict[str, str] = {
    "name": "nombre", "archetype": "arquetipo", "description": "descripción", "values": "valores (separa con ;)",
    "speaking_style": "estilo al hablar", "red_lines": "líneas rojas (separa con ;)", "background": "antecedentes",
    **PARAM_LABELS_ES,
}


def _review_loop(draft: dict[str, object], existing: bool) -> int:
    """Edit a persona draft field by field and save it only when every value is valid."""
    slug = str(draft.get("slug", ""))
    while True:
        check = check_persona(draft)
        print(ui.c(f"\nRevisión del personaje '{slug}'", "bold", "cyan"))
        for field_name in _REVIEW_FIELDS:
            value = draft.get(field_name, check.persona.model_dump(mode="json").get(field_name))
            if isinstance(value, list):
                value = "; ".join(str(v) for v in value)
            note = ""
            if field_name in check.defaulted_fields:
                note = "  (por defecto; confírmalo o cámbialo)"
            if any(issue.field == field_name for issue in check.issues):
                value = ui.yellow(value)
            print(f"  {field_name:<15} {_FIELD_LABELS[field_name]}: {value}{note}")
        for line in cast_service.describe_issues(check):
            print(ui.warn(f"  ! {line}"))

        answer = _read_line("Campo a editar (su nombre), 'ok' para guardar, 'q' para cancelar:")
        if answer in ("q", ""):
            print(ui.warn("[cast] revisión cancelada — no se guardó nada."))
            return 1
        if answer == "ok":
            # Values the user saw and confirmed with 'ok' are the ones saved.
            confirmed = dict(draft)
            for name in check.defaulted_fields:
                confirmed[name] = check.persona.model_dump(mode="json")[name]
            if existing and not _confirm(f"¿Guardar los cambios en cast/{slug}.json?"):
                continue
            try:
                cast_service.save_reviewed(confirmed, overwrite=existing)
            except (InvalidInput, Conflict) as exc:
                print(ui.warn(exc.message_es))
                continue
            print(ui.success(f"[cast] personaje '{slug}' guardado y revisado."))
            return 0
        if answer not in _REVIEW_FIELDS:
            print(ui.warn(f"[cast] campo desconocido: '{answer}'."))
            continue
        new_value = _read_line(f"Nuevo valor para {answer} ({_FIELD_LABELS[answer]}):")
        try:
            draft = cast_service.edit_field(draft, answer, new_value)
        except InvalidInput as exc:
            print(ui.warn(exc.message_es))


def cmd_cast_propose(args: argparse.Namespace) -> int:
    """Describe a character in free text; the LLM proposes every field; you review and save."""
    ensure_dirs()
    description = _read_block(
        "Describe al personaje con tus palabras. "
        f"Termina con una línea que contenga solo '{EOF_MARKER}', o pulsa Ctrl+Z y luego Enter:"
    )
    if not description:
        print(ui.warn("[cast] cancelado — descripción vacía."))
        return 1
    try:
        with _runtime_scope(args.model) as runtime:
            check = cast_service.propose_from_description(description, runtime)
    except LLMError as exc:
        print(ui.error(exc))
        return 1
    print(ui.success(f"[cast] propuesta lista: '{check.persona.slug}' (aún NO guardada)."))
    return _review_loop(dict(check.raw), existing=False)


def cmd_cast_duplicate(args: argparse.Namespace) -> int:
    """Clone a persona under a new name and slug. Saved NOT reviewed; run 'cast review' next."""
    ensure_dirs()
    draft = cast_service.duplicate_draft(args.slug, args.name, new_slug=args.new_slug)
    persona = cast_service.save_duplicate_unreviewed(draft)
    print(ui.success(f"[cast] '{persona.slug}' creado como copia de '{args.slug}' (sin revisar)."))
    print(f"[cast] cambia lo que quieras con 'cast review --slug {persona.slug}'.")
    return 0


def cmd_cast_review(args: argparse.Namespace) -> int:
    """Review the parameters of a saved persona and mark it as reviewed."""
    slug = validate_slug(args.slug)
    check = PersonaStore(data_layout()).load(slug)
    draft = dict(check.raw)
    return _review_loop(draft, existing=True)


def _read_interview_questions() -> list[str]:
    """Up to three questions, one per line; an empty line ends the list."""
    questions: list[str] = []
    for number in range(1, interview_service.MAX_QUESTIONS + 1):
        question = _read_line(f"Pregunta {number} de {interview_service.MAX_QUESTIONS} (línea vacía = terminar):")
        if not question:
            break
        questions.append(question)
    return questions


def cmd_cast_interview(args: argparse.Namespace) -> int:
    """Ask 1-3 test questions to a saved persona. Not a debate: nothing is saved without --save-log."""
    slug = validate_slug(args.slug)
    draft = dict(PersonaStore(data_layout()).load(slug).raw)
    context = None
    if args.situation:
        context = interview_service.build_context(validate_slug(args.situation), slug)
    questions = list(args.question or [])
    if not questions:
        questions = _read_interview_questions()
    print(ui.dim("Entrevista de prueba: no cuenta como debate y no se guarda salvo que lo pidas."))
    with _runtime_scope(args.model) as runtime:
        answers = interview_service.run_interview(
            draft, questions, runtime, context, interview_service.limits_for(context), _print_progress
        )
    persona = interview_service.check_draft(draft).persona
    for number, answer in enumerate(answers, start=1):
        print(ui.bold(f"Pregunta {number}: {answer.question}"))
        if answer.status == "failed":
            print(ui.warn(f"  Sin respuesta: {answer.error}"))
            continue
        print(f"  {answer.answer}")
        print(ui.dim(f"  Longitud: {answer.length} / {answer.max_chars} caracteres"))
        if answer.red_line is not None:
            detail = f"línea roja {answer.red_line.index}: {answer.red_line.text}" if answer.red_line.index else "línea roja (número no válido)"
            print(ui.yellow(f"  ⚑ {detail}"))
    print(ui.bold(f"Personaje '{persona.slug}' (borrador): ") + _persona_line(persona))
    for number, line in enumerate(persona.red_lines, start=1):
        print(f"  línea roja {number}: {line}")
    if args.save_log:
        path = interview_service.save_log(draft, answers, context, model=args.model)
        print(ui.success(f"Registro guardado en {path}"))
    return 0 if any(answer.status == "ok" for answer in answers) else 1


# -- overrides -------------------------------------------------------------------------------------


def cmd_override_show(args: argparse.Namespace) -> int:
    overrides = override_service.get_overrides(validate_slug(args.situation))
    if not overrides.agents:
        print("No hay overrides en esta situación.")
        return 0
    for agent, item in sorted(overrides.agents.items()):
        stance = display_stance(item.stance) if item.stance else "-"
        confidence = item.confidence if item.confidence is not None else "-"
        print(f"  {agent}: postura={stance} confianza={confidence} opinión={item.opinion or '-'}")
    return 0


def cmd_override_set(args: argparse.Namespace) -> int:
    item = override_service.set_override(
        validate_slug(args.situation),
        validate_slug(args.agent),
        stance=args.stance,
        confidence=args.confidence,
        opinion=args.opinion,
    )
    print(ui.success(
        f"[override] {args.agent}: postura={item.stance or '-'} "
        f"confianza={item.confidence if item.confidence is not None else '-'} "
        f"opinión={'fijada' if item.opinion else '-'}"
    ))
    return 0


def cmd_override_clear(args: argparse.Namespace) -> int:
    override_service.clear_override(validate_slug(args.situation), validate_slug(args.agent), args.field)
    print(ui.success(f"[override] limpiado para '{args.agent}'."))
    return 0


# -- relations ---------------------------------------------------------------------------------------


def _print_relation(relation) -> None:
    note = f"  «{relation.note}»" if relation.note else ""
    origin = "IA" if relation.origin == "llm" else "tú"
    print(f"  {relation.source} {kind_label(relation.kind)} {relation.target}{note}  ({origin})")


def cmd_relation_show(args: argparse.Namespace) -> int:
    situation = validate_slug(args.situation)
    stored = relation_service.get_relations(situation)
    active = stored.active(situation_service.get(situation).agents)
    if not active:
        print("No hay relaciones en esta situación.")
    for relation in active.relations:
        _print_relation(relation)
    inactive = len(stored.relations) - len(active.relations)
    if inactive:
        print(ui.dim(f"{inactive} relación(es) con agentes retirados se conservan en disco (inactivas)."))
    return 0


def cmd_relation_set(args: argparse.Namespace) -> int:
    relation = relation_service.set_relation(
        validate_slug(args.situation),
        validate_slug(args.source),
        validate_slug(args.target),
        args.kind,
        args.note or "",
    )
    print(ui.success(f"[relation] {relation.source} {kind_label(relation.kind)} {relation.target}"))
    return 0


def cmd_relation_clear(args: argparse.Namespace) -> int:
    situation = validate_slug(args.situation)
    if args.all:
        removed = relation_service.clear_all(situation)
        print(ui.success(f"[relation] quitadas {removed} relación(es)."))
        return 0
    if not (args.source and args.target):
        print(ui.error("indica --from y --to, o --all."))
        return 2
    if relation_service.clear_relation(situation, validate_slug(args.source), validate_slug(args.target)):
        print(ui.success(f"[relation] quitada {args.source} -> {args.target}."))
    else:
        print(ui.warn(f"[relation] no había relación {args.source} -> {args.target}."))
    return 0


def cmd_relation_propose(args: argparse.Namespace) -> int:
    """Ask the model for relations. They are saved only with --accept (never over a user relation)."""
    situation = validate_slug(args.situation)
    with _runtime_scope(args.model) as runtime:
        proposals, warnings = relation_service.propose_relations(situation, runtime)
    for warning in warnings:
        print(ui.warn(warning))
    if not proposals:
        print("La IA no propuso ninguna relación nueva.")
        return 0
    for relation in proposals:
        _print_relation(relation)
    if args.accept:
        saved = relation_service.accept_proposals(situation, proposals)
        print(ui.success(f"[relation] guardadas {len(saved)} relación(es) propuestas por la IA."))
    else:
        print(ui.dim("Nada se guardó. Repite con --accept para guardarlas."))
    return 0


# -- briefing ---------------------------------------------------------------------------------------


def _briefing_line(agent: str, briefing) -> str:
    if not briefing.ok:
        return f"{agent}: FALLIDO — {briefing.error}"
    sources = ", ".join(f"{k}={v.value}" for k, v in briefing.sources.items())
    reviewed = "revisado" if briefing.reviewed else "sin revisar"
    return (
        f"{agent}: postura inicial '{display_stance(briefing.initial_stance)}' "
        f"confianza={briefing.initial_confidence} [{reviewed}] ({sources})"
    )


def _print_build_report(report) -> int:
    for agent in report.built + report.from_overrides:
        print(f"[briefing] {_briefing_line(agent, report.briefing_set.briefings[agent])}")
    for agent, error in report.failed.items():
        kept = " (se conserva el briefing anterior)" if agent in report.kept else ""
        print(ui.warn(f"[briefing] AVISO: falló el briefing de '{agent}'{kept}: {error}"))
    if report.failed and not report.draft:
        print(ui.warn(
            "[briefing] Reintenta con 'briefing build --situation <s> --agents "
            f"{','.join(report.failed)}'."
        ))
    if report.draft:
        print(ui.warn(
            f"[briefing] AVISO: la ejecución {report.run_id} quedó como borrador porque fallaron "
            f"los briefings de {', '.join(report.failed)}; sigue activa la ejecución "
            f"{report.previous_run_id}. Repite 'briefing build --situation <s> --new-run' para reintentar."
        ))
    elif not report.switched:
        keep = (
            f"sigue activa la ejecución {report.previous_run_id}"
            if report.previous_run_id
            else "todavía no hay una ejecución activa"
        )
        print(ui.warn(
            f"[briefing] AVISO: la ejecución {report.run_id} no se activó porque ningún briefing "
            f"salió bien; {keep}. Corrige el problema y repite el comando."
        ))
    print(f"[briefing] ejecución {report.run_id}: {len(report.briefing_set.briefings)} briefing(s) guardado(s)")
    return 1 if report.failed else 0


def cmd_briefing_build(args: argparse.Namespace) -> int:
    situation = validate_slug(args.situation)
    agents = (
        [validate_slug(a.strip()) for a in args.agents.split(",") if a.strip()]
        if args.agents
        else None
    )
    new_run = bool(getattr(args, "new_run", False))
    if not new_run and agents is None and not getattr(args, "yes", False):
        try:
            existing = briefing_service.load_current_briefings(situation)
        except NotFound:
            existing = None
        if existing is not None and any(b.reviewed for b in existing.briefings.values()):
            if not _confirm("Ya hay briefings revisados. ¿Regenerarlos y perder la revisión?"):
                print(ui.warn("[briefing] cancelado — no se cambió nada."))
                return 1
    try:
        with _runtime_scope(args.model) as runtime:
            if new_run:
                report = prepare_rerun(situation, runtime, progress=_print_progress)
            else:
                report = briefing_service.build_briefings(
                    situation, runtime, progress=_print_progress, agents=agents
                )
    except OpencodeError as exc:
        print(ui.error(str(exc)))
        return 1
    return _print_build_report(report)


def cmd_briefing_show(args: argparse.Namespace) -> int:
    situation = validate_slug(args.situation)
    briefing_set = briefing_service.load_current_briefings(situation)
    print(f"Situación: {situation} (ejecución {briefing_set.run_id})")
    for agent, briefing in briefing_set.briefings.items():
        print("\n" + "=" * 60)
        print(_briefing_line(agent, briefing))
        if briefing.ok:
            print(f"Opinión: {briefing.opinion}")
    return 0


def cmd_briefing_accept(args: argparse.Namespace) -> int:
    situation = validate_slug(args.situation)
    if args.agent:
        agents = [validate_slug(args.agent)]
    else:
        agents = list(briefing_service.load_current_briefings(situation).briefings)
    for agent in agents:
        briefing_service.accept(situation, agent)
        print(ui.success(f"[briefing] '{agent}' aceptado."))
    return 0


def cmd_briefing_review(args: argparse.Namespace) -> int:
    situation = validate_slug(args.situation)
    briefing_set = briefing_service.load_current_briefings(situation)
    agents = [validate_slug(args.agent)] if args.agent else list(briefing_set.briefings)
    for agent in agents:
        while True:
            briefing = briefing_service.review_get(situation, agent)
            print(ui.c(f"\n--- {agent} ---", "bold", "cyan"))
            print(_briefing_line(agent, briefing))
            if briefing.ok:
                print(f"Opinión: {briefing.opinion}")
            answer = _read_line(
                "a) aceptar  e) editar opinión  p) cambiar postura  c) cambiar confianza  "
                "g) regenerar  s) siguiente  q) salir:"
            ).lower()
            try:
                if answer == "a":
                    briefing_service.accept(situation, agent)
                    break
                if answer == "e":
                    text = _read_block(f"Nueva opinión (termina con '{EOF_MARKER}'):")
                    if text:
                        briefing_service.review_update(situation, agent, opinion=text)
                elif answer == "p":
                    briefing_service.review_update(
                        situation, agent, stance=_read_line("Nueva postura (a favor / en contra / abstencion):")
                    )
                elif answer == "c":
                    raw = _read_line("Nueva confianza (0-100):")
                    try:
                        value = int(raw)
                    except ValueError:
                        print(ui.warn(f"[briefing] '{raw}' no es un entero."))
                        continue
                    briefing_service.review_update(situation, agent, confidence=value)
                elif answer == "g":
                    with _runtime_scope(None) as runtime:
                        report = briefing_service.regenerate_agent(
                            situation, agent, runtime, progress=_print_progress
                        )
                    _print_build_report(report)
                elif answer == "s":
                    break
                elif answer in ("q", ""):
                    return 0
                else:
                    print(ui.warn("[briefing] opción no reconocida."))
            except AppError as exc:
                print(ui.warn(exc.message_es))
    return 0


# -- debate and transcripts ---------------------------------------------------------------------------


def _debate_settings(args: argparse.Namespace) -> dict[str, object]:
    return {
        "min_turns_per_agent": getattr(args, "min_turns", None),
        "max_rounds": getattr(args, "max_rounds", None),
        "plenary": True if getattr(args, "plenary", False) else None,
        "max_parallel_pairs": getattr(args, "parallel", None),
        "min_turns_before_early_end": getattr(args, "early_end_after", None),
    }


def _debate_runtime(args: argparse.Namespace):
    """The real runtime, or the canned demo runtime with ``--fake`` (``_open_runtime`` decides)."""
    return _open_runtime(getattr(args, "model", None))


def _start_and_render(prepared, args: argparse.Namespace) -> int:
    """Confirm if needed, run the debate with the plain renderer, return the exit code."""
    from .plain import run_plain

    if prepared.unreviewed and not getattr(args, "yes", False):
        print(ui.warn(
            f"Los briefings de {', '.join(prepared.unreviewed)} no están revisados "
            "(se pueden revisar con 'briefing review')."
        ))
        if not _confirm("¿Iniciar el debate sin revisarlos?"):
            print(ui.warn("[debate] cancelado — no se inició el debate."))
            return 1
    if prepared.record.config.max_parallel_pairs > 1:
        print(ui.warn("[debate] AVISO: --parallel todavía no está implementado; las parejas se ejecutan en serie."))
    interactive = sys.stdin.isatty() and not getattr(args, "no_input", False)
    runtime = _debate_runtime(args)
    try:
        runner = debate_service.start_debate(prepared, runtime)
        return run_plain(runner, interactive=interactive)
    finally:
        runtime.close()


def cmd_debate_run(args: argparse.Namespace) -> int:
    situation = validate_slug(args.situation)
    prepared = debate_service.prepare_debate(
        situation, _debate_settings(args), model=getattr(args, "model", None)
    )
    return _start_and_render(prepared, args)


def cmd_debate_rerun(args: argparse.Namespace) -> int:
    """New run from the current personas, then a new debate (the old debates stay)."""
    situation = validate_slug(args.situation)
    runtime = _debate_runtime(args)
    try:
        report = debate_service.rerun(situation, runtime, progress=_print_progress)
    except OpencodeError as exc:
        print(ui.error(str(exc)))
        return 1
    finally:
        runtime.close()
    if _print_build_report(report):
        print(ui.warn("[debate] re-ejecución incompleta: corrige los briefings fallidos antes de debatir."))
        return 1
    prepared = debate_service.prepare_debate(
        situation, _debate_settings(args), model=getattr(args, "model", None)
    )
    return _start_and_render(prepared, args)


def cmd_debate_list(args: argparse.Namespace) -> int:
    summaries = debate_service.list_debates(getattr(args, "situation", None))
    if not summaries:
        print("No hay debates guardados.")
        return 0
    for item in summaries:
        tag = "  (formato antiguo)" if item.legacy else ("  [DEMO]" if item.demo else "")
        print(f"  {item.ref}  [{item.situation}]  {item.status_es} · {item.outcome}{tag}")
    return 0


def cmd_debate_replay(args: argparse.Namespace) -> int:
    """Replay a saved debate from its event log. Never starts a runtime."""
    from pydantic import ValidationError

    from ..engine.replay import describe_event, event_names, render_view

    ref = args.ref
    try:
        data = debate_service.load_for_replay(ref, getattr(args, "situation", None))
    except (json.JSONDecodeError, ValidationError) as exc:
        print(ui.error(f"el archivo de replay no es una transcripción válida: {exc}"))
        return 1
    if data.kind == "legacy":
        print(data.text)
        return 0
    assert data.view is not None
    if getattr(args, "export", None) == "md":
        print(render_view(data.view))
        return 0
    if not data.events:
        print(render_view(data.view))
        return 0
    names = event_names(data.events)
    pairs: dict[str, tuple[str, str]] = {}
    step = getattr(args, "step", False) and sys.stdin.isatty()
    for event in data.events:
        line = describe_event(event, names, pairs)
        if line is None:
            continue
        print(line)
        if step:
            try:
                if _read_line("[Enter = siguiente, q = salir]") == "q":
                    break
            except KeyboardInterrupt:
                break
    return 0


def cmd_debate_compare(args: argparse.Namespace) -> int:
    """Print the differences between two v2 debates of one situation. Read-only: no model, no file."""
    import shutil

    from .console import agent_styles, make_console
    from .render import comparison_tables

    comparison = debate_service.compare_debates(getattr(args, "situation", None), args.ref_a, args.ref_b)
    console = make_console(plain=True, width=max(shutil.get_terminal_size((100, 24)).columns, 100))
    for renderable in comparison_tables(comparison, agent_styles(comparison.names), show_all=args.all):
        console.print(renderable)
    return 0


def cmd_debate(args: argparse.Namespace) -> int:
    """Legacy form: ``debate --situation S [--replay F]`` (deprecated; use the subcommands)."""
    replay = getattr(args, "replay", None)
    if replay:
        args.ref = replay
        return cmd_debate_replay(args)
    if getattr(args, "situation", None):
        return cmd_debate_run(args)
    print(ui.error("indica un subcomando: run, rerun, list, replay o compare (ver 'debate --help')."))
    return 2


def cmd_transcript_show(args: argparse.Namespace) -> int:
    situation = validate_slug(args.situation)
    store = DebateStore(data_layout())
    target = store.find_latest_legacy(situation)
    if target is not None:
        print(store.load_legacy(target).transcript_md)
        return 0
    records = store.list_records(situation)
    if records:
        args.ref = records[-1].debate_id
        args.export = "md"
        return cmd_debate_replay(args)
    print(ui.error(f"no hay debate guardado para la situación '{situation}'."))
    return 1


def cmd_transcript_list(args: argparse.Namespace) -> int:
    return cmd_debate_list(argparse.Namespace(situation=None))


# -- migration ---------------------------------------------------------------------------------------


def _print_migration(report: MigrationReport, stream, writing: bool | None = None) -> None:
    """Print what a migration does. ``writing`` overrides the wording of a dry-run plan.

    The automatic migration prints its dry-run plan and then really writes, so it passes
    ``writing=True`` to avoid the conditional "se añadirían" for a real write.
    """
    will_write = (not report.dry_run) if writing is None else writing
    verb = "se añaden" if will_write else "se añadirían"
    for item in report.migrated:
        print(
            f"[migración] situación '{item.slug}': {verb} {len(item.files)} archivo(s) nuevo(s) "
            "(los archivos antiguos no se tocan).",
            file=stream,
        )
        for note in item.notes:
            print(f"[migración]   nota: {note}", file=stream)
    for warning in report.warnings:
        print(ui.warn(f"[migración] AVISO: {warning}"), file=stream)


def cmd_migrate(args: argparse.Namespace) -> int:
    report = migrate_legacy(data_layout(), dry_run=args.dry_run)
    _print_migration(report, sys.stdout)
    if not report.migrated:
        print("No hay situaciones antiguas que migrar.")
    elif not args.dry_run:
        print(ui.success(f"[migración] {len(report.migrated)} situación(es) migrada(s)."))
    return 0


def _auto_migrate() -> None:
    """Migrate legacy situations at app start, after saying what will happen (stderr)."""
    layout = data_layout()
    plan = migrate_legacy(layout, dry_run=True)
    if not plan.pending:
        return
    _print_migration(plan, sys.stderr, writing=True)
    migrate_legacy(layout, dry_run=False)


# -- parser -----------------------------------------------------------------------------------------------


class SpanishParser(argparse.ArgumentParser):
    """An ``ArgumentParser`` whose help headings and ``-h`` text are in Spanish (G07).

    Sub-parsers are created with the class of their parent, so every ``--help`` screen uses it.
    """

    def __init__(self, *args: object, **kwargs: object):
        kwargs.setdefault("add_help", False)
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._positionals.title = "argumentos posicionales"
        self._optionals.title = "opciones"
        self.add_argument("-h", "--help", action="help", default=argparse.SUPPRESS, help="muestra esta ayuda y sale")


def build_parser() -> argparse.ArgumentParser:
    parser = SpanishParser(
        prog="main.py",
        description="Simulador de debates con IA: discusiones multiagente dirigidas por un moderador.",
    )
    parser.add_argument("--data-root", default=None,
                        help="carpeta de datos (por defecto: ARGSIM_HOME o la raíz del repositorio)")
    parser.add_argument("--log-level", default=None,
                        help="nivel de log (DEBUG, INFO, WARNING...; por defecto: ARGSIM_LOG_LEVEL o INFO)")
    parser.add_argument("--plain", action="store_true",
                        help="modo texto sin colores ni paneles (también se usa si no hay terminal)")
    parser.add_argument("--fake", action="store_true",
                        help="MODO DEMO sin conexión: simula TODAS las llamadas al modelo (elenco, briefings, debate, "
                             "votos). Los datos guardados llevan model=demo")
    parser.add_argument("--model", default=None, dest="global_model", metavar="MODELO",
                        help="id del modelo (por defecto: OPENCODE_MODEL o opencode-go/deepseek-v4.1-flash)")
    sub = parser.add_subparsers(dest="command", required=False)

    p_situation = sub.add_parser("situation", help="crear e inspeccionar situaciones")
    situation_sub = p_situation.add_subparsers(dest="situation_command", required=True)
    p_init = situation_sub.add_parser("init", help="crear una situación de forma interactiva")
    p_init.add_argument("--name", required=True)
    p_init.add_argument("--template", default=None, metavar="SLUG",
                        help="empezar desde una plantilla incluida (ver 'situation templates')")
    p_init.set_defaults(func=cmd_situation_init)
    p_templates = situation_sub.add_parser("templates", help="listar las plantillas de situación incluidas")
    p_templates.set_defaults(func=cmd_situation_templates)
    p_list = situation_sub.add_parser("list", help="listar situaciones")
    p_list.set_defaults(func=cmd_situation_list)
    p_show = situation_sub.add_parser("show", help="mostrar los archivos de una situación")
    p_show.add_argument("--name", required=True)
    p_show.set_defaults(func=cmd_situation_show)
    p_status = situation_sub.add_parser(
        "status", help="estado de los 5 pasos (situación, cast, briefing, debate, resultado)"
    )
    p_status.add_argument("--name", required=True)
    p_status.set_defaults(func=cmd_situation_status)
    p_edit = situation_sub.add_parser("edit", help="reemplazar el brief compartido de una situación")
    p_edit.add_argument("--name", required=True)
    p_edit.set_defaults(func=cmd_situation_edit)
    p_add = situation_sub.add_parser("add-agent", help="añadir un agente a una situación")
    p_add.add_argument("--name", required=True)
    p_add.add_argument("--agent", required=True, help="slug del agente")
    p_add.set_defaults(func=cmd_situation_add_agent)
    p_remove = situation_sub.add_parser("remove-agent", help="quitar un agente de una situación")
    p_remove.add_argument("--name", required=True)
    p_remove.add_argument("--agent", required=True, help="slug del agente")
    p_remove.set_defaults(func=cmd_situation_remove_agent)
    p_dup_s = situation_sub.add_parser(
        "duplicate", help="copiar una situación (brief, textos privados, overrides y relaciones; sin debates)"
    )
    p_dup_s.add_argument("--from", required=True, dest="source", help="slug de la situación original")
    p_dup_s.add_argument("--title", required=True, help="nombre de la copia")
    p_dup_s.add_argument("--brief-file", default=None, dest="brief_file",
                         help="archivo (dentro de la carpeta de datos) con un brief nuevo para la copia")
    p_dup_s.set_defaults(func=cmd_situation_duplicate)
    p_private = situation_sub.add_parser(
        "private", help="editar el conocimiento privado por agente de una situación"
    )
    private_sub = p_private.add_subparsers(dest="private_command", required=True)
    p_private_edit = private_sub.add_parser(
        "edit", help="reemplazar el archivo de conocimiento privado de un agente"
    )
    p_private_edit.add_argument("--situation", required=True)
    p_private_edit.add_argument("--agent", required=True, help="slug del agente")
    p_private_edit.set_defaults(func=cmd_situation_private_edit)

    p_cast = sub.add_parser("cast", help="gestionar el cast de personajes")
    cast_sub = p_cast.add_subparsers(dest="cast_command", required=True)
    p_gen = cast_sub.add_parser("generate", help="generar personajes que chocan mediante el LLM")
    p_gen.add_argument("--count", type=_count_arg, default=4,
                       help=f"número de personajes (1-{MAX_AGENTS}, por defecto 4)")
    p_gen.add_argument("--model", default=None,
                       help="id del modelo (por defecto: OPENCODE_MODEL o opencode-go/deepseek-v4.1-flash)")
    p_gen.set_defaults(func=cmd_cast_generate)
    p_propose = cast_sub.add_parser(
        "propose", help="describir un personaje; el LLM propone todos los campos y tú los revisas"
    )
    p_propose.add_argument("--model", default=None)
    p_propose.set_defaults(func=cmd_cast_propose)
    p_review = cast_sub.add_parser("review", help="revisar y confirmar los parámetros de un personaje")
    p_review.add_argument("--slug", required=True)
    p_review.set_defaults(func=cmd_cast_review)
    p_cast_create = cast_sub.add_parser(
        "create", help="crear un personaje manualmente, campo a campo (sin LLM)"
    )
    p_cast_create.set_defaults(func=cmd_cast_create)
    p_cast_list = cast_sub.add_parser("list", help="listar personajes y su estado de revisión")
    p_cast_list.set_defaults(func=cmd_cast_list)
    p_cast_interview = cast_sub.add_parser(
        "interview", help="entrevista de prueba a un personaje (1-3 preguntas; no es un debate)"
    )
    p_cast_interview.add_argument("--slug", required=True)
    p_cast_interview.add_argument("--situation", default=None,
                                  help="darle el contexto de esta situación (brief, su texto privado y su briefing)")
    p_cast_interview.add_argument("--question", action="append", default=None, metavar="TEXTO",
                                  help="una pregunta (de 1 a 3 veces); sin ella se piden por teclado")
    p_cast_interview.add_argument("--save-log", action="store_true", dest="save_log",
                                  help="guardar un registro corto en interviews/<personaje>/")
    p_cast_interview.add_argument("--model", default=None)
    p_cast_interview.set_defaults(func=cmd_cast_interview)
    p_cast_dup = cast_sub.add_parser(
        "duplicate", help="copiar un personaje con otro nombre (queda sin revisar; sin LLM)"
    )
    p_cast_dup.add_argument("--slug", required=True, help="slug del personaje original")
    p_cast_dup.add_argument("--name", required=True, help="nombre del nuevo personaje")
    p_cast_dup.add_argument("--new-slug", default=None, dest="new_slug", help="slug de la copia (por defecto, del nombre)")
    p_cast_dup.set_defaults(func=cmd_cast_duplicate)
    p_cast_edit = cast_sub.add_parser("edit", help="reemplazar el JSON de un personaje (validado)")
    p_cast_edit.add_argument("--slug", required=True)
    p_cast_edit.set_defaults(func=cmd_cast_edit)

    p_override = sub.add_parser(
        "override", help="fijar por situación la postura, confianza u opinión de un personaje"
    )
    override_sub = p_override.add_subparsers(dest="override_command", required=True)
    p_ov_show = override_sub.add_parser("show", help="mostrar los overrides de una situación")
    p_ov_show.add_argument("--situation", required=True)
    p_ov_show.set_defaults(func=cmd_override_show)
    p_ov_set = override_sub.add_parser("set", help="fijar uno o más campos de un agente")
    p_ov_set.add_argument("--situation", required=True)
    p_ov_set.add_argument("--agent", required=True)
    p_ov_set.add_argument("--stance", default=None, help="a favor | en contra | abstencion")
    p_ov_set.add_argument("--confidence", type=int, default=None, help="0-100")
    p_ov_set.add_argument("--opinion", default=None)
    p_ov_set.set_defaults(func=cmd_override_set)
    p_ov_clear = override_sub.add_parser("clear", help="quitar un override (o todos los de un agente)")
    p_ov_clear.add_argument("--situation", required=True)
    p_ov_clear.add_argument("--agent", required=True)
    p_ov_clear.add_argument("--field", default=None, choices=["stance", "confidence", "opinion"])
    p_ov_clear.set_defaults(func=cmd_override_clear)

    p_relation = sub.add_parser(
        "relation", help="relaciones dirigidas entre los personajes de una situación (opcionales)"
    )
    relation_sub = p_relation.add_subparsers(dest="relation_command", required=True)
    p_rel_show = relation_sub.add_parser("show", help="mostrar las relaciones de una situación")
    p_rel_show.add_argument("--situation", required=True)
    p_rel_show.set_defaults(func=cmd_relation_show)
    p_rel_set = relation_sub.add_parser("set", help="fijar la relación de un personaje hacia otro")
    p_rel_set.add_argument("--situation", required=True)
    p_rel_set.add_argument("--from", dest="source", required=True, help="quien tiene la relación")
    p_rel_set.add_argument("--to", dest="target", required=True, help="hacia quién")
    p_rel_set.add_argument("--kind", required=True, choices=[kind.value for kind in RelationKind])
    p_rel_set.add_argument("--note", default=None, help="matiz opcional (máximo 300 caracteres)")
    p_rel_set.set_defaults(func=cmd_relation_set)
    p_rel_clear = relation_sub.add_parser("clear", help="quitar una relación (o todas)")
    p_rel_clear.add_argument("--situation", required=True)
    p_rel_clear.add_argument("--from", dest="source", default=None)
    p_rel_clear.add_argument("--to", dest="target", default=None)
    p_rel_clear.add_argument("--all", action="store_true", help="quitar todas las relaciones activas")
    p_rel_clear.set_defaults(func=cmd_relation_clear)
    p_rel_propose = relation_sub.add_parser("propose", help="proponer relaciones con la IA (no pisa las tuyas)")
    p_rel_propose.add_argument("--situation", required=True)
    p_rel_propose.add_argument("--accept", action="store_true", help="guardar las propuestas")
    p_rel_propose.add_argument("--model", default=None)
    p_rel_propose.set_defaults(func=cmd_relation_propose)

    p_briefing = sub.add_parser("briefing", help="construir y revisar los briefings por agente")
    briefing_sub = p_briefing.add_subparsers(dest="briefing_command", required=True)
    p_build = briefing_sub.add_parser("build", help="generar los briefings de una situación")
    p_build.add_argument("--situation", required=True)
    p_build.add_argument("--agents", default=None,
                         help="slugs separados por comas (por defecto: todos los de la situación)")
    p_build.add_argument("--model", default=None)
    p_build.add_argument("--new-run", action="store_true",
                         help="re-ejecutar: nueva ejecución con los personajes actuales (conserva las anteriores)")
    p_build.add_argument("--yes", action="store_true", help="no pedir confirmación al regenerar")
    p_build.set_defaults(func=cmd_briefing_build)
    p_show_b = briefing_sub.add_parser("show", help="mostrar los briefings de la ejecución actual")
    p_show_b.add_argument("--situation", required=True)
    p_show_b.set_defaults(func=cmd_briefing_show)
    p_rev = briefing_sub.add_parser("review", help="revisar y editar los briefings uno a uno")
    p_rev.add_argument("--situation", required=True)
    p_rev.add_argument("--agent", default=None)
    p_rev.set_defaults(func=cmd_briefing_review)
    p_acc = briefing_sub.add_parser("accept", help="marcar briefings como revisados sin cambios")
    p_acc.add_argument("--situation", required=True)
    p_acc.add_argument("--agent", default=None, help="por defecto: todos")
    p_acc.set_defaults(func=cmd_briefing_accept)

    p_debate = sub.add_parser(
        "debate", help="ejecutar, repetir, listar o reproducir debates (rondas de discusiones privadas)"
    )
    # Deprecated flat form: `debate --situation S [--replay F]`. Kept so old scripts still work.
    p_debate.add_argument("--situation", default=None, help=argparse.SUPPRESS)
    p_debate.add_argument("--replay", default=None, help=argparse.SUPPRESS)
    p_debate.add_argument("--model", default=None, help=argparse.SUPPRESS)
    p_debate.set_defaults(func=cmd_debate)
    debate_sub = p_debate.add_subparsers(dest="debate_command", required=False)

    def add_run_options(p: argparse.ArgumentParser) -> None:
        p.add_argument("--situation", required=True)
        p.add_argument("--min-turns", type=int, default=None, dest="min_turns",
                       help="turnos mínimos por agente en cada discusión (por defecto 5)")
        p.add_argument("--max-rounds", type=int, default=None, dest="max_rounds",
                       help="rondas máximas antes de la votación automática (por defecto 3)")
        p.add_argument("--early-end-after", type=int, default=None, dest="early_end_after",
                       help="turnos por agente antes de que 'quiere terminar' cuente (por defecto 2)")
        p.add_argument("--plenary", action="store_true", help="pleno antes de la votación")
        p.add_argument("--parallel", type=int, default=None, help="parejas en paralelo (experimental, sin implementar)")
        p.add_argument("--model", default=None,
                       help="id del modelo (por defecto: OPENCODE_MODEL o opencode-go/deepseek-v4.1-flash)")
        p.add_argument("--fake", action="store_true", default=argparse.SUPPRESS,
                       help="MODO DEMO sin conexión (igual que el --fake global)")
        p.add_argument("--yes", action="store_true", help="no pedir confirmación (briefings sin revisar)")
        p.add_argument("--no-input", action="store_true", dest="no_input",
                       help="no abrir el prompt del moderador (ejecuta hasta el final)")

    p_drun = debate_sub.add_parser("run", help="ejecutar un debate de la situación")
    add_run_options(p_drun)
    p_drun.set_defaults(func=cmd_debate_run)
    p_drerun = debate_sub.add_parser(
        "rerun", help="re-ejecutar: briefings nuevos con los personajes actuales y un debate nuevo"
    )
    add_run_options(p_drerun)
    p_drerun.set_defaults(func=cmd_debate_rerun)
    p_dlist = debate_sub.add_parser("list", help="listar debates guardados (incluidos los antiguos)")
    p_dlist.add_argument("--situation", default=None)
    p_dlist.set_defaults(func=cmd_debate_list)
    p_dreplay = debate_sub.add_parser("replay", help="reproducir un debate guardado sin usar el modelo")
    p_dreplay.add_argument("ref", help="id del debate, nombre de archivo antiguo o ruta dentro de la carpeta de datos")
    p_dreplay.add_argument("--situation", default=None)
    p_dreplay.add_argument("--step", action="store_true", help="un evento por pulsación de Enter")
    p_dreplay.add_argument("--export", choices=["md"], default=None, help="imprimir el debate completo en markdown")
    p_dreplay.set_defaults(func=cmd_debate_replay)
    p_dcompare = debate_sub.add_parser(
        "compare", help="comparar dos debates de una situación (solo lectura; por defecto solo lo que cambia)"
    )
    p_dcompare.add_argument("ref_a", metavar="ref-a", help="id del primer debate (Debate A)")
    p_dcompare.add_argument("ref_b", metavar="ref-b", help="id del segundo debate (Debate B)")
    p_dcompare.add_argument("--situation", default=None, help="situación de los dos debates (por defecto: la de los debates)")
    p_dcompare.add_argument("--all", action="store_true", help="mostrar también las filas que no cambian")
    p_dcompare.set_defaults(func=cmd_debate_compare)

    p_transcript = sub.add_parser("transcript", help="inspeccionar debates guardados")
    transcript_sub = p_transcript.add_subparsers(dest="transcript_command", required=True)
    p_tshow = transcript_sub.add_parser("show",
                                        help="imprimir la transcripción más reciente de una situación")
    p_tshow.add_argument("--situation", required=True)
    p_tshow.set_defaults(func=cmd_transcript_show)
    p_tlist = transcript_sub.add_parser("list", help="listar debates guardados")
    p_tlist.set_defaults(func=cmd_transcript_list)

    p_setup = sub.add_parser("setup", help="configurar la inteligencia artificial (para quien instala)")
    p_setup.add_argument("--check", action="store_true", help="probar el modelo con una llamada real y salir")
    p_setup.set_defaults(func=cmd_setup)

    p_migrate = sub.add_parser("migrate", help="migrar situaciones del formato antiguo (aditivo)")
    p_migrate.add_argument("--dry-run", action="store_true", help="solo mostrar qué se haría")
    p_migrate.set_defaults(func=cmd_migrate)

    return parser


def _build_tui_context(args: argparse.Namespace):
    """The context of the screens. Plain mode (no TTY, ``--plain``) uses ``input()``."""
    from rich.console import Console

    from .console import make_console
    from .input import Prompter, input_reader, make_tty_reader
    from .tui.context import Context

    tty = sys.stdin.isatty() and sys.stdout.isatty()
    plain = bool(getattr(args, "plain", False)) or not tty
    console: Console = make_console(plain=plain)
    reader = input_reader if plain else make_tty_reader()
    model = getattr(args, "global_model", None)

    return Context(
        console=console,
        prompter=Prompter(console, reader, use_editor=not plain),
        runtime_factory=lambda: _open_runtime(model),
        trial_runtime_factory=lambda chosen: _open_runtime(chosen),
        plain=plain,
        interactive=tty,
        demo=load_config().demo,
    )


def _run_tui(args: argparse.Namespace) -> int:
    """Open the workspace-first screens: first the setup assistant (once), then the hub."""
    from ..services.model_check import HealthMonitor
    from ..storage.settings import SettingsStore
    from .tui.hub import run_tui
    from .tui.setup_screen import needs_first_run, setup_assistant

    ctx = _build_tui_context(args)
    store = SettingsStore(data_layout())
    # Only a real interactive start (a TTY, not --plain, not demo) sets up and checks the model.
    real = ctx.interactive and not ctx.plain and not ctx.demo
    if real and store.load().start_check:
        ctx.health = HealthMonitor()
    if real and needs_first_run(store.load()):
        setup_assistant(ctx, store)
    monitor = ctx.health
    # A test that just succeeded in the assistant already set the state: no second call.
    if monitor is not None and monitor.state().state == "unknown":
        monitor.start_background(ctx.runtime_factory)
    try:
        return run_tui(ctx)
    finally:
        if monitor is not None:
            monitor.stop()


def cmd_setup(args: argparse.Namespace) -> int:
    """Run the model setup assistant, or with ``--check`` one real call that tests the model."""
    from ..services.model_check import check_model
    from ..storage.settings import SettingsStore
    from .tui.setup_screen import setup_assistant

    if getattr(args, "check", False):
        model = getattr(args, "global_model", None)
        demo = load_config().demo
        health = check_model(lambda: _open_runtime(model), (lambda _name: "demo") if demo else None)
        if health.state == "ok":
            print(ui.success("La IA responde."))
            return 0
        print(ui.error(f"La IA no responde. Motivo: {health.reason}."))
        print(f"Detalles técnicos: {health.details}")
        return 1
    setup_assistant(_build_tui_context(args), SettingsStore(data_layout()))
    return 0


def main(argv: list[str] | None = None) -> int:
    _stdio_utf8()
    ui.init()
    if argv is None:
        argv = sys.argv[1:]
    parser = build_parser()
    args = parser.parse_args(argv)
    set_cli_overrides({
        "data_root": args.data_root, "log_level": args.log_level, "model": getattr(args, "global_model", None),
        "demo": True if getattr(args, "fake", False) else None,
    })
    configure_logging(load_config())
    ensure_dirs()
    if load_config().demo and not _wants_help(argv) and getattr(args, "func", None) is not None:
        print(ui.warn(demo_banner()))
    func = getattr(args, "func", None)
    try:
        if func is not cmd_migrate:
            _auto_migrate()
        if func is None:
            if getattr(args, "command", None) is None and not _wants_help(argv):
                return _run_tui(args)
            parser.print_help()
            return 0
        return func(args)
    except AppError as exc:
        print(ui.error(exc.message_es))
        return 1
    except KeyboardInterrupt:
        print("\nInterrumpido.")
        return 130


def demo_banner() -> str:
    """The visible MODO DEMO notice, with where the demo data lands and how it is marked."""
    from ..llm.fake import DEMO_BANNER

    return (
        f"{DEMO_BANNER} Se guarda en {load_config().data_root} con model=demo; "
        "los personajes empiezan por 'demo-' y los debates llevan 'demo' en el id."
    )


def _wants_help(argv: list[str]) -> bool:
    return any(token in ("-h", "--help") for token in argv)


if __name__ == "__main__":
    raise SystemExit(main())
