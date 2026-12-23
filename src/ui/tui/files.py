"""Opening a folder in the file manager of the system (shared by the settings and the export)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from ...platform_support import open_folder_command, system_name
from .context import Context


def open_folder(ctx: Context, folder: Path) -> None:
    """Open ``folder`` in the file manager. When that is not possible, say where it is."""
    command = open_folder_command(system_name(), folder, shutil.which)
    if command is None:
        ctx.say(f"No pude abrir la carpeta desde aquí. Está en: {folder}")
        return
    try:
        subprocess.run(command, check=False)
    except OSError:
        ctx.say(f"No pude abrir la carpeta desde aquí. Está en: {folder}")
