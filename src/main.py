"""argparse CLI entry point for the debate simulator."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from pydantic import ValidationError

from . import (
    CAST_DIR,
    DEBATES_DIR,
    SITUATIONS_DIR,
    brief_path,
    ensure_dirs,
    opinions_path,
    private_dir,
    situation_dir,
    ui,
)
from .models import Persona
from .opencode_client import OpencodeError

EOF_MARKER = "EOF"


def _stdout_utf8() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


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


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return cleaned or "agent"


def cmd_situation_init(args: argparse.Namespace) -> int:
    ensure_dirs()
    name = args.name
    target_dir = situation_dir(name)
    target_dir.mkdir(parents=True, exist_ok=True)

    print(f"Inicializando la situación '{name}' en {target_dir}")
    brief = _read_block(
        "Pega el brief de la situación (contexto compartido para todos los agentes). "
        f"Termina con una línea que contenga solo '{EOF_MARKER}', o pulsa Ctrl+Z y luego Enter:"
    )
    if not brief:
        print(ui.error("Brief vacío — no se escribió nada."))
        return 1

    slugs_raw = _read_line("Slugs de agentes, separados por comas (p. ej. mara, theo):")
    slugs = [_slugify(s) for s in slugs_raw.split(",") if s.strip()]
    if not slugs:
        print(ui.error("No se proporcionaron slugs de agentes."))
        return 1

    private: dict[str, str] = {}
    for slug in slugs:
        private[slug] = _read_block(
            f"Conocimiento privado para '{slug}' (solo este agente lo verá). "
            f"Termina con una línea que contenga solo '{EOF_MARKER}', o pulsa Ctrl+Z y luego Enter:"
        )

    brief_path(name).write_text(brief + "\n", encoding="utf-8")
    private_dir(name).mkdir(parents=True, exist_ok=True)
    for slug, text in private.items():
        (private_dir(name) / f"{slug}.md").write_text(text + "\n", encoding="utf-8")

    print(ui.success(f"[situation] '{name}' escrito:"))
    print(f"  - {brief_path(name)}")
    for slug in slugs:
        print(f"  - {private_dir(name) / (slug + '.md')}")
    print("[situation] siguiente: ejecuta 'cast generate' (si no existe reparto) y 'briefing build'.")
    return 0


def cmd_situation_list(args: argparse.Namespace) -> int:
    ensure_dirs()
    situations = sorted(p.name for p in SITUATIONS_DIR.iterdir() if p.is_dir())
    if not situations:
        print("Aún no hay situaciones. Crea una con 'situation init --name <nombre>'.")
        return 0
    for situation in situations:
        has_brief = brief_path(situation).exists()
        has_opinions = opinions_path(situation).exists()
        brief_status = ui.green("sí") if has_brief else ui.yellow("no")
        opinions_status = ui.green("sí") if has_opinions else ui.yellow("no")
        print(f"  {ui.cyan(situation)}  (brief={brief_status}, opiniones={opinions_status})")
    return 0


def cmd_situation_show(args: argparse.Namespace) -> int:
    name = args.name
    if not situation_dir(name).exists():
        print(ui.error(f"la situación '{name}' no existe."))
        return 1
    print(ui.c(f"# Situación: {name}", "bold", "cyan") + "\n")
    brief_file = brief_path(name)
    if brief_file.exists():
        print(ui.bold("## Brief de la situación"))
        print(brief_file.read_text(encoding="utf-8"))
    private = private_dir(name)
    if private.exists():
        print(ui.bold("\n## Conocimiento privado"))
        for target in sorted(private.glob("*.md")):
            print(ui.cyan(f"\n--- {target.stem} ---"))
            print(target.read_text(encoding="utf-8"))
    return 0


def cmd_cast_generate(args: argparse.Namespace) -> int:
    from .cast_generator import generate

    count = max(1, args.count)
    try:
        generate(count, model=args.model)
    except OpencodeError as exc:
        print(ui.error(exc))
        return 1
    return 0


def cmd_cast_create(args: argparse.Namespace) -> int:
    """Interactively create one persona, field by field (no LLM)."""
    from .cast_generator import save_persona

    ensure_dirs()
    print(ui.c("Crear un nuevo personaje (manual, sin LLM)", "bold", "cyan"))

    raw_slug = _read_line("Slug (kebab-case, p. ej. alvaro):")
    if not raw_slug:
        print(ui.warn("[cast] cancelado — no se proporcionó slug."))
        return 1
    slug = _slugify(raw_slug)
    target = CAST_DIR / f"{slug}.json"
    if target.exists():
        print(ui.error(
            f"el personaje '{slug}' ya existe — usa 'cast edit --slug {slug}' para modificarlo"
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

    persuasibility_raw = _read_line("Persuasibilidad 0-10 (por defecto 5):")
    try:
        persuasibility = int(persuasibility_raw)
    except ValueError:
        persuasibility = 5

    speaking_style = _read_line("Estilo al hablar (opcional):")

    red_lines_raw = _read_line("Líneas rojas, separadas por comas (opcional):")
    red_lines = [line.strip() for line in red_lines_raw.split(",") if line.strip()]

    background = _read_line("Antecedentes (opcional):")

    try:
        persona = Persona(
            slug=slug,
            name=name,
            archetype=archetype,
            values=values,
            persuasibility=persuasibility,
            speaking_style=speaking_style,
            red_lines=red_lines,
            background=background,
        )
    except ValidationError as exc:
        print(ui.error(exc))
        return 1

    written = save_persona(persona)
    print(
        f"[cast] {persona.slug}: {persona.name} ({persona.archetype}) "
        f"persuasibilidad={persona.persuasibility} "
        f"líneas rojas={len(persona.red_lines)}"
    )
    print(ui.success(f"[cast] escrito en {written}"))
    return 0


def _print_persona_summary(persona: Persona) -> None:
    """Human-readable persona overview used by the cast editor."""
    print(ui.c(f"{persona.name} ({persona.slug})", "bold", "cyan"))
    print(f"  arquetipo:      {ui.cyan(persona.archetype)}")
    print(f"  valores:        {', '.join(persona.values) or '(ninguno)'}")
    print(f"  persuasibilidad: {ui.yellow(f'{persona.persuasibility}/10')}")
    print(f"  estilo al hablar: {persona.speaking_style or '(ninguno)'}")
    print(f"  líneas rojas:   {', '.join(persona.red_lines) or '(ninguna)'}")
    print(f"  antecedentes:   {persona.background or '(ninguno)'}")


def cmd_cast_list(args: argparse.Namespace) -> int:
    from .cast_generator import list_cast

    personas = list_cast()
    if not personas:
        print(f"No hay personajes en {CAST_DIR}. Ejecuta 'cast generate --count N' primero.")
        return 0
    for persona in personas:
        slug = ui.c(f"{persona.slug:<20}", "cyan")
        name = ui.c(f"{persona.name:<24}", "bold")
        archetype = ui.dim(persona.archetype)
        persuasibility = ui.yellow(f"persuasibilidad={persona.persuasibility}")
        print(f"  {slug} {name} ({archetype}) {persuasibility}")
    return 0


def cmd_situation_edit(args: argparse.Namespace) -> int:
    """Replace a situation's shared brief.md via the EOF-block input pattern."""
    name = args.name
    if not situation_dir(name).exists():
        print(ui.error(f"la situación '{name}' no existe."))
        return 1
    target = brief_path(name)
    print(ui.c(f"Editando el brief de '{name}'", "bold", "cyan"))
    if target.exists():
        print(ui.dim("--- brief actual ---"))
        print(target.read_text(encoding="utf-8"))
    else:
        print(ui.warn(f"[brief] {target} no existe — el reemplazo lo creará."))

    replacement = _read_edit_block(
        f"Pega el nuevo brief. Termina con una línea que contenga solo '{EOF_MARKER}'.\n"
        "Envía una línea vacía para CONSERVAR el contenido actual:"
    )
    if replacement is None:
        print(ui.warn("[situation] sin cambios."))
        return 0
    target.write_text(replacement + "\n", encoding="utf-8")
    print(ui.success(f"[situation] brief escrito en {target}"))
    return 0


