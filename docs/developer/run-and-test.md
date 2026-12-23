# Start, test and lint

This document gives the commands for a developer. The module map is in [architecture.md](architecture.md). The conventions and the glossary are in [project.md](../../project.md).

## Requirements

- Python 3.11 or newer. The package declares `requires-python = ">=3.11"` in `pyproject.toml`.
- `uv` for the launchers. The `.python-version` file selects Python 3.13 for the `uv` environment.
- The `opencode` server 2.x. The adapter starts `opencode serve` itself, and the user signs in through `opencode auth login`.
- An optional text editor for multiline input. Without one, the program uses the `.fin` block.

## Developer install

From the repository root on Windows:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

On macOS and Linux:

```bash
python -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
```

The runtime dependencies are `pydantic`, `rich` and `prompt_toolkit`. The `dev` extra adds `pytest` and `ruff`. `requirements.txt` holds only `-e .`, so `pyproject.toml` stays the single source of truth.

## Start the program

| Command | Result |
| --- | --- |
| `.venv\Scripts\python.exe main.py` | The TUI screens with `rich` and `prompt_toolkit` |
| `.venv\Scripts\python.exe main.py --plain` | The same screens as plain text |
| `.venv\Scripts\python.exe main.py --fake` | The TUI in demo mode with a canned runtime |
| `.venv\Scripts\python.exe -m src` | The same entry point as `main.py` |
| `.venv\Scripts\python.exe -m src --help` | The CLI help and the list of subcommands |
| `.venv\Scripts\python.exe -m src situation status --name <slug>` | The five workspace steps for one situation |

On macOS and Linux, use the `python` program of your virtual environment in place of `.venv\Scripts\python.exe`.

With no arguments and a TTY, the CLI starts the TUI. Without a TTY, it starts the same screens in plain mode. `--fake` prints a demo banner and marks the recorded model as `demo`.

## Launchers

The three launchers are `Simulador.bat` for Windows, `Simulador.command` for macOS and `simulador.sh` for Linux. Each launcher does three things:

1. It finds `uv` in `PATH` or in a standard user folder.
2. It sets `UV_PROJECT_ENVIRONMENT=.venv-simulador`.
3. It starts `uv run --frozen simulador`.

The `simulador` script points to `src.launch:main` in `pyproject.toml`. The launchers hold no Python code, no `pip` command and no installer. A missing `uv` gives the message in `LEEME.txt` and exit code 1.

The `tests/test_launchers_static.py` test reads the launchers as text. No test starts `uv`, a launcher or a real editor.

## Global options

| Option | Effect |
| --- | --- |
| `--data-root PATH` | Use `PATH` as the data root instead of the repository root |
| `--log-level LEVEL` | Set the log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `--plain` | Use plain text without colors or panels |
| `--fake` | Turn on demo mode: all model requests use canned replies |
| `--model MODEL` | Set the model id in `provider/model` form |
| `--help` | Show the help of the current command |

The global options go before the subcommand. Example: `python -m src --plain debate list`.

## Subcommands

```text
situation  init | templates | list | show | status | edit | add-agent | remove-agent | duplicate
situation  private edit
cast       generate | propose | review | create | list | interview | duplicate | edit
override   show | set | clear
relation   show | set | clear | propose
briefing   build | show | review | accept
debate     run | rerun | list | replay | compare
transcript show | list
setup      [--check]
migrate    [--dry-run]
```

Every subcommand accepts `--help`. `tests/test_cli.py` checks that each command path exits with code 0 on `--help`.

Common examples on Windows:

```powershell
.venv\Scripts\python.exe -m src situation init --name mi-situacion
.venv\Scripts\python.exe -m src situation status --name mi-situacion
.venv\Scripts\python.exe -m src briefing build --situation mi-situacion
.venv\Scripts\python.exe -m src debate run --situation mi-situacion --fake --yes
.venv\Scripts\python.exe -m src --plain debate run --situation mi-situacion --fake --yes --max-rounds 1
.venv\Scripts\python.exe -m src debate list
.venv\Scripts\python.exe -m src debate replay <debate-id> --situation mi-situacion --export md
.venv\Scripts\python.exe -m src setup --check
```

The `debate run` options are `--min-turns`, `--max-rounds`, `--early-end-after`, `--plenary`, `--parallel`, `--model`, `--fake`, `--yes` and `--no-input`. The `--parallel` value above 1 prints a notice that pairs still run one at a time.

## Environment variables

| Variable | Use |
| --- | --- |
| `ARGSIM_HOME` | The data root when `--data-root` is absent |
| `OPENCODE_MODEL` | The model id when `--model` and `settings.json` do not set one |
| `ARGSIM_EDITOR` | The editor command, or `none` for the `.fin` block |
| `ARGSIM_LLM_TIMEOUT` | Seconds per model request, default 300 |
| `ARGSIM_LOG_LEVEL` | The log level when `--log-level` is absent |
| `VISUAL`, `EDITOR` | The fallback editor after `ARGSIM_EDITOR` and `settings.json` |

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | The command finished with success |
| 1 | A handled error |
| 2 | A usage error from argparse or a missing argument |
| 130 | Ctrl+C interruption |

