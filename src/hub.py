"""Menu hub: a discoverable wrapper over the CLI pipeline.

Running `python main.py` with no arguments opens this numbered menu. The menu
IS the map of the pipeline: situation -> cast -> briefing -> debate -> transcript.
Direct CLI subcommands keep working unchanged for scripting.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

from . import SITUATIONS_DIR, ensure_dirs, private_dir, ui
from .cast_generator import list_cast
from .main import (
    cmd_briefing_build,
    cmd_briefing_show,
    cmd_cast_create,
    cmd_cast_edit,
    cmd_cast_generate,
    cmd_cast_list,
    cmd_debate,
    cmd_situation_edit,
    cmd_situation_init,
    cmd_situation_list,
    cmd_situation_private_edit,
    cmd_situation_show,
    cmd_transcript_list,
    cmd_transcript_show,
)

TITLE = """
===========================================
   SIMULADOR DE ARGUMENTOS  —  taller de debate
===========================================
"""

MENU = """
1) Nueva situación     — crear una situación (brief + agentes + conocimiento privado)
2) Listar situaciones  — ver las situaciones existentes y su estado
3) Ver situación       — ver el brief y el conocimiento privado de una situación
4) Generar reparto     — crear personalidades de personajes (¿cuántos?)
5) Listar reparto      — ver los personajes generados
6) Generar briefing    — opiniones de los agentes sobre una situación
7) Ver briefing        — imprimir las opiniones generadas
8) Debate              — ejecutar la tabla paso a paso para una situación
9) Transcripciones     — listar o ver los debates guardados
10) Editar situación   — reemplazar el brief compartido de una situación
11) Editar privado     — reemplazar el conocimiento privado de un agente
12) Editar personaje   — reemplazar el JSON de un personaje (validado)
13) Crear personaje    — añadir un personaje a mano (sin LLM)
h) Ayuda               — explicar el orden del proceso y los comandos
q) Salir
"""

HELP = """
PROCESO (EN ORDEN)
  1. Nueva situación  — aportas el brief compartido (fuente de verdad que todos
                        leen) y el conocimiento privado por agente (solo ese
                        agente lo ve). La información asimétrica es lo que hace
                        realista el debate: los agentes discrepan porque saben
                        cosas distintas.
  2. Generar reparto   — el LLM crea N personalidades diseñadas para chocar:
                        valores en conflicto, persuasibilidad variada (testarudos
                        vs abiertos) y líneas rojas que jamás abandonarán.
  3. Generar briefing  — para cada agente: personaje + brief + conocimiento
                        privado se convierten en una opinión, una postura inicial
                        y una confianza (0-100). Los agentes llevan esa opinión a
                        la tabla.
  4. Debate            — la tabla paso a paso. TÚ eres el orquestador.

COMANDOS DE LA TABLA DE DEBATE
  n                   habla el siguiente agente (round-robin)
  ask <slug> <texto>  ese agente concreto responde a tu texto
  fact <texto>        inyecta un nuevo hecho en el contexto compartido
  vote                termina la reunión y celebra una votación
  close               termina sin votación (resultado: sin consenso)
  q                   aborta y guarda lo que existe (resultado: abortado)

CLI DIRECTO (mismas acciones, para scripts)
  python main.py situation init --name <n>
  python main.py cast generate --count 4
  python main.py cast create
  python main.py briefing build --situation <n>
  python main.py debate --situation <n>
  python main.py transcript show --situation <n>

EDICIÓN Y REPARTO MANUAL (menú 10-13, o los comandos CLI equivalentes)
  Todos los editores usan el mismo patrón de bloque: pega el reemplazo y luego
  una línea que contenga solo 'EOF'. Enviar una línea vacía CONSERVA el
  contenido actual.
  10. Editar situación   — reemplaza situations/<n>/brief.md (menú: elige situación).
        CLI: python main.py situation edit --name <n>
  11. Editar privado     — reemplaza situations/<n>/private/<slug>.md de un agente.
        La lista de agentes fusiona los archivos privados existentes con los
        personajes del reparto.
        CLI: python main.py situation private edit --situation <n> --agent <slug>
  12. Editar personaje   — reemplaza cast/<slug>.json. El reemplazo se valida con
        el modelo Persona antes de guardarse; un JSON no válido se rechaza y se
        conserva el archivo original. CLI: python main.py cast edit --slug <slug>
  13. Crear personaje    — pregunta por cada campo en orden (slug, nombre,
        arquetipo, valores, persuasibilidad, estilo al hablar, líneas rojas,
        antecedentes) y escribe un nuevo cast/<slug>.json. Sin LLM. Se niega a
        sobrescribir un slug existente. CLI: python main.py cast create

