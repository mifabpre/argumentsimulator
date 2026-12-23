# argumentsimulator

Spanish-language terminal app that runs a multi-agent LLM debate through the opencode
server (opencode 2.x, started and driven over HTTP). You are the moderator.

## Install

Requires Python 3.11 or newer.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

On Linux and macOS use `.venv/bin/python -m pip install -e ".[dev]"`.

## First run

```powershell
.venv\Scripts\python.exe main.py            # the workspace screens (rich + prompt_toolkit)
.venv\Scripts\python.exe main.py --plain    # same screens as plain text (also used without a TTY)
.venv\Scripts\python.exe main.py --fake     # the debate uses a canned model (no network)
```

The start screen lists your situations with their progress. Open one to see its workspace.

## The 5 steps

Every situation follows the same fixed pipeline. The workspace shows each step as
`hecho`, `pendiente` or `bloqueado` (with the reason) and ONE suggested next action:
press Enter to run it, or `1`-`5` to open a step.

1. **Situación**: the shared brief, the agents and each agent's private knowledge.
2. **Elenco**: generate personas, create one from a free description (the model proposes
   every field and the 5 parameters, you review each value), edit, or pick existing ones.
3. **Briefing**: optionally fix stance, confidence or opinion per agent (overrides), build the
   briefings, review and edit each one, or re-run with the current personas.
4. **Debate**: private pair discussions run automatically. You can pause, step, grant turns,
   inject facts and ask questions at any time.
5. **Resultado**: the official outcome (plain majority), the vote table, the
   confidence-weighted tally (informative only), replay and markdown export.

Tools (list or edit personas, all situations and debates, replay, migration, settings) live in
a separate submenu: `t) Herramientas`. Every prompt accepts `b` to go back; Ctrl+C goes up one
level and never loses data (everything is saved as you go); confirmations protect overwrites.

Multiline text (brief, private text, descriptions, facts) opens your editor: Notepad on
Windows, `$VISUAL` or `$EDITOR` elsewhere (VS Code needs `code --wait`). Without an editor,
type the text and finish with a line that only says `.fin`.

### Debate commands

`pause`, `resume`, `step` (paused only), `more <pair> [n]`, `fact [text]`,
`ask <slug> [text]`, `status`, `log`, `vote`, `close`, `q`, `help`. Tab completes commands,
agent slugs and pair numbers. The prompt shows the round and the state
(`ronda 2 · en marcha>`). An agent's `wants_to_end` flag only counts once every agent has had
`min_turns_before_early_end` turns (default 2) in that discussion.

## CLI for scripting

Global options: `--data-root`, `--log-level`, `--model`, `--plain`, `--fake`.
Exit codes: 0 ok, 1 handled error, 2 usage, 130 interrupted.

```text
situation  init | list | show | status | edit | add-agent | remove-agent | private edit
cast       generate | propose | create | list | edit | review
override   show | set | clear
briefing   build | show | review | accept
debate     run | rerun | list | replay
migrate    [--dry-run]
```

Examples:

```powershell
.venv\Scripts\python.exe -m src situation status --name mi-situacion
.venv\Scripts\python.exe -m src debate run --situation mi-situacion --min-turns 5 --max-rounds 3 --early-end-after 2
.venv\Scripts\python.exe -m src debate run --situation mi-situacion --fake --yes --plain
.venv\Scripts\python.exe -m src debate list
.venv\Scripts\python.exe -m src debate replay <debate-id> --situation mi-situacion --export md
```

## Environment variables

| Variable | Meaning |
| --- | --- |
| `ARGSIM_HOME` | data folder (default: the repository root) |
| `OPENCODE_MODEL` | model id (default `opencode-go/deepseek-v4.1-flash`) |
| `ARGSIM_EDITOR` | editor command, or `none` for the `.fin` block |
| `ARGSIM_LLM_TIMEOUT` | seconds per model call (default 300) |
| `ARGSIM_LOG_LEVEL` | log level (default `INFO`) |

## Where things are saved

```text
<data>/cast/<persona>.json                       global personas
<data>/situations/<situation>/situation.json     metadata
<data>/situations/<situation>/brief.md, private/ shared brief and private texts
<data>/situations/<situation>/runs/<run>/        persona snapshot and briefings of a run
<data>/situations/<situation>/debates/<id>.json  the debate record (plus .events.jsonl, .llm.jsonl)
<data>/exports/                                  markdown exports
<data>/logs/argsim.log                           log
```

## Tests

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\ruff.exe check src tests
```

## Documentation

- [Developer documentation](docs/developer/architecture.md)
- [User manual](docs/user/guide.md)
- [Agent map](docs/agents/map.md)
- [Project contract and glossary](project.md)
