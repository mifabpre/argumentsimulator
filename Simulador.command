#!/bin/sh
# Launcher for macOS (opens in Terminal on a double-click). All launch logic lives in src/launch.py.
cd "$(dirname "$0")" || exit 1
if ! command -v uv >/dev/null 2>&1; then
  for dir in "$HOME/.local/bin" "$HOME/.cargo/bin"; do
    if [ -x "$dir/uv" ]; then
      PATH="$dir:$PATH"
      export PATH
      break
    fi
  done
fi
if ! command -v uv >/dev/null 2>&1; then
  echo
  echo "Falta una herramienta del programa (uv). Pide ayuda a quien te lo instaló."
  echo
  printf "Pulsa Enter para cerrar esta ventana. "
  read -r _answer
  exit 1
fi
UV_PROJECT_ENVIRONMENT=.venv-simulador
export UV_PROJECT_ENVIRONMENT
uv run --frozen simulador "$@"
status=$?
if [ "$status" -ne 0 ]; then
  echo
  echo "El programa no pudo arrancar. Pide ayuda a quien te lo instaló."
  echo
  printf "Pulsa Enter para cerrar esta ventana. "
  read -r _answer
  exit 1
fi
exit 0
