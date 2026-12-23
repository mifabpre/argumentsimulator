"""The plain Spanish text of the TUI.

Screens take their words from here (research.md 11.2 with the 11.4 decisions). The CLI and
``--plain`` keep their own exact messages. Nothing in this module shows a slug, an id, a file
name, a CLI command or an English key; those live behind "Detalles técnicos" and "Ver más detalles".
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, tzinfo
from types import SimpleNamespace
from typing import Any

# --------------------------------------------------------------------------- the terms (11.2)

# Each entry is ``(plain term, one line to show on first use)``. The rows that 11.4 changes use the
# decided term: "Tema de debate" for situación, "Preparación" for briefing.
TERMS: dict[str, tuple[str, str]] = {
    "situacion": ("Tema de debate", "Es el asunto que quieres simular, por ejemplo una reunión de vecinos."),
    "brief": ("Descripción del tema", "Aquí cuentas qué pasa. Todos los personajes lo saben."),
    "privado": ("Lo que solo sabe", "Un secreto o un dato que los demás no conocen. Es opcional."),
    "agente": ("Personaje", "Cada personaje es alguien que participa en el debate."),
    "cast": ("Tus personajes", "Todas las personas que has creado. Puedes usarlas en varios temas."),
    "arquetipo": ("Tipo de persona", "Una frase corta que dice cómo es, por ejemplo 'jefa cansada'."),
    "parametros": ("Cómo es su carácter", "Cinco rasgos que cambian cómo discute."),
    "persuasibilidad": ("Cuánto se deja convencer", "Si es alto, cambia de idea con facilidad."),
    "asertividad": ("Cómo defiende su idea", "Si es alto, habla con firmeza. Si es bajo, es más conciliadora."),
    "verbosidad": ("Cuánto habla", "Si es alto, da respuestas largas."),
    "emocionalidad": ("Razón o sentimiento", "Si es alto, usa más los sentimientos que los datos."),
    "estilo": ("Cómo convence", "Con lógica, con ejemplos de su vida, citando a quien sabe, o con valores."),
    "linea_roja": ("Lo que no acepta", "Si alguien lo cruza, el programa te avisa."),
    "briefing": ("Lo que piensa al empezar", "Antes del debate, cada personaje se forma una idea sobre el tema."),
    "generar_briefings": (
        "Hacer que la IA piense su punto de partida",
        "La IA escribe qué piensa cada uno. Tarda unos minutos.",
    ),
    "override": ("Decidir yo lo que piensa", "Lo que tú decidas se respeta. Lo demás lo decide la IA."),
    "postura": ("Si está a favor, en contra o no se decide", "Su posición ante el tema."),
    "confianza": ("Qué tan segura está", "0 es nada segura. 100 es totalmente segura."),
    "revisado": ("Ya lo miré", "Mira el resultado de la IA y confirma que te gusta."),
    "origen": ("Quién puso este dato", "Lo decidiste tú, lo pensó la IA, lo cambiaste tú, o es el valor inicial."),
    "relacion": ("Cómo se llevan", "Opcional. Por ejemplo, 'Ana desconfía de Luis'."),
    "run": ("Intento", "Cada vez que preparas a los personajes empieza un intento nuevo. Los anteriores se guardan."),
    "rerun": (
        "Empezar de nuevo con los cambios",
        "Los personajes vuelven a pensar con lo último que cambiaste. Tu trabajo anterior se guarda.",
    ),
    "snapshot": ("Copia de cuando empezó", "Una foto de los personajes en ese momento."),
    "debate": ("Debate", "Los personajes hablan de dos en dos, en privado. Tú diriges."),
    "moderador": ("Tú, que diriges", "Tú decides cuándo parar, preguntar o votar."),
    "ronda": ("Vuelta", "Una vuelta en la que todos hablan con alguien."),
    "turno": ("Intervención", "Cada vez que un personaje habla."),
    "pareja": ("Conversación de dos", "Dos personajes hablan a solas."),
    "pleno": ("Reunión general", "Al final, todos oyen todo lo dicho antes de votar."),
    "quiere_terminar": ("Quiere dejar de hablar", "Un personaje cree que ya dijo todo."),
    "limitado": ("Se resistió a cambiar más", "Quería cambiar mucho, pero su carácter no se lo permitió."),
    "quorum": ("No votaron suficientes", "Hacen falta votos de al menos la mitad para decidir."),
    "ponderado": ("Recuento según seguridad", "Cuenta más a quien está más seguro. Solo es informativo."),
    "comandos": ("Órdenes", "Escribe una palabra y pulsa Enter."),
    "fact": ("Dato para todos", "Algo que todos los personajes oyen."),
    "ask": ("Pregunta privada", "Solo la oye un personaje."),
    "replay": ("Volver a ver el debate", "Mira lo que pasó, sin gastar tiempo de la IA."),
    "export": ("Guardar como documento", "Crea un archivo que puedes abrir y mandar."),
    "plantilla": ("Modelo de tema", "Un punto de partida: reunión, negociación o juicio."),
    "duplicar": ("Hacer una copia", "Copia para probar cambios sin tocar la original."),
    "migrar": ("Arreglar datos de una versión anterior", "Lo hace el programa. No se borra nada."),
    "modelo": ("La inteligencia artificial (IA)", "El programa que escribe las respuestas."),
    "demo": ("Prueba con respuestas inventadas", "No usa una IA real. Sirve para aprender."),
    "fin": ("Terminé", "Escribe .fin solo, en una línea, cuando termines."),
}

# Words that must not show in default text (G56): the plain word is "personaje".
BANNED_WORDS: tuple[str, ...] = ("agente", "participante", "elenco")

STEP_TITLES: dict[str, str] = {
    "situacion": "Tema",
    "cast": "Personajes",
    "briefing": "Preparación",
    "debate": "Debate",
    "resultado": "Resultado",
}

# --------------------------------------------------------------------------- shared lines

ASK_THE_INSTALLER = "Pide ayuda a quien te lo instaló."
INTERRUPTED_LINE = "Interrumpido. Lo que ya estaba guardado se conserva."
NOTHING_CHANGED = "No se cambió nada."
PROGRESS_CALM_LINE = "Cada respuesta suele tardar menos de un minuto. No cierres la ventana."

HUB_TITLE = "Temas de debate"
HUB_EMPTY = (
    "Un tema de debate es la situación que quieres simular, por ejemplo una reunión de vecinos. "
    "Pulsa Enter para crear el primero."
)
PERSONAS_EMPTY = "Todavía no tienes personajes. ¿Quieres que la IA cree algunos?"
PICK_PERSONAS_HELP = "Marca quién participa. Escribe los números, por ejemplo 1, 3."
ADVANCED_NAMES_LABEL = "Opciones avanzadas (escribir un nombre interno)"

PRIVATE_INTRO = (
    "Ahora puedes escribir lo que solo sabe cada personaje: un secreto o un dato que los demás no conocen. "
    "El programa lo pide para cada uno, porque así cada personaje llega al debate con algo propio."
)
TEMPLATE_BRIEF_INTRO = (
    "Verás un texto con partes entre [[ ]]. Cambia cada parte por tu información. Borra los corchetes."
)
TEMPLATE_GAPS_REASON = "La descripción todavía tiene partes entre [[ ]] para completar."
TEMPLATE_AT_LEAST_TWO = "Necesitas al menos 2 personajes."

NOTEPAD_LINE = (
    "Se abrirá el Bloc de notas. Escribe tu texto. Cuando termines, pulsa Archivo > Guardar "
    "y cierra la ventana. Después vuelve aquí."
)
EDITOR_HEADER_LINE = "Escribe debajo de esta línea"
EDITOR_CLOSED_NO_SAVE = "El editor se cerró sin guardar. No se cambió nada."
EDITOR_FAST_RETURN_QUESTION = "¿Terminaste?"
EDITOR_NO_CHANGE_QUESTION = "No cambiaste el texto. ¿Dejarlo como estaba?"

BLOCK_INSTRUCTIONS = "Escribe tu texto. Cuando termines, escribe .fin en una línea nueva y pulsa Enter."
ASK_LINE_HINT = "(Enter vacío para cancelar. No se guarda nada si cancelas.)"
CONFIRM_RETRY = "No entendí. Escribe S para sí o N para no."

GENERATE_DONE = "Listo. Mira cada personaje y confirma que te gusta. Pulsa Enter para empezar."
INTERVIEW_INTRO = "Pregúntale lo que quieras para ver cómo responde. Esto no es un debate y no se guarda."

RERUN_QUESTION = (
    "Empezar de nuevo con los cambios. Los personajes volverán a pensar su punto de partida con lo último "
    "que cambiaste. Tus textos y tus decisiones se conservan. Los debates anteriores se conservan. "
    "Lo que editaste a mano en la Preparación se pierde. ¿Seguir?"
)
RELATIONS_NOTE_PROMPT = (
    "Si quieres, añade una nota corta (Enter para dejarla vacía. Escribe - para borrar la nota que hay)."
)
RELATIONS_WARNING = (
    "Para que el próximo debate use este cambio, tendrás que empezar de nuevo la Preparación. ¿Seguir?"
)

JOB_INTERRUPTED = (
    "Paraste la preparación. Lo que ya estaba hecho está guardado. Para seguir, abre el tema y pulsa Enter."
)
LIVE_PANEL_UNAVAILABLE = (
    "Esta ventana no puede mostrar el panel del debate. El debate sigue en modo texto. Todo se guarda igual."
)

# --------------------------------------------------------------------------- guided workspace (Phase 13)

PRESS_ENTER = "Pulsa Enter para continuar"
NEXT_PANEL_TITLE = "Lo siguiente"
MORE_OPTIONS = "Más opciones"
GUIDED_FOOTER_MORE = "M Más opciones"
GUIDED_FOOTER_HELP = "? Ayuda"
GUIDED_FOOTER_BACK = "B Volver"
WORKSPACE_ENTER_FOOTER = "Enter Seguir con lo que toca"
BACK_LINE = "Volviste atrás. Lo que ya estaba guardado se conserva."
QUIT_QUESTION = "¿Salir del programa?"
UNKNOWN_OPTION = "No entendí esa opción. Escribe el número de una opción, o ? para ver la ayuda."

HUB_QUESTION = "¿Qué quieres hacer?"
HUB_NEW = "Empezar un tema de debate nuevo"
HUB_CONTINUE = "Seguir con un tema que ya tengo"
HUB_COPY = "Copiar un tema de debate"
HUB_DEMO = "Probar sin inteligencia artificial"
HUB_HELP = "Ayuda"
HUB_QUIT = "Salir"
HUB_CONTINUE_HINT = "Pulsa Enter para seguir con '{title}'"
HUB_PICK_TOPIC = "¿Con qué tema quieres seguir?"
HUB_UNREADABLE_TOPIC = "No pude leer un tema de debate (carpeta '{folder}'). Pide ayuda a quien te lo instaló."
HUB_UNREADABLE_ONLY = "No pude leer tus temas de debate. Pulsa Enter para empezar uno nuevo."
HUB_HELP_MORE = "Pulsa H para ver la guía completa."
HUB_NO_TOPICS = "Todavía no tienes temas de debate."

WORKSPACE_MORE_LINE = "1-5) Ir a un paso · R) Empezar de nuevo con los cambios · T) Herramientas"
WORKSPACE_STEP_OPTION = "1-5) Ir a un paso"
WORKSPACE_RERUN_OPTION = "R) Empezar de nuevo con los cambios"
WORKSPACE_TOOLS_OPTION = "T) Herramientas"

CAST_TITLE = "Paso 2 · Personajes"
CAST_MAKE_WITH_AI = "Crear personajes con ayuda de la IA"
CAST_USE_EXISTING = "Usar personajes que ya tengo"
CAST_HOW_QUESTION = "¿Cómo quieres crearlos?"
CAST_HOW_INVENT = "Que la IA invente varios"
CAST_HOW_DESCRIBE = "Descríbelo con tus palabras"
CAST_EDIT = "Cambiar un personaje"
CAST_PENDING = "Mirar los personajes que faltan por revisar"
CAST_INTERVIEW = "Probar un personaje con preguntas"
CAST_COPY = "Hacer una copia de un personaje"

# --- review of one character (research.md 11, G20, G21, G27)
# Labels of the numbered review list, by the stored field. The numbers follow ``REVIEW_FIELDS``.
REVIEW_LABELS: dict[str, str] = {
    "name": "Nombre",
    "archetype": "Quién es (tipo de persona)",
    "description": "Cómo es (descripción)",
    "values": "Lo que valora",
    "speaking_style": "Cómo habla",
    "red_lines": "Lo que no acepta",
    "background": "Su historia",
    "persuasibility": "Se deja convencer",
    "assertiveness": "Cómo defiende su idea",
    "verbosity": "Cuánto habla",
    "emotionality": "Cómo razona",
    "argument_style": "Cómo convence",
}
REVIEW_AFTER_SAVE = "Ya está guardado. Mira sus datos y cambia lo que quieras; si lo dejas así, queda por mirar."
REVIEW_LEFT_FRESH = "Saliste de la revisión. {name} sigue guardado, pero falta que lo mires."
TOPIC_KEPT = (
    "Tu tema '{title}' quedó guardado. Le faltan personajes: vuelve a él desde el inicio para añadirlos."
)
TOPIC_SAVED_ON_NAME = "Tema '{title}' guardado. Ahora elige a los personajes."
TOPIC_READY = "Tema '{title}' listo. Lo siguiente se guarda sobre la marcha."
TOPIC_READY_TEMPLATE = "Tema '{title}' listo desde el modelo '{template}'. Lo siguiente se guarda sobre la marcha."
ADDED_TO_TOPIC = "Añadido al tema: {name}"
SAVED_CHARACTER = "Guardado: {name}."
SAVED_CHARACTER_LINE = "  Guardado: {name} ({archetype})."
ADDED_TO_TOPIC_SHORT = "Añadido al tema."
REPLACE_QUESTION = (
    "¿Reemplazar el tema '{title}'? Cambian sus personajes. Sus debates guardados se conservan."
)
REPLACE_QUESTION_TEMPLATE = (
    "¿Reemplazar el tema '{title}'? Cambian sus personajes y su descripción. Sus debates guardados se conservan."
)
TOPIC_UNCHANGED = (
    "El tema '{title}' sigue como estaba. Los personajes nuevos que creaste están guardados y los ves en Personajes."
)
ROLE_NOT_SAVED = "No se guardó ningún personaje para este papel. Sigo con el siguiente."
REVIEW_SAVE = "Guardar"
REVIEW_TRY = "Probar con preguntas"
REVIEW_CANCEL = "Cancelar"
REVIEW_ADVANCED = "Opciones avanzadas"
REVIEW_PROMPT = "Escribe el número de lo que quieres cambiar"
REVIEW_UNKNOWN = "No entendí esa opción. Escribe el número de lo que quieres cambiar."
REVIEW_DEFAULT_NOTE = "(valor inicial: confírmalo o cámbialo)"
REVIEW_ADVANCED_TITLE = "Opciones avanzadas: nombres internos de cada dato"
REVIEW_ADVANCED_HINT = "Puedes escribir el nombre interno en lugar del número."
SCALE_BY_NUMBERS = "Ajustar con números"
SCALE_NOW = "Ahora"
SCALE_BACK_HINT = "Escribe b para volver sin cambiar nada."
STYLE_QUESTION = "¿Cómo convence?"
LIST_FIELD_HELP = "Escribe un valor por línea. Una línea vacía termina."


def scale_issue_line(label: str, raw: object) -> str:
    """A bad number, in plain words (``Se deja convencer: el valor 15 no sirve. ...``)."""
    return f"{label}: el valor {raw} no sirve. Elige una palabra o un número del 0 al 10."


def style_issue_line(label: str, raw: object) -> str:
    """A bad argument style, in plain words."""
    return f"{label}: el valor {raw} no sirve. Elige una de las cuatro formas de convencer."


def scale_missing_line(label: str) -> str:
    """A parameter that has no value yet; saving would keep the initial one."""
    return f"{label}: falta confirmarlo; si guardas así, se queda el valor inicial."

BRIEFING_TITLE = "Paso 3 · Preparación"
BRIEFING_EXPLANATION = (
    "Antes del debate, cada personaje se forma una idea sobre el tema. "
    "Tú puedes dejar que la IA decida o escribir tú lo que piensa."
)
BRIEFING_BUILD = "Hacer que la IA piense su punto de partida"
BRIEFING_OVERRIDES = "Escribir yo lo que piensa alguien"
BRIEFING_RELATIONS = "Cómo se llevan entre ellos (opcional)"
BRIEFING_REVIEW = "Revisar lo que pensó cada uno"
BRIEFING_RERUN = "Empezar de nuevo con los cambios"

REVIEW_TITLE = "Lo que piensa {name}:"
REVIEW_OPINION = "Opina: {text}"
REVIEW_STANCE = "Está: {stance}, {confidence}"
REVIEW_DECIDED_BY = "Lo decidió: {who}"
REVIEW_OK = "Está bien"
REVIEW_CHANGE_OPINION = "Cambiar lo que opina"
REVIEW_CHANGE_STANCE = "Cambiar si está a favor o en contra"
REVIEW_CHANGE_CONFIDENCE = "Cambiar cuánta seguridad tiene"
REVIEW_THINK_AGAIN = "Que la IA lo piense otra vez"
REVIEW_NEXT = "Pasar al siguiente"

TOOLS_TITLE = "Herramientas"
TOOLS_GROUP_PERSONAS = "Mis personajes"
TOOLS_GROUP_TOPICS = "Mis temas de debate y debates"
TOOLS_GROUP_SETTINGS = "Ajustes y mantenimiento"
TOOLS_SETTINGS_FORM = "Ajustes"
TOOLS_ASSISTANT = "Configurar la inteligencia artificial"
TOOLS_MIGRATE = "Arreglar temas de una versión anterior"

# One screen of help per screen: the goal in one sentence and the next key to press.
HELP_BY_SCREEN: dict[str, str] = {
    "hub": (
        "Aquí eliges con qué tema de debate trabajas. "
        "Pulsa Enter para seguir con el último, o escribe el número de una opción."
    ),
    "workspace": (
        "Aquí ves los cinco pasos del tema y qué falta. "
        "Pulsa Enter para hacer lo que toca, o M para ver más opciones."
    ),
    "situacion": (
        "En este paso escribes de qué trata el tema y quién participa. "
        "Escribe el número de lo que quieres cambiar, o B para volver."
    ),
    "cast": (
        "En este paso tienes a los personajes que participan. "
        "Escribe 1 para crearlos con ayuda de la IA, o 2 para usar los que ya tienes."
    ),
    "briefing": (
        "En este paso cada personaje se forma una idea del tema antes de debatir. "
        "Escribe 1 para que la IA lo piense, o M para ver más opciones."
    ),
    "review": (
        "Aquí miras lo que piensa un personaje. "
        "Escribe 1 si está bien, o el número de lo que quieres cambiar."
    ),
    "debate": (
        "En este paso eliges cómo será el debate y lo empiezas. "
        "Escribe un número para cambiarlo, o pulsa Enter para dejar el valor que se propone."
    ),
    "resultado": (
        "Aquí ves cómo terminó un debate. "
        "Escribe el número del debate que quieres ver, o B para volver."
    ),
    "tools": (
        "Aquí están las cosas que no son un paso: tus personajes, tus temas y debates, y los ajustes. "
        "Escribe el número del grupo que quieres abrir."
    ),
    "settings": (
        "Aquí cambias la inteligencia artificial, el programa para escribir y dónde se guardan tus cosas. "
        "Escribe el número de lo que quieres cambiar."
    ),
}

HIDDEN_DEMO_TAG = "(de prueba)"
LEGACY_TAG = "(guardado con una versión anterior)"

# --------------------------------------------------------------------------- is_plain

_FORBIDDEN_SUBSTRINGS = (".json", "opencode", "python", "slug", "identificador", "json", "sdk")
_FORBIDDEN_PATTERNS = (
    re.compile(r"\b(?:situation|cast|briefing|override|relation|migrate|transcript)\s+\S", re.IGNORECASE),
    re.compile(r"\bmigrate\b", re.IGNORECASE),
    re.compile(r"\bdebate\s+(?:run|rerun|list|replay|compare)\b", re.IGNORECASE),
    re.compile(r"(?<![\w-])--[A-Za-z]"),
    re.compile(r"\bPATH\b"),
    re.compile(r"\bpip\b", re.IGNORECASE),
)


def is_plain(text: str) -> bool:
    """False when ``text`` holds a token that never shows in default text (CLI, flag, JSON, SDK, PATH, slug...)."""
    lowered = text.lower()
    if any(token in lowered for token in _FORBIDDEN_SUBSTRINGS):
        return False
    return not any(pattern.search(text) for pattern in _FORBIDDEN_PATTERNS)


# --------------------------------------------------------------------------- words for values

_STANCE_PHRASES = {"a favor": "a favor", "en contra": "en contra", "abstencion": "no se decide"}


def stance_phrase(stance: str | None) -> str:
    """``a favor``, ``en contra`` or ``no se decide`` (the stored value ``abstencion``)."""
    if stance is None:
        return "sin postura"
    return _STANCE_PHRASES.get(stance, stance)


def confidence_phrase(value: int | None) -> str:
    """The word scale of a 0-100 confidence, with the number in brackets (decision A47)."""
    if value is None:
        return "sin dato"
    if value <= 20:
        words = "con muy poca seguridad"
    elif value <= 40:
        words = "con poca seguridad"
    elif value <= 60:
        words = "con seguridad media"
    elif value <= 80:
        words = "con bastante seguridad"
    else:
        words = "con mucha seguridad"
    return f"{words} ({value})"


# --------------------------------------------------------------------------- outcome (G44)


def outcome_sentence(outcome: Any, agent_count: int = 0) -> str:
    """One plain sentence for an outcome (``None`` or a label-less outcome: the debate never voted)."""
    label = getattr(outcome, "label", None)
    if outcome is None or label is None:
        return "El debate se cortó antes de votar."
    counts: Mapping[str, int] = dict(getattr(outcome, "counts", {}) or {})
    if label in ("a favor", "en contra"):
        total = agent_count or sum(counts.values())
        return f"Resultado: la mayoría votó {label.upper()} ({counts.get(label, 0)} de {total})."
    if label == "empate":
        return "Hubo empate."
    if label == "sin quorum":
        return "No votaron suficientes personas para decidir."
    if label == "cerrado":
        return "El debate se cerró sin votar."
    return f"Resultado: {label}."


# --------------------------------------------------------------------------- dates (G43)

_MONTHS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)


def spanish_datetime(iso_utc: str, tz: tzinfo | None = None) -> str:
    """``13 de diciembre, 10:15`` from an ISO UTC time. ``tz`` None means the local time zone."""
    try:
        moment = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    local = moment.astimezone(tz) if tz is not None else moment.astimezone()
    return f"{local.day} de {_MONTHS[local.month - 1]}, {local.hour:02d}:{local.minute:02d}"


def _status_words(status_es: str, outcome: str) -> str:
    if status_es == "interrumpido":
        return "se cortó antes de votar"
    if status_es == "cerrado":
        return "se cerró sin votar"
    if status_es == "fallido":
        return "no terminó"
    if outcome in ("a favor", "en contra", "empate", "sin quorum"):
        return "terminó con votación"
    return "terminó"


def result_words(summary: Any) -> str:
    """The result of a saved debate in words (counts only when they are known)."""
    outcome = summary.outcome
    counts: Mapping[str, int] = getattr(summary, "counts", {}) or {}
    total = getattr(summary, "agent_count", 0) or sum(counts.values())
    if outcome in ("a favor", "en contra"):
        return f"{outcome} ({counts.get(outcome, 0)} de {total})" if total else outcome
    if outcome == "empate":
        return "empate"
    if outcome == "sin quorum":
        return "no votaron suficientes"
    return ""


def debate_choice_label(summary: Any, topic_title: str = "", tz: tzinfo | None = None) -> str:
    """``13 de diciembre, 10:15 · terminó con votación · a favor (2 de 3)``. Never the id (G43)."""
    parts: list[str] = []
    if topic_title:
        parts.append(topic_title)
    parts.append(spanish_datetime(summary.created_at, tz) or "fecha desconocida")
    if getattr(summary, "legacy", False):
        parts.append(LEGACY_TAG)
    else:
        parts.append(_status_words(summary.status_es, summary.outcome))
        result = result_words(summary)
        if result:
            parts.append(result)
    label = " · ".join(parts)
    if getattr(summary, "demo", False):
        label += f" {HIDDEN_DEMO_TAG}"
    return label


# --------------------------------------------------------------------------- workspace (R-TXT-1)


def display_name(slug: str, names: Mapping[str, str] | None = None) -> str:
    """The name to show for a character: the known name, else the slug with spaces and a capital letter."""
    if names and slug in names:
        return names[slug]
    text = slug.replace("-", " ").replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _names_list(agents: Sequence[str], names: Mapping[str, str]) -> str:
    return ", ".join(display_name(agent, names) for agent in agents)


def step_reason(step: Any, names: Mapping[str, str]) -> str:
    """The plain reason of a step from its ``reason_key`` and ``reason_params``. Falls back to the CLI text."""
    key = getattr(step, "reason_key", "")
    params: Mapping[str, Any] = getattr(step, "reason_params", {}) or {}
    problems = params.get("problems")
    if problems is not None:
        sentence = _problem_sentence if getattr(step, "key", "") == "situacion" else _briefing_problem_sentence
        return " ".join(text for text in (sentence(problem, names) for problem in problems) if text)
    who = _names_list(list(params.get("agents", [])), names)
    demo = " (de prueba)" if params.get("demo") else ""
    texts: dict[str, str] = {
        "situacion_ready": "La descripción, los personajes y lo que solo sabe cada uno están listos.",
        "cast_ready": "Todos los personajes del tema están creados.",
        "cast_blocked": "Primero elige quién participa.",
        "cast_missing": f"Falta crear a: {who}.",
        "briefing_ready": "Ya miraste lo que piensa cada personaje al empezar.",
        "briefing_blocked": "Primero completa los personajes.",
        "briefing_none": "Todavía no se preparó a los personajes.",
        "debate_ready": "Listo para empezar.",
        "debate_done": f"El debate terminó.{demo}",
        "debate_blocked_no_briefings": "Todavía no se preparó a los personajes.",
        "debate_blocked_failed": "Falta preparar a algunos personajes.",
        "debate_blocked_cast_changed": (
            "Cambiaste quién participa después de la última preparación. Empieza de nuevo con los cambios."
        ),
        "resultado_none": "Todavía no hay un debate terminado."
        + (" Hay un debate que se cortó: puedes verlo o empezar de nuevo." if params.get("interrupted") else ""),
        "resultado_no_outcome": "El debate no tiene resultado.",
    }
    if key == "resultado_done":
        outcome = SimpleNamespace(label=params.get("label"), counts=params.get("counts", {}))
        return outcome_sentence(outcome, int(params.get("agent_count", 0))) + demo
    return texts.get(key) or getattr(step, "reason_es", "")


def detail_text(key: str, params: Mapping[str, Any], names: Mapping[str, str]) -> str | None:
    """The plain text of one extra line of a step (``None``: no plain text, show the CLI text)."""
    who = _names_list(list(params.get("agents", [])), names)
    if key == "params_unreviewed":
        return f"Falta que mires a {who}."
    if key == "stale":
        return f"Cambiaste a {who} después de la última preparación. Empieza de nuevo para que el debate lo tenga en cuenta."
    if key == "relations_stale":
        return (
            "Cambiaste cómo se llevan los personajes después de la última preparación. "
            "Empieza de nuevo para que el debate lo tenga en cuenta."
        )
    if key == "unreviewed_before_debate":
        return f"Todavía no miraste lo que piensa cada uno al empezar ({params.get('count', 0)})."
    if key == "interrupted":
        return "Hay un debate que se cortó. Puedes verlo o empezar de nuevo."
    return None


def _problem_sentence(problem: Mapping[str, Any], names: Mapping[str, str]) -> str:
    kind = problem.get("key")
    agents = problem.get("agents", [])
    if kind == "brief_missing":
        return "Falta escribir la descripción del tema."
    if kind == "template_gaps":
        return TEMPLATE_GAPS_REASON
    if kind == "few_agents":
        return "Faltan personajes: necesitas al menos 2."
    if kind == "private_missing":
        return f"Falta escribir lo que solo sabe: {_names_list(agents, names)}."
    return ""


def _think(agents: Sequence[str], names: Mapping[str, str]) -> str:
    """``piensa Ana`` or ``piensan Ana, Beto`` for a list of characters."""
    return ("piensa " if len(agents) <= 1 else "piensan ") + _names_list(agents, names)


def _briefing_problem_sentence(problem: Mapping[str, Any], names: Mapping[str, str]) -> str:
    kind = problem.get("key")
    agents = problem.get("agents", [])
    who = _names_list(agents, names)
    if kind == "failed":
        return f"No se pudo preparar a: {who}."
    if kind == "cast_changed_new":
        return f"Cambiaste quién participa (nuevos: {who}). Empieza de nuevo con los cambios."
    if kind == "missing":
        return f"Falta preparar a: {who}."
    if kind == "cast_changed_removed":
        return f"Cambiaste quién participa (ya no están: {who}). Empieza de nuevo con los cambios."
    if kind == "unreviewed_stale":
        return f"Falta mirar lo que {_think(agents, names)} (hazlo después de empezar de nuevo)."
    if kind == "unreviewed":
        return f"Falta mirar lo que {_think(agents, names)}."
    return ""


def action_label(action: Any, names: Mapping[str, str]) -> str:
    """The plain label of a suggested action, built from its key and ``params``."""
    key = getattr(action, "key", "")
    params: Mapping[str, Any] = getattr(action, "params", {}) or {}
    agents = list(params.get("agents", []))
    who = _names_list(agents, names)
    if key == "write_brief":
        return "Rellenar las partes entre [[ ]] de la descripción" if params.get("gaps") else "Escribir la descripción del tema"
    if key == "add_agents":
        return "Elegir quién participa (mínimo 2 personajes)"
    if key == "write_private":
        return f"Escribir lo que solo sabe {_names_list(agents[:1], names)}"
    if key == "create_personas":
        return f"Crear los personajes que faltan: {who}"
    if key == "build_briefings":
        return "Hacer que la IA piense el punto de partida de cada personaje"
    if key == "retry_briefings":
        return f"Intentar otra vez con: {who}"
    if key == "build_missing":
        return f"Preparar a los que faltan: {who}"
    if key == "rerun":
        return "Empezar de nuevo con los cambios"
    if key == "review_briefings":
        return f"Mirar lo que piensa cada uno ({params.get('count', len(agents))})"
    if key == "start_debate":
        return "Empezar el debate"
    if key == "view_result":
        return "Ver el resultado"
    return getattr(action, "label_es", "")


def short_action(action: Any, names: Mapping[str, str]) -> str:
    """The action as a short 'te falta' phrase for the hub list (G09)."""
    key = getattr(action, "key", "")
    params: Mapping[str, Any] = getattr(action, "params", {}) or {}
    agents = list(params.get("agents", []))
    if key == "write_private":
        return f"escribir lo que solo sabe {_names_list(agents[:1], names)}"
    if key == "write_brief":
        return "escribir la descripción del tema"
    if key == "add_agents":
        return "elegir quién participa"
    if key == "create_personas":
        return "crear los personajes"
    if key in ("build_briefings", "build_missing", "retry_briefings"):
        return "preparar a los personajes"
    if key == "rerun":
        return "empezar de nuevo con los cambios"
    if key == "review_briefings":
        return "mirar lo que piensa cada uno"
    if key == "start_debate":
        return "empezar el debate"
    if key == "view_result":
        return "ver el resultado"
    return action_label(action, names).lower()


# --------------------------------------------------------------------------- debate settings (G34)

SETTINGS_QUESTIONS: dict[str, tuple[str, str]] = {
    "min_turns_per_agent": (
        "¿Cuántas veces habla como mínimo cada personaje en cada conversación de dos?",
        "Cada conversación dura por lo menos este número de intervenciones de cada uno.",
    ),
    "max_rounds": (
        "¿Cuántas vueltas como máximo?",
        "En cada vuelta, cada personaje habla a solas con otro. Después de la última vuelta se vota.",
    ),
    "plenary": (
        "¿Hacer una reunión general antes de votar?",
        "Al final, todos oyen todo lo dicho antes de votar.",
    ),
    "min_turns_before_early_end": (
        "¿Cuántas veces debe hablar cada uno antes de poder terminar antes de tiempo?",
        "Si los dos quieren dejar de hablar, la conversación termina antes, pero nunca antes de este número.",
    ),
    "max_parallel_pairs": (
        "¿Cuántas conversaciones a la vez?",
        "Todavía no disponible: las conversaciones van de una en una.",
    ),
}


def settings_summary(min_turns: int, max_rounds: int, plenary: bool) -> list[str]:
    """The words after the form: how many times each one talks, how many rounds, the general meeting."""
    lines = [f"Cada persona hablará {min_turns} veces. Habrá hasta {max_rounds} vueltas. Al final se vota."]
    if plenary:
        lines.append("Antes, habrá una reunión general.")
    return lines


# --------------------------------------------------------------------------- live debate key bar (Phase 15)

KEY_BAR = "P Pausar · D Agregar un dato · G Preguntar a un personaje · V Votar ya · S Salir"
KEY_BAR_PAUSED = KEY_BAR.replace("P Pausar", "P Seguir", 1)

DEBATE_STARTED = "El debate empezó. Usa las letras de la barra de abajo."
DEBATE_PAUSED_BY_CTRL_C = "Pausé. Tu trabajo está guardado. Pulsa P para seguir o S para salir."
DEBATE_PAUSE_ASKED = "Pausa pedida: espero a que terminen las intervenciones en curso."
DEBATE_CANCELLED = "Cancelado: no se envió nada."
DEBATE_EMPTY_TEXT = "Texto vacío: no se envió nada."
DEBATE_KEY_PROMPT = "Vuelta {round} de {max} · {state} · pulsa una letra de la barra (Enter = escribir una orden): "
DEBATE_TYPING_PROMPT = "orden> "

DEBATE_ASK_FACT = "Escribe el dato que oirán todos los personajes"
DEBATE_ASK_WHO = "¿A quién le preguntas?"
DEBATE_ASK_WHAT = "¿Qué le preguntas?"
DEBATE_CONFIRM_VOTE = "¿Pasar a votar ya?"
DEBATE_CONFIRM_CLOSE = "¿Cerrar el debate sin votar? (resultado: cerrado)"
DEBATE_CONFIRM_QUIT = "¿Salir del debate? Se guardará como interrumpido"
DEBATE_ASK_PAIR = "¿Qué conversación quieres alargar?"
DEBATE_ASK_MORE_TURNS = "¿Cuántas intervenciones más?"
DEBATE_SAVED_AT = "Debate guardado en: {path}"
DEBATE_LOG_EMPTY = "Todavía no ha pasado nada."
DEBATE_NO_PAIRS = "Todavía no hay conversaciones que alargar."
DEBATE_NO_CHARACTERS = "Todavía no hay personajes en el debate."
DEBATE_EXIT_TITLE = "¿Qué quieres hacer?"
DEBATE_EXIT_OPTIONS: list[tuple[str, str]] = [
    ("quit", "Salir (el debate se guarda como interrumpido)"),
    ("close", "Cerrar el debate sin votar"),
    ("stay", "Volver al debate"),
]
DEBATE_UNKNOWN_CHARACTER = "No conozco a '{given}'. Personajes: {known}."
DEBATE_UNKNOWN_COMMAND = "Comando desconocido '{word}'. Escribe 'ayuda'."
DEBATE_USAGE_MORE = "Uso: mas [número de conversación] [intervenciones]"
DEBATE_USAGE_FACT = "Uso: dato <texto>"
DEBATE_USAGE_PICK = "Escribe el número de la lista."

DEBATE_STATE_ES = {
    "running": "en marcha",
    "paused": "en pausa",
    "voting": "votando",
    "completed": "terminado",
    "closed": "cerrado sin votar",
    "interrupted": "interrumpido",
    "failed": "no pudo seguir",
}
DISCUSSION_STATE_ES = {"pending": "por empezar", "running": "hablando", "ended": "terminada"}
DEBATE_PHASE_ES = {
    "new": "preparando",
    "rounds": "conversaciones de dos",
    "plenary": "reunión general",
    "voting": "votación",
    "done": "terminado",
}

STATUS_HEADER = "Vuelta {round} de {max} · {state} · {phase}"


def status_header(round_no: int, max_rounds: int, state: str, phase: str) -> str:
    """The first line of ``estado``: the phase is left out when it only repeats the state."""
    text = f"Vuelta {round_no} de {max_rounds} · {state}"
    return text if phase == state else f"{text} · {phase}"


STATUS_PAUSED_SUFFIX = " · en pausa"
STATUS_PAIR_COLUMNS = ("Conversación", "Intervenciones", "Estado")
STATUS_STANCE_COLUMNS = ("Personaje", "Postura actual")

# (Spanish word, English word, what it does). The Spanish word comes first everywhere.
DEBATE_COMMAND_HELP: list[tuple[str, str, str]] = [
    ("pausar", "pause", "pausa cuando terminen las intervenciones en curso"),
    ("seguir", "resume", "sigue el debate automático"),
    ("paso", "step", "con el debate en pausa: una sola intervención"),
    ("mas <n> [k]", "more", "k intervenciones más (por defecto 2) en una conversación; sin número te pregunto cuál"),
    ("dato [texto]", "fact", "un dato que oyen todos los personajes (sin texto: se abre el editor)"),
    ("preguntar [nombre] [texto]", "ask", "pregunta en privado a un personaje (sin nombre te muestro la lista)"),
    ("estado", "status", "el detalle de las conversaciones y las posturas"),
    ("registro", "log", "todo lo que ha pasado"),
    ("votar", "vote", "pasa a la votación (con reunión general si está activada)"),
    ("cerrar", "close", "cierra el debate sin votar"),
    ("salir", "q", "sale; el debate se guarda como interrumpido"),
    ("ayuda", "help", "esta ayuda"),
]


def debate_help(keys: bool) -> str:
    """The help of the live debate: the keys (only with the key bar) and the typed words."""
    lines: list[str] = []
    if keys:
        lines += [
            "Teclas (con la línea vacía, sin pulsar Enter):",
            "  P  pausa el debate; en pausa, lo sigue",
            "  D  agrega un dato que oyen todos los personajes",
            "  G  pregunta en privado a un personaje",
            "  V  pasa a votar ya",
            "  S  sale, o cierra el debate sin votar",
            "  ?  esta ayuda",
            "Para escribir una orden pulsa Enter (o escribe / primero). Las órdenes son:",
        ]
    else:
        lines.append("Comandos del moderador:")
    for word, english, description in DEBATE_COMMAND_HELP:
        lines.append(f"  {word:<27}{'(también: ' + english + ')':<19}{description}")
    if keys:
        lines.append("Ctrl+C: con el debate en marcha lo pausa; en pausa pregunta si quieres salir.")
    return "\n".join(lines)


def panel_header(round_no: int, max_rounds: int, state: str, waiting: str | None = None, demo: bool = False) -> str:
    rounds = f"{round_no} de {max_rounds}" if max_rounds else str(round_no)
    text = ("MODO DEMO · " if demo else "") + f"Vuelta {rounds} · {state}"
    if waiting:
        text += f" · espera: {waiting}"
    if state == "pausa solicitada":
        text += " · esperando a que terminen las intervenciones en curso"
    return text


def talked_phrase(done_a: int, done_b: int, budget: int) -> str:
    return f"han hablado {done_a} y {done_b} veces de {budget}"


def changed_mind_phrase(name: str, before: tuple[str, int], after: tuple[str, int]) -> str:
    """``Ana cambió de idea: antes a favor (70), ahora en contra (55)`` (or a confidence-only move)."""
    from ..domain.stance import display_stance

    if before[0] != after[0]:
        return (
            f"{name} cambió de idea: antes {display_stance(before[0])} ({before[1]}), "
            f"ahora {display_stance(after[0])} ({after[1]})"
        )
    if before[1] is None or after[1] is None or before[1] == after[1]:
        return f"{name} sigue con su postura ({display_stance(after[0])})"
    word = "más" if after[1] > before[1] else "menos"
    return f"{name} está {word} seguro de su postura ({display_stance(after[0])}): antes {before[1]}, ahora {after[1]}"


MARK_RED_LINE = "⚑ dijo algo que no acepta"
MARK_WANTS_END = "quiere terminar la conversación"
MARK_RESISTED = "(se resistió a cambiar más)"
