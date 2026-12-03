# argumentsimulator

Spanish-language CLI that runs a multi-agent LLM debate through the opencode
SDK. A human acts as moderator.

## Install

Requires Python 3.10 or newer.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

On Linux and macOS the second command is
`.venv/bin/python -m pip install -e ".[dev]"`.

## Run

```powershell
.venv\Scripts\python.exe -m src --help
```

The suite runs with:

```powershell
.venv\Scripts\python.exe -m pytest -q
```
