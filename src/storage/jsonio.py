"""JSON read/write helpers: tolerant reads, atomic writes, append-only logs."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def read_json_tolerant(path: Path) -> tuple[Any | None, str | None]:
    """Read a JSON file. Returns ``(data, None)`` or ``(None, warning)``; never raises."""
    target = Path(path)
    try:
        text = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, f"El archivo no existe: {target}"
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"No se pudo leer {target}: {exc}"
    try:
        return json.loads(text), None
    except json.JSONDecodeError as exc:
        return None, f"JSON dañado en {target}: {exc}"


def write_json_atomic(path: Path, data: Any) -> None:
    """Write ``data`` as pretty UTF-8 JSON via a temp file and ``os.replace``."""
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=2, default=str) + "\n")


def write_text_atomic(path: Path, text: str) -> None:
    """Write ``text`` as UTF-8 via a temp file in the same folder and ``os.replace``."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = text
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def append_jsonl(path: Path, obj: Any) -> None:
    """Append one JSON object as a line, flushed and fsynced."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(obj, ensure_ascii=False, default=str)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
        handle.flush()
        os.fsync(handle.fileno())
