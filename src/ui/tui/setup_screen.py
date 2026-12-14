"""The model setup assistant, for the person who installs the program (one time).

The audience is the installer, so these screens may name ``opencode`` and the model id.
Nothing here reads, writes or logs a key, a token or a password: the sign-in belongs to
the program ``opencode``, which keeps the credentials in its own store.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from collections.abc import Callable
from typing import Literal

from rich.text import Text

from ...config import UserSettings, load_config
from ...domain._util import utc_now_iso
from ...services.model_check import ModelHealth, check_model
from ...storage.paths import DataLayout
from ...storage.settings import SettingsStore
from .. import console as ui_console
from ..input import Cancelled
from .context import Context

logger = logging.getLogger(__name__)

Which = Callable[[str], str | None]

START_TEXT = "Configuración de la inteligencia artificial. Esto lo hace quien instala el programa, una sola vez."
NO_PROGRAM_TEXT = (
    "No encontré el programa opencode en este equipo. Instálalo (mira LEEME.txt, parte "
    "'Para quien instala') y vuelve a abrir este asistente."
)
TESTING_TEXT = "Probando la conexión..."
TEST_OK_TEXT = "La conexión funciona. La IA respondió."
_FAILURE_SENTENCE = {
    "no_program": "No encontré el programa opencode en este equipo.",
    "start_failed": "No pude iniciar el programa opencode.",
    "call_failed": "La IA no respondió a la prueba.",
    "empty_reply": "La IA respondió con un mensaje vacío.",
}


def needs_first_run(settings: UserSettings) -> bool:
    """True while the assistant has been neither finished nor skipped."""
    return not settings.setup_done_at and not settings.setup_skipped_at


def _which(which: Which | None) -> Which:
    return which if which is not None else shutil.which


def _valid_model_id(text: str) -> bool:
    provider, _, model = text.partition("/")
    return bool(provider.strip() and model.strip()) and " " not in text


def _ask_model(ctx: Context, current: str) -> str:
    choice = ctx.prompter.choose(
        f"Modelo de IA: {current}",
        [("keep", "1) Usar este"), ("other", "2) Escribir otro (formato proveedor/modelo)")],
        allow_back=False,
    )
    if choice == "keep":
        return current
    while True:
        text = ctx.prompter.ask_line("Modelo (proveedor/modelo)").strip()
        if _valid_model_id(text):
            return text
        ctx.prompter.warn("El formato es proveedor/modelo, por ejemplo opencode-go/deepseek-v4.1-flash.")


def _sign_in(ctx: Context, program: str) -> None:
    choice = ctx.prompter.choose(
        "Acceso al proveedor de IA",
        [
            ("login", "1) Iniciar sesión en el proveedor (abre 'opencode auth login' en esta ventana)"),
            ("done", "2) Ya está hecho"),
        ],
        allow_back=False,
    )
    if choice != "login":
        return
    try:
        subprocess.run([program, "auth", "login"], check=False)
    except OSError as exc:
        logger.warning("could not run 'opencode auth login': %s", exc)
        ctx.prompter.warn("No pude abrir el programa opencode en este equipo.")


def _show_failure(ctx: Context, health: ModelHealth) -> None:
    ctx.console.print(Text(_FAILURE_SENTENCE.get(health.reason, _FAILURE_SENTENCE["call_failed"]), style="err"))
    log_path = DataLayout(load_config().data_root).logs_dir / "argsim.log"
    ctx.offer_details([health.details, f"Registro: {log_path}"])


def _finish(ctx: Context, store: SettingsStore, model: str) -> None:
    settings = store.load()
    settings.model = model
    settings.setup_done_at = utc_now_iso()
    store.save(settings)


def model_setup(ctx: Context, store: SettingsStore, which: Which | None = None) -> bool:
    """Program check, model, sign-in and test. True when the choice was saved as done."""
    lookup = _which(which)
    program = lookup("opencode")
    if program is None:
        ui_console.warn(ctx.console, NO_PROGRAM_TEXT)
        return False
    model = _ask_model(ctx, load_config().model)
    _sign_in(ctx, program)
    # The test builds its runtime with the chosen model, so a --model flag or OPENCODE_MODEL cannot hide it.
    trial = ctx.trial_runtime_factory
    factory = (lambda: trial(model)) if trial is not None else ctx.runtime_factory
    while True:
        choice = ctx.prompter.choose(
            "¿Probamos la conexión?",
            [("test", "1) Probar conexión"), ("save", "2) Guardar sin probar"), ("cancel", "3) Cancelar")],
            allow_back=False,
        )
        if choice == "cancel":
            return False
        if choice == "save":
            _finish(ctx, store, model)
            if ctx.health is not None:
                ctx.health.reset()  # nothing was proved: the start check decides
            return True
        ui_console.hint(ctx.console, TESTING_TEXT)
        health = check_model(factory, lookup)
        if health.state == "ok":
            ctx.say(TEST_OK_TEXT)
            _finish(ctx, store, model)
            if ctx.health is not None:
                ctx.health.record_success()
            return True
        _show_failure(ctx, health)


def setup_assistant(ctx: Context, store: SettingsStore, which: Which | None = None) -> bool:
    """The first-run assistant. True when the setup was saved as done; "Saltar" writes the skip."""
    ctx.console.print(Text(START_TEXT, style="title"))
    try:
        choice: Literal["now", "skip"] = ctx.prompter.choose(  # type: ignore[assignment]
            "¿Qué quieres hacer?",
            [("now", "1) Configurar ahora"), ("skip", "2) Saltar (quien use el programa verá un aviso)")],
            allow_back=False,
        )
        if choice == "skip":
            settings = store.load()
            settings.setup_skipped_at = utc_now_iso()
            store.save(settings)
            return False
        return model_setup(ctx, store, which)
    except Cancelled:
        ctx.say("Cancelado: no se guardó nada.")
        return False