`launch.main` with no arguments gives exit code 0 for a normal end, for Ctrl+C and for a crash that it showed. With arguments it gives the CLI exit code.

## Tests

Start the focused suite from the repository root:

```powershell
.venv\Scripts\python.exe -m pytest -q
```

On macOS and Linux, use the `python` program of your virtual environment with `-m pytest -q`. To start one module or one test:

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_voting.py
.venv\Scripts\python.exe -m pytest -q tests/test_voting.py::test_a_failed_vote_is_sin_respuesta_never_an_abstention
```

The test setup in `tests/conftest.py` does this for every test:

- It sets `ARGSIM_HOME` to a temporary folder under `tmp_path`. No test reads or writes the real `cast/`, `situations/` or `debates/` folders.
- It sets `ARGSIM_EDITOR=none`, so multiline input uses the `.fin` block.
- The autouse `no_network` fixture blocks a socket connect to a host outside loopback. It also replaces `src.llm.opencode_adapter._spawn`, so no real opencode server starts.
- It resets the CLI overrides and the logging handlers.

`pytest` reads `testpaths = ["tests"]` and `addopts = "--strict-markers"` from `pyproject.toml`. The registered marker is `network`. The default suite needs no network.

Test groups:

| Area | Test files |
| --- | --- |
| Domain and models | `tests/test_models.py`, `tests/test_domain_models.py`, `tests/test_domain_persona.py` |
| Storage and paths | `tests/test_paths.py`, `tests/test_jsonio.py`, `tests/test_store_*.py`, `tests/test_migration.py` |
| Engine | `tests/test_voting.py`, `tests/test_pairing.py`, `tests/test_protocol.py`, `tests/test_enforcement.py`, `tests/test_engine_events.py`, `tests/test_engine_prompts.py`, `tests/test_engine_schedule.py`, `tests/test_runner.py` |
| Model access | `tests/test_fake_runtime.py`, `tests/test_opencode_http.py`, `tests/test_opencode_import_guard.py`, `tests/test_parsing.py` |
| Services | `tests/test_service_*.py`, `tests/test_interview.py`, `tests/test_relations.py`, `tests/test_duplicate.py`, `tests/test_templates.py`, `tests/test_compare.py`, `tests/test_replay.py` |
| CLI and TUI | `tests/test_cli*.py`, `tests/test_tui_*.py`, `tests/test_plain_text.py`, `tests/test_ui_*.py`, `tests/test_debate_key_bar.py`, `tests/test_guided_workspace.py` |
| Structure and packaging | `tests/test_import_rules.py`, `tests/test_packaging.py`, `tests/test_launchers_static.py`, `tests/test_launch.py`, `tests/test_platform_support.py` |

Golden text files sit in `tests/golden/`. Fixtures sit in `tests/fixtures/`.

## Lint

Start ruff from the repository root:

```powershell
.venv\Scripts\ruff.exe check src tests
```

The ruff settings in `pyproject.toml` use line length 100, target Python 3.11 and the rule groups `E`, `F`, `I`, `B` and `UP`. Ruff ignores `E501` because the Spanish prompt strings are long.

## Model check and setup

`python -m src setup --check` makes one real request through the adapter and returns 0 when the model answers. On a failure it prints the reason and the technical details, and returns 1.

The TUI setup assistant runs on the first start until the user finishes or selects `Saltar`. It stores `model`, `setup_done_at` or `setup_skipped_at` in `<data_root>/settings.json`. The assistant runs `opencode auth login`. The app stores no key or token.

## Logs and crash files

- The rotating log is `<data_root>/logs/argsim.log` with 1 MB per file and 3 backups.
- A crash before logging setup writes `<data_root>/logs/crash-<stamp>.txt`.
- Logs never go to stdout. `src/logging_setup.py` owns the handlers.

## Documentation checks

The documents in `project.md`, `docs/developer/`, `docs/user/` and `docs/agents/` use ASD-STE100 English. The `asd-ste100` skill provides the linter `ste-lint.py`. Run it on each Markdown file and fix each `advisory-free` finding. The vocabulary checker `ste-vocab-check.py` in the same skill reads the glossary in `project.md` as its allow-list.

## Related documents

- [architecture.md](architecture.md) describes the modules and the data flow.
- [decisions.md](decisions.md) explains the design decisions.
- [extending.md](extending.md) lists the edit locations.
- [docs/user/guide.md](../user/guide.md) is the user manual.
- [docs/agents/map.md](../agents/map.md) is the agent map.
