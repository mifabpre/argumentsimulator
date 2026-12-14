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
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.markup import escape
from rich.text import Text

from ..config import load_config
from ..platform_support import EditorCommand, default_editor, system_name
from . import console as ui_console
from . import texts

FIN_MARKER = ".fin"
FAST_RETURN_S = 2.0  # an editor that returns sooner than this probably handed the file to another window
COMMENT_PREFIX = "#>"

# A reader takes the prompt and the completions. A TTY reader also takes ``toolbar`` (see ``make_tty_reader``).
Reader = Callable[..., str]
Toolbar = Callable[[str], str]
HELP_WORDS = ("?", "ayuda")
PROMPT_ARROW = Text("> ", style="key")


class Cancelled(Exception):
    """The user left the current prompt (Ctrl+C or an empty cancel): go up one level."""


class Back(Cancelled):
    """The user typed ``b``: go back one level."""


class Interrupted(Cancelled):
    """The user pressed Ctrl+C at a prompt: go up one level and say the work is kept."""


class EndOfInput(Cancelled):
    """Input ended (EOF): there is nothing more to read."""


def input_reader(
    prompt: str, completions: Sequence[str] | None = None, toolbar: Toolbar | None = None, styled: str | None = None
) -> str:
    """Plain ``input()`` reader (non-TTY and ``--plain``). It ignores ``toolbar`` and ``styled``."""
    return input(prompt)


