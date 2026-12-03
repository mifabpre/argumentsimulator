"""Colored console output helpers with zero extra dependencies.

Colors are plain ANSI escape sequences. They are enabled only when the target
stream is an interactive TTY, so piped or redirected output (transcripts,
verification scripts, logs) stays free of escape codes.

Nothing here ever touches file writes: callers keep writing plain text to disk,
and these helpers are only used for what is printed to the terminal.
"""

from __future__ import annotations

import os
import sys
from typing import TextIO

RESET = "\033[0m"

_STYLES: dict[str, str] = {
    "red": "\033[31m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "blue": "\033[34m",
    "magenta": "\033[35m",
    "cyan": "\033[36m",
    "bold": "\033[1m",
    "dim": "\033[2m",
}

# Resolved once per process; None means "not decided yet".
_state: bool | None = None


def _stream_supports_color(stream: TextIO) -> bool:
    """A stream gets colors only when it is an interactive TTY."""
    if os.environ.get("NO_COLOR"):
        return False
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):
        return False


def _enable_windows_vt() -> None:
    """Best-effort: turn on ANSI processing for the Windows console.

    Uses ``SetConsoleMode`` first and falls back to the ``os.system("")``
    trick. Never raises: a console that refuses ANSI simply stays plain.
    """
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32

        kernel32.GetStdHandle.restype = ctypes.c_void_p
        kernel32.GetStdHandle.argtypes = [ctypes.c_uint32]
        handle = kernel32.GetStdHandle(0xFFFFFFF5)  # STD_OUTPUT_HANDLE (-11)
        if handle:
            kernel32.GetConsoleMode.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_uint32),
            ]
            kernel32.GetConsoleMode.restype = ctypes.c_int
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                enable_virtual_terminal_processing = 0x0004
                kernel32.SetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
                kernel32.SetConsoleMode.restype = ctypes.c_int
                if kernel32.SetConsoleMode(
                    handle, mode.value | enable_virtual_terminal_processing
                ):
                    return
    except Exception:
        pass
    try:
        os.system("")
    except Exception:
        pass


def init(stream: TextIO | None = None) -> bool:
    """Resolve once whether colors are enabled, enabling VT when needed."""
    global _state
    if _state is not None:
        return _state
    target = stream if stream is not None else sys.stdout
    _state = _stream_supports_color(target)
    if _state:
        _enable_windows_vt()
    return _state


def enabled() -> bool:
    """True when colored output is currently active."""
    return init()


def c(text: object, *styles: str) -> str:
    """Return text wrapped in the requested ANSI styles (plain when disabled)."""
    plain = str(text)
    if not styles or not init():
        return plain
    prefix = "".join(_STYLES.get(style, "") for style in styles)
    if not prefix:
        return plain
    return f"{prefix}{plain}{RESET}"


def cprint(text: object = "", *styles: str, **kwargs: object) -> None:
    """print() with optional ANSI styles."""
    print(c(text, *styles), **kwargs)


def red(text: object) -> str:
    return c(text, "red")


def green(text: object) -> str:
    return c(text, "green")


def yellow(text: object) -> str:
    return c(text, "yellow")


def cyan(text: object) -> str:
    return c(text, "cyan")


def bold(text: object) -> str:
    return c(text, "bold")


def dim(text: object) -> str:
    return c(text, "dim")


def error(text: object) -> str:
    """Format an error line: red '[error] ...'."""
    return f"{c('[error]', 'bold', 'red')} {text}"


def warn(text: object) -> str:
    """Format a warning line in yellow."""
    return c(text, "yellow")


def success(text: object) -> str:
    """Format a success line in green."""
    return c(text, "green")


__all__ = [
    "RESET",
    "init",
    "enabled",
    "c",
    "cprint",
    "red",
    "green",
    "yellow",
    "cyan",
    "bold",
    "dim",
    "error",
    "warn",
    "success",
]
