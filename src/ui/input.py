"""User input for every screen: lines, choices, confirmations, numbers and multiline text.

``Cancelled`` and ``Back`` mean "go up one level": every screen catches them. Ctrl+C at any
prompt raises ``Cancelled`` (never kills the app) and EOF raises ``EndOfInput``.

Multiline text opens the user's editor (the configured one, else the graphical text
editor of the system: Notepad, TextEdit or ``xdg-open``). Without an editor, a ``.fin`` terminator block is the fallback, so a pasted
line ``EOF`` is plain content.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from rich.console import Console
from rich.markup import escape

from ..config import load_config
from ..platform_support import EditorCommand, default_editor, system_name
from . import console as ui_console

FIN_MARKER = ".fin"
FAST_RETURN_S = 2.0  # an editor that returns sooner than this probably handed the file to another window
COMMENT_PREFIX = "#>"

Reader = Callable[[str, Sequence[str] | None], str]


class Cancelled(Exception):
    """The user left the current prompt (Ctrl+C or an empty cancel): go up one level."""


class Back(Cancelled):
    """The user typed ``b``: go back one level."""


class EndOfInput(Cancelled):
    """Input ended (EOF): there is nothing more to read."""


def input_reader(prompt: str, completions: Sequence[str] | None = None) -> str:
    """Plain ``input()`` reader (non-TTY and ``--plain``)."""
    return input(prompt)


def make_tty_reader(history_size: int = 200) -> Reader:
    """A reader backed by prompt_toolkit (history, completion), falling back to ``input()``."""
    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.completion import WordCompleter
        from prompt_toolkit.history import InMemoryHistory

        session: PromptSession[str] = PromptSession(history=InMemoryHistory())
    except Exception:  # NoConsoleScreenBufferError and friends: not a real console
        return input_reader

    def read(prompt: str, completions: Sequence[str] | None = None) -> str:
        completer = WordCompleter(list(completions), ignore_case=True) if completions else None
        return session.prompt(prompt, completer=completer)

    return read


def resolve_editor() -> EditorCommand | None:
    """The editor to open, or ``None`` when the ``.fin`` block must be used.

    Order: ``ARGSIM_EDITOR`` > ``settings.json`` > ``VISUAL`` > ``EDITOR`` (all in
    ``load_config``) > the editor of the system. The value ``none`` forces the block.
    """
    editor = load_config().editor
    if editor and editor.strip().lower() == "none":
        return None
    if editor and editor.strip():
        argv = shlex.split(editor, posix=os.name != "nt")
        if os.name == "nt":  # non-POSIX split keeps the quotes around a path with spaces
            argv = [token.strip('"') for token in argv]
        if not argv:
            return None
        is_notepad = Path(argv[0].strip('"')).name.lower() in ("notepad", "notepad.exe")
        return EditorCommand(argv=argv, waits=True, label_es="el Bloc de notas" if is_notepad else "el editor")
    return default_editor(system_name(), os.environ, shutil.which)


def run_editor(editor: EditorCommand, path: Path) -> int:
    """Run the editor on ``path``. A ``.py`` script is run with this interpreter."""
    argv = list(editor.argv)
    if argv and argv[0].lower().endswith(".py"):
        command = [sys.executable, *argv, str(path)]
    elif argv and Path(argv[0].strip().strip('"')).name.lower() in ("notepad", "notepad.exe"):
        # Always the real executable: Windows 11 Notepad may still return at once (see ask_multiline).
        command = ["notepad.exe", *argv[1:], str(path)]
    else:
        command = [*argv, str(path)]
    return subprocess.run(command, check=False).returncode


class Prompter:
    """All the questions a screen can ask. ``read`` is injected so tests can script answers."""

    def __init__(
        self,
        console: Console,
        read: Reader = input_reader,
        editor_runner: Callable[[EditorCommand, Path], int] = run_editor,
        use_editor: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.console = console
        self._read = read
        self._editor_runner = editor_runner
        # False (--plain, no TTY): never open an editor, always the ``.fin`` block.
        self.use_editor = use_editor
        self._clock = clock

    # ------------------------------------------------------------------ primitives

    def read(self, prompt: str, completions: Sequence[str] | None = None) -> str:
        """One raw line. Ctrl+C -> ``Cancelled``; EOF -> ``EndOfInput``."""
        try:
            return self._read(prompt, completions)
        except KeyboardInterrupt:
            self.console.print()
            raise Cancelled from None
        except EOFError:
            raise EndOfInput from None

    def say(self, text: str = "") -> None:
        self.console.print(text, markup=False)

    def warn(self, text: str) -> None:
        ui_console.warn(self.console, text)

    # ------------------------------------------------------------------ questions

    def ask_line(
        self,
        label: str,
        default: str | None = None,
        required: bool = True,
        completions: Sequence[str] | None = None,
    ) -> str:
        """A single line. An empty answer keeps ``default``; with no default it cancels."""
        suffix = f" [{default}]" if default else ""
        hint = " (Enter vacío = cancelar)" if required and default is None else ""
        while True:
            answer = self.read(f"{label}{suffix}{hint}: ", completions).strip()
            if answer:
                return answer
            if default is not None:
                return default
            if required:
                raise Cancelled
            return ""

    def confirm(self, question: str, default: bool = False) -> bool:
        """Yes/no. Anything but an explicit yes is ``default``; Ctrl+C is ``Cancelled``."""
        hint = "S/n" if default else "s/N"
        answer = self.read(f"{question} [{hint}] ").strip().lower()
        if not answer:
            return default
        if answer in ("s", "si", "sí", "y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        return default

    def choose(
        self,
        title: str,
        options: Sequence[tuple[str, str]],
        allow_back: bool = True,
        default: str | None = None,
    ) -> str:
        """Pick one of ``options`` (``(key, label)``) by key or by number. ``b`` goes back.

        Returns the key. Re-asks on an unknown answer. An empty answer picks ``default``.
        """
        self.console.print(f"[title]{escape(title)}[/title]")
        shortcuts: dict[str, str] = {}
        for index, (key, label) in enumerate(options, start=1):
            if len(label) > 3 and label[1:3] == ") ":  # "g) Generar": the letter is a shortcut
                shortcuts[label[0].lower()] = key
                self.console.print(ui_console.menu_text(label, indent="  "))
            else:
                self.console.print(ui_console.menu_text(f"{index}) {label}", indent="  "))
        if allow_back:
            self.console.print(ui_console.menu_text("b) Volver", indent="  "))
        keys = [key for key, _ in options]
        while True:
            answer = self.read("> ", keys).strip()
            lowered = answer.lower()
            if not answer and default is not None:
                return default
            if lowered in shortcuts:
                return shortcuts[lowered]
            if allow_back and lowered in ("b", "volver"):
                raise Back
            if lowered in (key.lower() for key in keys):
                return next(key for key in keys if key.lower() == lowered)
            if answer.isdigit() and 1 <= int(answer) <= len(options):
                return options[int(answer) - 1][0]
            self.warn("Opción no reconocida. Escribe el número o el nombre" + (", o 'b' para volver." if allow_back else "."))

    def ask_int(self, label: str, lo: int, hi: int, default: int | None = None) -> int:
        """An integer in ``[lo, hi]``; re-asks on invalid input. ``b`` goes back."""
        suffix = f" [{default}]" if default is not None else ""
        while True:
            answer = self.read(f"{label} ({lo}-{hi}){suffix}: ").strip()
            if answer.lower() in ("b", "volver"):
                raise Back
            if not answer and default is not None:
                return default
            try:
                value = int(answer)
            except ValueError:
                self.warn(f"'{answer}' no es un número entero entre {lo} y {hi}.")
                continue
            if not lo <= value <= hi:
                self.warn(f"El valor debe estar entre {lo} y {hi} (recibido: {value}).")
                continue
            return value

    # ------------------------------------------------------------------ multiline

    def ask_multiline(self, title: str, initial: str = "", tmp_dir: Path | None = None) -> str | None:
        """Edit a block of text. Returns the text, or ``None`` when the result is empty.

        With an editor: a temp file holding ``initial`` and a Spanish comment header (lines
        starting with ``#>`` are dropped on read). Without one: a ``.fin`` terminated block.
        """
        editor = resolve_editor() if self.use_editor else None
        if editor is None:
            return self._ask_block(title, initial)
        folder = tmp_dir or (load_config().data_root / "tmp")
        folder.mkdir(parents=True, exist_ok=True)
        header = (
            f"{COMMENT_PREFIX} {title}\n"
            f"{COMMENT_PREFIX} Escribe debajo. Las líneas que empiezan con '{COMMENT_PREFIX}' se ignoran.\n"
            f"{COMMENT_PREFIX} Guarda y cierra el editor para continuar; un texto vacío cancela.\n"
        )
        fd, name = tempfile.mkstemp(prefix="edit-", suffix=".txt", dir=folder)
        path = Path(name)
        try:  # the temp file lives until the text has been read AND confirmed
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(header + initial)
            original = path.read_bytes()
            if editor.waits:
                self.say(f"Abriendo {editor.label_es}... guarda y ciérralo para continuar.")
            started = self._clock()
            try:
                code = self._editor_runner(editor, path)
            except OSError as exc:
                self.warn(f"No se pudo abrir {editor.label_es}: {exc}. Usando el modo por bloque.")
                return self._ask_block(title, initial)
            except KeyboardInterrupt:
                raise Cancelled from None
            if code != 0 and not editor.waits:
                self.warn(f"No se pudo abrir {editor.label_es}. Usando el modo por bloque.")
                return self._ask_block(title, initial)
            if code != 0:
                self.warn(f"El editor terminó con el código {code}; se cancela la edición.")
                raise Cancelled
            if not editor.waits:
                # The system opened its own editor and returned at once: wait for the user to save.
                self.say(f"Se abrió {editor.label_es}. Escribe tu texto, guárdalo y vuelve a esta ventana.")
                try:
                    self.read("Cuando hayas guardado, pulsa Enter aquí: ")
                except EndOfInput:
                    pass  # no console to wait on: read what is in the file
            elif self._clock() - started < FAST_RETURN_S and path.read_bytes() == original:
                # Windows 11 Notepad can hand the file to a window that is already open and exit.
                self.warn(
                    "El editor devolvió el control enseguida (quizá abrió el archivo en otra ventana). "
                    "Guarda el texto y cierra el editor; luego pulsa Enter para continuar."
                )
                try:
                    self.read("Pulsa Enter cuando hayas terminado... ")
                except EndOfInput:
                    pass  # no console to wait on: read what is in the file
            data = path.read_bytes()
            text = data.decode("utf-8-sig")
            lines = [line for line in text.splitlines() if not line.startswith(COMMENT_PREFIX)]
            result = "\n".join(lines).strip()
            if data == original and initial.strip():
                if self.confirm("No hubo cambios en el texto. ¿Conservar el valor anterior?", default=True):
                    return initial.strip() or None
                return None
            return result or None
        finally:
            path.unlink(missing_ok=True)

    def _ask_block(self, title: str, initial: str = "") -> str | None:
        """Fallback: type lines until a line with only ``.fin`` (or Ctrl+Z / Ctrl+D)."""
        self.say(f"{title}")
        if initial:
            self.say("Texto actual (se reemplaza con lo que escribas):")
            self.say(initial)
        self.say(f"Escribe el texto y termina con una línea que solo diga {FIN_MARKER} (Ctrl+C cancela).")
        lines: list[str] = []
        while True:
            try:
                line = self.read("")
            except EndOfInput:
                break
            if line.strip() == FIN_MARKER:
                break
            lines.append(line)
        text = "\n".join(lines).strip()
        return text or None