def make_tty_reader(history_size: int = 200) -> Reader:
    """A reader backed by prompt_toolkit (history, completion), falling back to ``input()``."""
    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.completion import WordCompleter
        from prompt_toolkit.formatted_text import ANSI
        from prompt_toolkit.history import InMemoryHistory

        session: PromptSession[str] = PromptSession(history=InMemoryHistory())
    except Exception:  # NoConsoleScreenBufferError and friends: not a real console
        return input_reader

    def read(
        prompt: str, completions: Sequence[str] | None = None, toolbar: Toolbar | None = None, styled: str | None = None
    ) -> str:
        completer = WordCompleter(list(completions), ignore_case=True) if completions else None
        # ``session.prompt(bottom_toolbar=None)`` keeps the previous toolbar, so set it for every prompt.
        session.bottom_toolbar = (lambda: toolbar(session.default_buffer.text)) if toolbar is not None else None
        try:
            return session.prompt(ANSI(styled) if styled else prompt, completer=completer)
        finally:
            session.bottom_toolbar = None

    read.supports_toolbar = True  # type: ignore[attr-defined]
    read.supports_styled = True  # type: ignore[attr-defined]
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

    def read(
        self,
        prompt: str,
        completions: Sequence[str] | None = None,
        toolbar: Toolbar | None = None,
        styled: Text | None = None,
    ) -> str:
        """One raw line. Ctrl+C -> ``Cancelled``; EOF -> ``EndOfInput``.

        ``toolbar`` maps the text typed so far to a line shown under the prompt. ``styled`` is the same
        prompt with colours (its ``plain`` is ``prompt``). Only a reader that supports them (the TTY reader)
        gets them, and ``styled`` only on a colour terminal, so ``--plain`` and pipes see ``prompt`` alone.
        """
        kwargs: dict[str, Any] = {}
        if toolbar is not None and getattr(self._read, "supports_toolbar", False):
            kwargs["toolbar"] = toolbar
        if styled is not None and getattr(self._read, "supports_styled", False) and self._colors():
            kwargs["styled"] = ui_console.ansi_prompt(styled)
        try:
            return self._read(prompt, completions, **kwargs)
        except KeyboardInterrupt:
            self.console.print()
            raise Interrupted from None
        except EOFError:
            raise EndOfInput from None

    def _colors(self) -> bool:
        return self.console.is_terminal and not self.console.no_color

    def read_styled(
        self, text: Text, completions: Sequence[str] | None = None, toolbar: Toolbar | None = None
    ) -> str:
        """``read`` with a coloured prompt; the reader still gets ``text.plain`` as the prompt."""
        return self.read(text.plain, completions, toolbar, styled=text)

    def echo(self, text: str) -> None:
        """User-provided text (a brief, a title, a previous value) exactly as it is: never a status colour."""
        self.console.print(Text(text))

    def say(self, text: str = "") -> None:
        """One message line. Status messages ("Guardado...", "Añadido...") get their colour from their first words."""
        self.console.print(ui_console.say_text(text))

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
        hint = f" {texts.ASK_LINE_HINT}" if required and default is None else ""
        prompt = ui_console.prompt_text(label, f"{suffix}{hint}").append(": ")
        while True:
            answer = self.read_styled(prompt, completions).strip()
            if answer:
                return answer
            if default is not None:
                return default
            if required:
                raise Cancelled
            return ""

    def confirm(self, question: str, default: bool = False) -> bool:
        """Yes/no. Enter picks ``default``; any other answer asks again; Ctrl+C is ``Cancelled``."""
        default_word = "Sí" if default else "No"
        prompt = ui_console.prompt_text(
            question, f" Escribe S para sí o N para no. Si solo pulsas Enter, se elige {default_word}. "
        )
        while True:
            answer = self.read_styled(prompt).strip().lower()
            if not answer:
                return default
            if answer in ("s", "si", "sí", "y", "yes"):
                return True
            if answer in ("n", "no"):
                return False
            self.warn(texts.CONFIRM_RETRY)

    def choose(
        self,
        title: str,
        options: Sequence[tuple[str, str | Text]],
        allow_back: bool = True,
        default: str | None = None,
        aliases: Mapping[str, str] | None = None,
        help_text: str | None = None,
        complete_keys: bool = True,
    ) -> str:
        """Pick one of ``options`` (``(key, label)``) by number. ``b`` goes back.

        Always shows numbers. A label of the form ``"g) Generar"`` shows as ``"1) Generar"`` and the
        letter ``g`` stays a hidden shortcut; so do ``aliases`` (alias to key) and the typed key.
        Returns the key. Re-asks on an unknown answer. An empty answer picks ``default``.
        With ``help_text``, ``?`` and ``ayuda`` show it and ask again.
        """
        self.console.print(f"[title]{escape(title)}[/title]")
        shortcuts: dict[str, str] = {alias.lower(): key for alias, key in (aliases or {}).items()}
        for index, (key, label) in enumerate(options, start=1):
            if isinstance(label, Text):  # a label with its own styles (character names, status words)
                line = Text("  ")
                line.append(f"{index})", style="key")
                line.append(" ")
                line.append_text(label)
                self.console.print(line)
                continue
            text = label
            if len(label) > 3 and label[1:3] == ") ":  # "g) Generar": the letter is a hidden shortcut
                shortcuts.setdefault(label[0].lower(), key)
                text = label[3:]
            self.console.print(ui_console.menu_text(f"{index}) {text}", indent="  "))
        if allow_back:
            self.console.print(ui_console.menu_text("b) Volver", indent="  "))
        keys = [key for key, _ in options]
        while True:
            answer = self.read_styled(PROMPT_ARROW, keys if complete_keys else None).strip()
            lowered = answer.lower()
            if help_text is not None and lowered in HELP_WORDS:
                self.say(help_text)
                continue
            if not answer and default is not None:
                return default
            exact = next((key for key in keys if key == answer), None)
            if exact is not None:  # a key that is itself a digit string beats the position
                return exact
            if answer.isdigit() and 1 <= int(answer) <= len(options):
                return options[int(answer) - 1][0]
            if lowered in shortcuts:
                return shortcuts[lowered]
            if allow_back and lowered in ("b", "volver"):
                raise Back
            if lowered in (key.lower() for key in keys):
                return next(key for key in keys if key.lower() == lowered)
            self.warn("No entendí esa opción. Escribe el número" + (", o b para volver." if allow_back else "."))

    def ask_int(
        self, label: str, lo: int, hi: int, default: int | None = None, help_text: str | None = None
    ) -> int:
        """An integer in ``[lo, hi]``; re-asks on invalid input. ``b`` goes back. ``?`` shows ``help_text``."""
        suffix = f" [{default}]" if default is not None else ""
        prompt = ui_console.prompt_text(label, f" ({lo}-{hi}){suffix}").append(": ")
        while True:
            answer = self.read_styled(prompt).strip()
            if answer.lower() in ("b", "volver"):
                raise Back
            if help_text is not None and answer.lower() in HELP_WORDS:
                self.say(help_text)
                continue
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

    def ask_scaled_int(
        self,
        label: str,
        lo: int,
        hi: int,
        default: int | None,
        describe: Callable[[int], str],
        help_text: str | None = None,
    ) -> int:
        """Like ``ask_int``, with the matching word of the number: in a toolbar while the user types.

        Without a toolbar (plain mode) the word is printed after a valid number, for example ``7 = bastante``.
        """

        def toolbar(text: str) -> str:
            try:
                value = int(text.strip())
            except ValueError:
                return ""
            return f"= {describe(value)}" if lo <= value <= hi else ""

        suffix = f" [{default}]" if default is not None else ""
        prompt = ui_console.prompt_text(label, f" ({lo}-{hi}){suffix}").append(": ")
        has_toolbar = getattr(self._read, "supports_toolbar", False)
        while True:
            answer = self.read_styled(prompt, toolbar=toolbar).strip()
            if answer.lower() in ("b", "volver"):
                raise Back
            if help_text is not None and answer.lower() in HELP_WORDS:
                self.say(help_text)
                continue
            if not answer and default is not None:
                value = default
            else:
                try:
                    value = int(answer)
                except ValueError:
                    self.warn(f"'{answer}' no es un número entero entre {lo} y {hi}.")
                    continue
                if not lo <= value <= hi:
                    self.warn(f"El valor debe estar entre {lo} y {hi} (recibido: {value}).")
                    continue
            if not has_toolbar:
                self.console.print(Text(f"{value} = ", style="hint").append(describe(value), style="emphasis"))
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
        header = f"{COMMENT_PREFIX} {title}\n{COMMENT_PREFIX} {texts.EDITOR_HEADER_LINE}\n"
        fd, name = tempfile.mkstemp(prefix="edit-", suffix=".txt", dir=folder)
        path = Path(name)
        try:  # the temp file lives until the text has been read AND confirmed
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(header + initial)
            original = path.read_bytes()
            if editor.waits:
                if editor.label_es == "el Bloc de notas":
                    self.say(texts.NOTEPAD_LINE)
                else:
                    self.say(
                        f"Se abrirá {editor.label_es}. Escribe tu texto, guárdalo y cierra la ventana. "
                        "Después vuelve aquí."
                    )
            started = self._clock()
            try:
                code = self._editor_runner(editor, path)
            except OSError:
                self.warn(f"No pude abrir {editor.label_es}. Vas a escribir aquí, en esta ventana.")
                return self._ask_block(title, initial)
            except KeyboardInterrupt:
                raise Interrupted from None
            if code != 0 and not editor.waits:
                self.warn(f"No pude abrir {editor.label_es}. Vas a escribir aquí, en esta ventana.")
                return self._ask_block(title, initial)
            if code != 0:
                self.warn(texts.EDITOR_CLOSED_NO_SAVE)
                raise Cancelled
            if not editor.waits:
                # The system opened its own editor and returned at once: wait for the user to save.
                self.say(f"Se abrió {editor.label_es}. Escribe tu texto, guárdalo y vuelve a esta ventana.")
                self._wait_until_done()
            elif self._clock() - started < FAST_RETURN_S and path.read_bytes() == original:
                # Windows 11 Notepad can hand the file to a window that is already open and exit.
                self._wait_until_done()
            data = path.read_bytes()
            text = data.decode("utf-8-sig")
            lines = [line for line in text.splitlines() if not line.startswith(COMMENT_PREFIX)]
            result = "\n".join(lines).strip()
            if data == original and initial.strip():
                if self.confirm(texts.EDITOR_NO_CHANGE_QUESTION, default=True):
                    return initial.strip() or None
                return None
            return result or None
        finally:
            path.unlink(missing_ok=True)

    def _wait_until_done(self) -> None:
        """Ask "¿Terminaste?" until the user says yes (the editor window may still be open)."""
        try:
            while not self.confirm(texts.EDITOR_FAST_RETURN_QUESTION, default=True):
                pass
        except EndOfInput:
            pass  # no console to wait on: read what is in the file

    def _ask_block(self, title: str, initial: str = "") -> str | None:
        """Fallback: type lines until a line with only ``.fin`` (or Ctrl+Z / Ctrl+D)."""
        self.echo(title)
        if initial:
            self.say("Texto que había (lo que escribas lo reemplaza):")
            self.echo(initial)
        self.say(texts.BLOCK_INSTRUCTIONS)
        lines: list[str] = []
        while True:
            try:
                line = self.read(f"(línea {len(lines) + 1}) ")
            except EndOfInput:
                break
            if line.strip() == FIN_MARKER:
                break
            lines.append(line)
        text = "\n".join(lines).strip()
        return text or None
