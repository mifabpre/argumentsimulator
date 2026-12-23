"""Entry point of the launchers (the ``simulador`` script).

All launch logic lives here. A launcher only finds ``uv`` and runs this module once.
"""

from __future__ import annotations

import logging
import sys
import traceback
from datetime import UTC, datetime

from . import logging_setup
from .config import load_config
from .storage.jsonio import write_text_atomic
from .storage.paths import DataLayout
from .ui import cli, crash

logger = logging.getLogger(__name__)

EXIT_INTERRUPTED = 130


def _record_crash() -> None:
    """Write the traceback of the exception being handled. Never raises."""
    try:
        if logging_setup.is_configured():
            logger.error("Unexpected crash", exc_info=True)
            return
        logs_dir = DataLayout(load_config().data_root).logs_dir
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        write_text_atomic(logs_dir / f"crash-{stamp}.txt", traceback.format_exc())
    except Exception:  # the crash report must never raise a second crash
        pass


def main(argv: list[str] | None = None) -> int:
    """Run the CLI. With no arguments (a launcher), the exit code is 0 unless Python did not start."""
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        code = cli.main(args)
    except KeyboardInterrupt:
        code = EXIT_INTERRUPTED
    except Exception:  # last line of defence: show a message, never a bare close
        _record_crash()
        crash.show_crash()
        code = 1
    if not args:
        return 0  # the launcher shows its own message only when uv or Python did not start
    return code
