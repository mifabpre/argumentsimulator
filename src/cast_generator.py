"""Cast generation: create clashing Personas via the LLM."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import CAST_DIR, ensure_dirs
from .models import Persona
from .opencode_client import DebateRuntime, OpencodeError, extract_json_array

CAST_PROMPT = """Eres un director de reparto para un simulador de debates multiagente.

Diseña {count} participantes de debate para un reparto recurrente. Debatirán
muchas situaciones distintas, así que mantenlos polivalentes pero
PROFUNDAMENTE incompatibles entre sí. El reparto debe chocar: si estas personas
debatieran, estarían genuinamente en desacuerdo — por prioridades de valores
conflictivas, no porque un guion lo diga.

Requisitos:
- Da a cada personaje un arquetipo distinto (p. ej. libertario, ecologista,
  organizador sindical, capitalista de riesgo, jurista, teólogo, ingeniero,
  agricultor, activista).
- Las prioridades de valores deben CONFLICTIVAR de verdad entre personajes (lo
  que uno clasifica primero, otro lo clasifica último). Lista los valores en
  estricto orden de prioridad.
- La persuasibilidad es un entero de 0 a 10. Incluye una MEZCLA: al menos un
  personaje testarudo en torno a 2 (apenas se mueve) y al menos uno abierto en
  torno a 8 (se mueve con buenos argumentos). Varía el resto.
- Cada personaje necesita 1-3 líneas rojas: posiciones que jamás abandonará.
- Los estilos al hablar deben ser claramente distintos (brusco, académico,
  campechano, legalista, sarcástico, apasionado, técnico...).
- Mantén nombres y slugs distintos. Los slugs van en kebab-case.

Devuelve UN array JSON con exactamente {count} objetos y NADA más. Cada objeto
debe usar EXACTAMENTE estas claves:
{{"slug": "kebab-case", "name": "Full Name", "archetype": "...", "values": ["highest priority", "...", "lowest priority"], "persuasibility": 5, "speaking_style": "...", "red_lines": ["...", "..."], "background": "one or two sentences"}}

Responde en español de España."""


def _safe_slug(slug: str, taken: set[str]) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", slug.strip().lower()).strip("-")
    if not cleaned:
        cleaned = "persona"
    candidate = cleaned
    counter = 2
    while candidate in taken:
        candidate = f"{cleaned}-{counter}"
        counter += 1
    taken.add(candidate)
    return candidate


def parse_personas(raw: str) -> list[Persona]:
    """Parse the model's JSON array into validated Personas."""
    data = extract_json_array(raw)
    if data is None:
        raise OpencodeError(
            "El modelo no devolvió un array JSON de personajes. Reintenta el comando."
        )
    if not isinstance(data, list) or not data:
        raise OpencodeError("El modelo devolvió una lista de personajes vacía. Reintenta el comando.")

    personas: list[Persona] = []
    taken: set[str] = set()
    for item in data:
        if not isinstance(item, dict):
            continue
        slug = _safe_slug(str(item.get("slug", "")), taken)
        item["slug"] = slug
        personas.append(Persona.model_validate(item))
    if not personas:
        raise OpencodeError("No se pudieron analizar personajes válidos de la salida del modelo.")
    return personas


def save_persona(persona: Persona) -> Path:
    """Persist one persona as ``CAST_DIR/<slug>.json`` (UTF-8, pretty JSON)."""
    ensure_dirs()
    target = CAST_DIR / f"{persona.slug}.json"
    target.write_text(persona.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return target


def generate(count: int, model: str | None = None) -> list[Persona]:
    """Generate ``count`` personas and persist one JSON file per persona."""
    ensure_dirs()
    prompt = CAST_PROMPT.format(count=count)

    with DebateRuntime(model) as runtime:
        raw = runtime.one_shot(prompt)

    personas = parse_personas(raw)
    written: list[Path] = []
    for persona in personas:
        written.append(save_persona(persona))

    for persona in personas:
        print(
            f"[cast] {persona.slug}: {persona.name} ({persona.archetype}) "
            f"persuasibilidad={persona.persuasibility} "
            f"líneas rojas={len(persona.red_lines)}"
        )
    print(f"[cast] escritos {len(written)} archivo(s) de personaje en {CAST_DIR}")
    return personas


def load_persona(slug: str) -> Persona:
    target = CAST_DIR / f"{slug}.json"
    if not target.exists():
        raise OpencodeError(
            f"El personaje '{slug}' no se encuentra en {CAST_DIR}. Ejecuta 'cast generate' primero."
        )
    return Persona.model_validate_json(target.read_text(encoding="utf-8"))


def load_all_personas() -> dict[str, Persona]:
    personas: dict[str, Persona] = {}
    for target in sorted(CAST_DIR.glob("*.json")):
        persona = Persona.model_validate_json(target.read_text(encoding="utf-8"))
        personas[persona.slug] = persona
    return personas


def list_cast() -> list[Persona]:
    return sorted(load_all_personas().values(), key=lambda p: p.slug)