MODELO
  El modelo por defecto es opencode/deepseek-v4-flash. Sustitúyelo con la
  variable de entorno OPENCODE_MODEL (p. ej. OPENCODE_MODEL=opencode/gpt-5-nano).
"""


def _ask(prompt: str) -> str | None:
    """Read one line from the user; returns None on EOF (Ctrl+Z)."""
    print(prompt)
    try:
        return input().strip()
    except EOFError:
        return None
    except KeyboardInterrupt:
        return None


def _pause() -> bool:
    """Wait for Enter. Returns False when stdin is exhausted (quit)."""
    try:
        input("\nPulsa Enter para volver al menú...")
        return True
    except (EOFError, KeyboardInterrupt):
        return False


def _available_situations() -> list[str]:
    ensure_dirs()
    return sorted(p.name for p in SITUATIONS_DIR.iterdir() if p.is_dir())


def _pick_situation(prompt: str) -> str | None:
    """Let the user pick a situation by number or name; None cancels."""
    situations = _available_situations()
    if not situations:
        print("[hub] Aún no existen situaciones. Crea una primero (opción 1 del menú).")
        return None
    print("Situaciones disponibles:")
    for index, name in enumerate(situations, start=1):
        print(f"  {index}) {name}")
    raw = _ask(f"{prompt} (número o nombre, vacío para cancelar):")
    if not raw:
        return None
    if raw.isdigit() and 1 <= int(raw) <= len(situations):
        return situations[int(raw) - 1]
    if raw in situations:
        return raw
    print(f"[hub] Situación desconocida '{raw}'.")
    return None


def _ask_count() -> int:
    raw = _ask("¿Cuántos agentes? (por defecto 4):")
    if not raw:
        return 4
    try:
        count = int(raw)
    except ValueError:
        print("[hub] No es un número — se usa 4.")
        return 4
    return max(1, count)


def _highlight_menu(text: str) -> str:
    """Bold+cyan the leading option key of each menu line."""
    pattern = re.compile(r"^(\s*)(\d+\)|h\)|q\))")
    return "\n".join(
        pattern.sub(lambda m: m.group(1) + ui.c(m.group(2), "bold", "cyan"), line)
        for line in text.split("\n")
    )


def _highlight_help(text: str) -> str:
    """Bold+cyan section headers inside the help text."""
    pattern = re.compile(r"^[A-ZÁÉÍÓÚÑÜ][A-ZÁÉÍÓÚÑÜ ]+(?: \(.*\))?$")
    return "\n".join(
        ui.c(line, "bold", "cyan") if pattern.match(line) else line
        for line in text.split("\n")
    )


def _pick_persona(prompt: str) -> str | None:
    """Let the user pick a cast persona by number or slug; None cancels."""
    personas = list_cast()
    if not personas:
        print(ui.warn("[hub] No hay personajes en cast/. Genera uno primero (opción 4 del menú)."))
        return None
    print("Personajes disponibles:")
    for index, persona in enumerate(personas, start=1):
        print(f"  {index}) {ui.cyan(persona.slug)}  {ui.bold(persona.name)} ({persona.archetype})")
    raw = _ask(f"{prompt} (número o slug; Enter elige 1, Ctrl+Z cancela):")
    if raw is None:
        return None
    if not raw:
        return personas[0].slug
    if raw.isdigit() and 1 <= int(raw) <= len(personas):
        return personas[int(raw) - 1].slug
    if any(persona.slug == raw for persona in personas):
        return raw
    print(ui.warn(f"[hub] Personaje desconocido '{raw}'."))
    return None


def _pick_agent(situation: str) -> str | None:
    """Let the user pick an agent (existing private file or cast slug)."""
    existing: list[str] = []
    private_path = private_dir(situation)
    if private_path.exists():
        existing = sorted(p.stem for p in private_path.glob("*.md"))
    options = list(dict.fromkeys(existing + [p.slug for p in list_cast()]))
    if not options:
        print(ui.warn("[hub] No se encontraron agentes: no hay archivos private/*.md "
                      "ni personajes en el reparto."))
        return None
    print("Agentes:")
    for index, slug in enumerate(options, start=1):
        tag = "privado=sí" if slug in existing else "privado=no"
        print(f"  {index}) {ui.cyan(slug)}  ({tag})")
    raw = _ask("¿Qué agente? (número o slug; Enter elige 1, Ctrl+Z cancela):")
    if raw is None:
        return None
    if not raw:
        return options[0]
    if raw.isdigit() and 1 <= int(raw) <= len(options):
        return options[int(raw) - 1]
    if raw in options:
        return raw
    print(ui.warn(f"[hub] Agente desconocido '{raw}'."))
    return None


def _run_handler(label: str, fn, args) -> bool:
    """Run one handler. Returns False when stdin is exhausted (quit)."""
    print(ui.c(f"\n--- {label} ---", "bold", "cyan"))
    try:
        fn(args)
    except KeyboardInterrupt:
        print("\n[hub] cancelado.")
    return _pause()


def run_hub() -> int:
    ensure_dirs()
    print(ui.c(TITLE, "bold", "cyan"))
    print("Escribe un número, 'h' para ayuda o 'q' para salir.")
    while True:
        print(_highlight_menu(MENU))
        choice = _ask("> ")
        if choice is None or choice in ("q", "quit", "exit"):
            print("Hasta luego.")
            return 0
        choice = choice.lower()
        if not choice:
            continue

        if choice in ("h", "help"):
            print(_highlight_help(HELP))
            if not _pause():
                return 0
            continue

        if choice == "1":
            name = _ask("Nombre de la situación (p. ej. buy-machine):")
            if not name:
                print("[hub] cancelado.")
                continue
            if not _run_handler("Nueva situación", cmd_situation_init, SimpleNamespace(name=name)):
                return 0

        elif choice == "2":
            if not _run_handler("Situaciones", cmd_situation_list, SimpleNamespace()):
                return 0

        elif choice == "3":
            situation = _pick_situation("¿Mostrar qué situación?")
            if situation is None:
                continue
            if not _run_handler("Ver situación", cmd_situation_show, SimpleNamespace(name=situation)):
                return 0

        elif choice == "4":
            if not _run_handler(
                "Generar reparto",
                cmd_cast_generate,
                SimpleNamespace(count=_ask_count(), model=None),
            ):
                return 0

        elif choice == "5":
            if not _run_handler("Reparto", cmd_cast_list, SimpleNamespace()):
                return 0

        elif choice == "6":
            situation = _pick_situation("¿Generar briefing para qué situación?")
            if situation is None:
                continue
            if not _run_handler(
                "Generar briefing",
                cmd_briefing_build,
                SimpleNamespace(situation=situation, agents=None, model=None),
            ):
                return 0

        elif choice == "7":
            situation = _pick_situation("¿Ver briefing de qué situación?")
            if situation is None:
                continue
            if not _run_handler(
                "Ver briefing",
                cmd_briefing_show,
                SimpleNamespace(situation=situation),
            ):
                return 0

        elif choice == "8":
            situation = _pick_situation("¿Debatir qué situación?")
            if situation is None:
                continue
            if not _run_handler(
                "Debate",
                cmd_debate,
                SimpleNamespace(situation=situation, model=None, replay=None),
            ):
                return 0

        elif choice == "9":
            print("\n--- Transcripciones ---")
            cmd_transcript_list(SimpleNamespace())
            raw = _ask("¿Mostrar uno? (nombre o número de situación, vacío para omitir):")
            if raw is None:
                return 0
            if raw:
                situations = _available_situations()
                situation: str | None = None
                if raw.isdigit() and 1 <= int(raw) <= len(situations):
                    situation = situations[int(raw) - 1]
                elif raw in situations:
                    situation = raw
                if situation is None:
                    print(f"[hub] Situación desconocida '{raw}'.")
                elif not _run_handler(
                    "Transcripción",
                    cmd_transcript_show,
                    SimpleNamespace(situation=situation),
                ):
                    return 0
            elif not _pause():
                return 0

        elif choice == "10":
            situation = _pick_situation("¿Editar el brief de qué situación?")
            if situation is None:
                continue
            if not _run_handler(
                "Editar situación", cmd_situation_edit, SimpleNamespace(name=situation)
            ):
                return 0

        elif choice == "11":
            situation = _pick_situation("¿Editar conocimiento privado de qué situación?")
            if situation is None:
                continue
            agent = _pick_agent(situation)
            if agent is None:
                continue
            if not _run_handler(
                "Editar conocimiento privado",
                cmd_situation_private_edit,
                SimpleNamespace(situation=situation, agent=agent),
            ):
                return 0

        elif choice == "12":
            slug = _pick_persona("¿Editar qué personaje?")
            if slug is None:
                continue
            if not _run_handler("Editar personaje", cmd_cast_edit, SimpleNamespace(slug=slug)):
                return 0

        elif choice == "13":
            if not _run_handler("Crear personaje", cmd_cast_create, SimpleNamespace()):
                return 0

        else:
            print("[hub] Opción no reconocida. Escribe un número, 'h' para ayuda o 'q' para salir.")