def cmd_situation_private_edit(args: argparse.Namespace) -> int:
    """Replace one agent's private knowledge file via the EOF-block pattern."""
    name = args.situation
    slug = args.agent
    if not situation_dir(name).exists():
        print(ui.error(f"la situación '{name}' no existe."))
        return 1
    target = private_dir(name) / f"{slug}.md"
    print(ui.c(f"Editando el conocimiento privado de '{slug}' en '{name}'", "bold", "cyan"))
    if target.exists():
        print(ui.dim("--- conocimiento privado actual ---"))
        print(target.read_text(encoding="utf-8"))
    else:
        print(ui.warn(f"[private] {target} no existe — se creará."))

    replacement = _read_edit_block(
        f"Pega el nuevo conocimiento privado. Termina con una línea que contenga solo "
        f"'{EOF_MARKER}'.\n"
        "Envía una línea vacía para CONSERVAR el contenido actual:"
    )
    if replacement is None:
        if target.exists():
            print(ui.warn("[private] sin cambios."))
        else:
            print(ui.warn("[private] no se envió nada — no se creó ningún archivo."))
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(replacement + "\n", encoding="utf-8")
    print(ui.success(f"[private] escrito en {target}"))
    return 0


def cmd_cast_edit(args: argparse.Namespace) -> int:
    """Replace a persona's JSON, validated with the pydantic Persona model."""
    from .cast_generator import load_persona

    slug = args.slug
    target = CAST_DIR / f"{slug}.json"
    if not target.exists():
        print(ui.error(f"el personaje '{slug}' no se encuentra en {CAST_DIR}. "
                       "Ejecuta 'cast generate' primero."))
        return 1

    print(ui.c(f"Editando el personaje '{slug}' ({target.name})", "bold", "cyan"))
    try:
        persona = load_persona(slug)
    except (OpencodeError, ValidationError) as exc:
        # A corrupt file must not block the repair: show the raw text and let
        # the user paste a valid replacement below.
        print(ui.warn(f"[cast] el archivo actual no se pudo analizar: {exc}"))
    else:
        _print_persona_summary(persona)
    print(ui.dim("--- JSON actual ---"))
    print(target.read_text(encoding="utf-8").strip())

    raw = _read_edit_block(
        f"Pega el nuevo JSON del personaje. Termina con una línea que contenga solo "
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

    try:
        replacement = Persona.model_validate(payload)
    except ValidationError as exc:
        print(ui.error("falló la validación del personaje:"))
        print(exc)
        print(ui.warn("[cast] el personaje original se mantiene sin cambios."))
        return 1

    if replacement.slug != slug:
        print(ui.error(
            f"el slug no coincide: el archivo es '{slug}' pero el JSON dice "
            f"'{replacement.slug}'."
        ))
        print(ui.warn("[cast] el personaje original se mantiene sin cambios; "
                      "mantén el slug sin cambios."))
        return 1

    target.write_text(replacement.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(ui.success(f"[cast] personaje '{slug}' escrito en {target}"))
    return 0


def cmd_briefing_build(args: argparse.Namespace) -> int:
    from .briefing import build

    agents = [a.strip() for a in args.agents.split(",")] if args.agents else None
    try:
        build(args.situation, agents=agents, model=args.model)
    except OpencodeError as exc:
        print(f"[error] {exc}")
        return 1
    return 0


def cmd_briefing_show(args: argparse.Namespace) -> int:
    from .briefing import show

    try:
        show(args.situation)
    except OpencodeError as exc:
        print(f"[error] {exc}")
        return 1
    return 0


def cmd_debate(args: argparse.Namespace) -> int:
    from .table import run

    try:
        return run(args.situation, model=args.model, replay=args.replay)
    except OpencodeError as exc:
        print(f"[error] {exc}")
        return 1
    except FileNotFoundError:
        print(f"[error] no se encontró el archivo de replay: {args.replay}")
        return 1
    except (json.JSONDecodeError, ValidationError) as exc:
        print(f"[error] el archivo de replay no es una transcripción válida: {exc}")
        return 1


def cmd_transcript_show(args: argparse.Namespace) -> int:
    from .debate import find_latest_record, load_record

    target = find_latest_record(args.situation)
    if target is None:
        print(f"[error] no hay debate guardado para la situación '{args.situation}' "
              f"en {DEBATES_DIR}.")
        return 1
    record = load_record(target)
    print(record.transcript_md)
    return 0


def cmd_transcript_list(args: argparse.Namespace) -> int:
    from .debate import list_records

    records = list_records()
    if not records:
        print(f"No hay debates guardados en {DEBATES_DIR}.")
        return 0
    for target in records:
        print(f"  {target.name}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="Simulador de debates con IA: discusiones multiagente orquestadas por una persona.",
    )
    sub = parser.add_subparsers(dest="command", required=False)

    p_situation = sub.add_parser("situation", help="crear e inspeccionar situaciones")
    situation_sub = p_situation.add_subparsers(dest="situation_command", required=True)
    p_init = situation_sub.add_parser("init", help="crear una situación de forma interactiva")
    p_init.add_argument("--name", required=True)
    p_init.set_defaults(func=cmd_situation_init)
    p_list = situation_sub.add_parser("list", help="listar situaciones")
    p_list.set_defaults(func=cmd_situation_list)
    p_show = situation_sub.add_parser("show", help="mostrar los archivos de una situación")
    p_show.add_argument("--name", required=True)
    p_show.set_defaults(func=cmd_situation_show)
    p_edit = situation_sub.add_parser("edit", help="reemplazar el brief compartido de una situación")
    p_edit.add_argument("--name", required=True)
    p_edit.set_defaults(func=cmd_situation_edit)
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

    p_cast = sub.add_parser("cast", help="gestionar el reparto de personajes")
    cast_sub = p_cast.add_subparsers(dest="cast_command", required=True)
    p_gen = cast_sub.add_parser("generate", help="generar personajes que chocan mediante el LLM")
    p_gen.add_argument("--count", type=int, default=4)
    p_gen.add_argument("--model", default=None,
                       help="id del modelo (por defecto: OPENCODE_MODEL o opencode/deepseek-v4-flash)")
    p_gen.set_defaults(func=cmd_cast_generate)
    p_cast_create = cast_sub.add_parser(
        "create", help="crear un personaje manualmente, campo a campo (sin LLM)"
    )
    p_cast_create.set_defaults(func=cmd_cast_create)
    p_cast_list = cast_sub.add_parser("list", help="listar personajes generados")
    p_cast_list.set_defaults(func=cmd_cast_list)
    p_cast_edit = cast_sub.add_parser("edit", help="reemplazar el JSON de un personaje (validado)")
    p_cast_edit.add_argument("--slug", required=True)
    p_cast_edit.set_defaults(func=cmd_cast_edit)

    p_briefing = sub.add_parser("briefing", help="construir los briefings por agente")
    briefing_sub = p_briefing.add_subparsers(dest="briefing_command", required=True)
    p_build = briefing_sub.add_parser("build", help="generar opinions.json para una situación")
    p_build.add_argument("--situation", required=True)
    p_build.add_argument("--agents", default=None,
                         help="slugs separados por comas (por defecto: todo el reparto)")
    p_build.add_argument("--model", default=None)
    p_build.set_defaults(func=cmd_briefing_build)
    p_show_b = briefing_sub.add_parser("show", help="imprimir opinions.json")
    p_show_b.add_argument("--situation", required=True)
    p_show_b.set_defaults(func=cmd_briefing_show)

    p_debate = sub.add_parser("debate", help="ejecutar la tabla de debate interactiva")
    p_debate.add_argument("--situation", required=True)
    p_debate.add_argument("--model", default=None)
    p_debate.add_argument("--replay", default=None,
                          help="reproducir un archivo JSON de transcripción guardada")
    p_debate.set_defaults(func=cmd_debate)

    p_transcript = sub.add_parser("transcript", help="inspeccionar debates guardados")
    transcript_sub = p_transcript.add_subparsers(dest="transcript_command", required=True)
    p_tshow = transcript_sub.add_parser("show",
                                        help="imprimir la transcripción más reciente de una situación")
    p_tshow.add_argument("--situation", required=True)
    p_tshow.set_defaults(func=cmd_transcript_show)
    p_tlist = transcript_sub.add_parser("list", help="listar debates guardados")
    p_tlist.set_defaults(func=cmd_transcript_list)

    return parser


def main(argv: list[str] | None = None) -> int:
    _stdout_utf8()
    ui.init()
    ensure_dirs()
    if argv is None:
        argv = sys.argv[1:]
    if not argv:
        from .hub import run_hub

        return run_hub()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\n[interrupt]")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())