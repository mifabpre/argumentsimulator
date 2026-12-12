"""Root shim so the CLI runs as `python main.py` from the repository root."""

from __future__ import annotations

from src.ui.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
