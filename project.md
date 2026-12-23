# argumentsimulator — Project contract

This file is the anchor for the project documentation. It states the stack, the conventions, the language contract, the documentation map and the glossary. Every other document links to this file.

## Purpose

`argumentsimulator` runs a multi-agent debate in a terminal. One person acts as the moderator. The program asks a model, through the `opencode` server, for cast suggestions, persona proposals, briefings, debate turns and votes. The program keeps all data as UTF-8 JSON or Markdown files under one data root.

## Stack

| Area | Choice | Source |
| --- | --- | --- |
| Language | Python 3.11 or newer | `pyproject.toml` |
| Runtime interpreter | Python 3.13 | `.python-version` |
| Packaging | setuptools package `src` with the `simulador` script | `pyproject.toml` |
| Lock file | `uv.lock` | `uv.lock` |
| Data models | pydantic v2 | `pyproject.toml` |
| Terminal UI | `rich` and `prompt_toolkit` | `pyproject.toml` |
| Model access | Standard library `http.client` to the `opencode` server | `src/llm/opencode_adapter.py` |
| Model host | `opencode` server 2.x with an injected `debate-agent` | `src/llm/opencode_adapter.py` |
| Tests | pytest, dev extra | `pyproject.toml` |
| Linter | ruff, dev extra | `pyproject.toml` |
| Start path | Launchers run `uv run --frozen simulador` | `Simulador.bat`, `Simulador.command`, `simulador.sh` |
| Entry points | `main.py`, `python -m src`, `simulador` script | `main.py`, `src/__main__.py`, `src/launch.py` |

## Language contract

- User-facing text is Spanish. This includes menus, prompts to the model, messages, labels and outcome labels.
- Code, identifiers, comments, docstrings, log messages, test names and these documents are English.
- File names, folder names, JSON keys, enum values, CLI commands and CLI flags keep their English names.
- Screen titles use the short Spanish words `Tema`, `Personajes`, `Preparación` and `Resultado` (`STEP_TITLES` in `src/ui/texts.py`).
- The CLI, the services and the data files keep the words `situation`, `cast`, `briefing` and `debate` (`STEP_LABELS` in `src/services/workspace.py`).
- The plain-language rule applies to TUI text only. The CLI keeps the exact `message_es` text (`src/ui/friendly.py`).

## Documentation map

| Document | Content |
| --- | --- |
| [docs/developer/architecture.md](docs/developer/architecture.md) | Layers, module responsibilities, data flow and disk layout |
| [docs/developer/decisions.md](docs/developer/decisions.md) | Design decisions with evidence in code and tests |
| [docs/developer/run-and-test.md](docs/developer/run-and-test.md) | Install, start, test and lint commands |
| [docs/developer/extending.md](docs/developer/extending.md) | Edit locations for common changes |
| [docs/user/guide.md](docs/user/guide.md) | User manual: install, five steps, debate controls, export and troubleshooting |
| [docs/agents/map.md](docs/agents/map.md) | File map, code map, entry points, invariants and edit locations |

## Conventions

- The packages follow a strict import direction. `domain` imports only the standard library, pydantic and itself. `storage` imports `domain` and `errors`. `engine` imports `domain` and `llm`. `services` import `domain`, `storage`, `llm` and `engine`. `ui` imports the layers below it. `tests/test_import_rules.py` enforces these rules.
- Only `src/llm/opencode_adapter.py` speaks HTTP to the model server. No module imports an opencode SDK. Tests replace the adapter.
- Only `src/ui/` prints to the console or reads stdin. The engine and the services report through events, return values and exceptions.
- All file writes go through `write_text_atomic`, `write_json_atomic` or `append_jsonl` in `src/storage/jsonio.py`. No module calls `write_text` or `json.dump` directly. `tests/test_import_rules.py` enforces this rule.
- Persisted models set `extra="allow"`. Unknown fields survive a load and a save. Every persisted file carries `schema_version`.
- File paths go through `DataLayout` and `safe_join`. Slugs pass `validate_slug`, `validate_run_id` or `validate_debate_id`.
- Errors are `AppError` objects. Each one has a Spanish `message_es`, a stable `code`, optional `details` and optional `params` (`src/errors.py`).
- The configuration resolves at call time, never at import. The order is CLI flag, environment variable, `settings.json`, default (`src/config.py`).
- Tests use a temporary `ARGSIM_HOME`. The autouse `no_network` fixture in `tests/conftest.py` blocks non-loopback sockets and real server starts.
- The application stores no secret. The user signs in through `opencode auth login`, and `opencode` keeps the credentials (`src/ui/tui/setup_screen.py`).
- The engine uses no automatic summaries and no `Session.compact()`. Each agent sees only its own briefing, its partner, public facts and plenary messages (`src/engine/engine.py`).
- Legacy files stay read-only. Migration adds new files and never deletes or rewrites `opinions.json`, `brief.md`, `private/` or old debate records (`src/storage/migration.py`).
- When a command, a flag or a message changes, update the help text in `src/ui/cli.py` and the related document.

## Glossary

The glossary defines the technical nouns and technical verbs of this project. Use each term with the meaning given here. One concept has one term.

### Technical nouns

| Term | Meaning |
| --- | --- |
| `agent` | The code and CLI word for one debate participant. Its saved record is a `persona`. |
| `adapter` | The module `src/llm/opencode_adapter.py` that talks HTTP to the `opencode` server. |
| `argument` | The main text of a turn. The model writes it in the `argument` JSON field. |
| `argument style` | One of the four persuasion styles: `logical`, `anecdotal`, `authority` or `ethical`. |
| `assertiveness` | The 0-10 parameter that drives directness, pairing balance and the opener choice. |
| `brief` | The shared description of a situation in `brief.md`. Every agent reads it. |
| `briefing` | The private starting opinion, stance and confidence of one agent in one run. |
| `built-in template` | A situation template shipped as package data in `src/templates/situations/`. |
| `cast` | The set of global persona files in `<data_root>/cast/`. |
| `character` | The user-facing word for a `persona` in the TUI. |
| `command` | One CLI subcommand or one typed moderator instruction in the live debate. |
| `command line` | The typed moderator input. In the live debate screen, an Enter on an empty line opens it. |
| `confidence` | A 0-100 number attached to a stance. `persuasibility` caps its change per turn. |
| `crash report` | A `logs/crash-<stamp>.txt` file or the log traceback of an unexpected error. |
| `data root` | The folder that holds cast, situations, debates, logs and settings. Default: the repository root. |
| `debate` | One recorded run of the debate engine, stored as a `DebateRecord`. |
| `debate record` | The self-contained schema v2 JSON document with the full debate state. |
| `demo mode` | The `--fake` mode. A canned runtime replaces all model requests and records carry `model="demo"`. |
| `discussion` | A private conversation between two agents in one round. |
| `editor` | The external text program for multiline input. Without one, the program uses the `.fin` block. |
| `emotionality` | The 0-10 parameter that appears in the prompt as a reasoning style hint. |
| `engine` | The deterministic state machine in `src/engine/engine.py` that emits events. |
| `event` | One typed item with a monotonic `seq` and a UTC timestamp, emitted to the sink. |
| `event log` | The append-only `<debate-id>.events.jsonl` file with every event in order. |
| `event sink` | The object that numbers events, appends them to the event log and queues them for the UI. |
| `export` | A Markdown document in `<data_root>/exports/` or on stdout through `--export md`. |
| `field` | One named value of a model, a JSON document or a form. |
| `field source` | The origin of one briefing field: `override`, `llm`, `edited` or `default`. |
| `file` | One UTF-8 JSON, JSONL or Markdown document on disk. |
| `fixture` | A test helper or a saved sample under `tests/fixtures/`. |
| `flag` | A CLI switch such as `--fake` or a self-reported issue such as a `red_line_flags` entry. |
| `folder` | One directory under the data root or the repository. |
| `gap marker` | The `[[` marker in a template brief that tells the user to fill a gap. |
| `golden file` | A text file in `tests/golden/` that a test compares with the produced text. |
| `hub` | The start screen in `src/ui/tui/hub.py`. |
| `interview` | A short test conversation with a persona draft. It is not a debate and it saves nothing by default. |
| `JSON key` | A named field in a JSON document. |
| `key` | A keyboard key, such as `P` or Enter. |
| `key bar` | The line of single-letter live debate keys in the TUI: P, D, G, V, S and ?. |
| `launcher` | One of the three start scripts: `Simulador.bat`, `Simulador.command` or `simulador.sh`. |
| `legacy record` | A schema v1 debate record in `<data_root>/debates/`. The program reads it and never rewrites it. |
| `log` | The file `logs/argsim.log` or one line written to it. |
| `migration` | The additive and idempotent conversion of a legacy situation folder. |
| `model` | The model id in `provider/model` form, for example `opencode-go/deepseek-v4.1-flash`. |
| `model request` | One prompt sent to the model with its reply. |
| `next action` | The one action that `src/services/workspace.py` suggests for the first unfinished step. |
| `outcome` | The official result of a vote: `a favor`, `en contra`, `empate`, `sin quorum`, `cerrado` or none. |
| `override` | A user-fixed stance, confidence or opinion for one agent in one situation. |
| `package` | The Python package `src`, installed by setuptools. |
| `pair` | Two agents that meet in one discussion. |
| `pairing` | The deterministic formation of pairs for one round. |
| `parameter` | One of the five persona values: `persuasibility`, `assertiveness`, `verbosity`, `emotionality` and `argument_style`. |
| `password` | The random server secret that the adapter keeps in memory. |
| `path` | A file or folder location built by `DataLayout`. |
| `persona` | One saved participant record in `cast/<slug>.json`. |
| `persona hash` | The SHA-256 fingerprint of the character fields, without bookkeeping keys. |
| `persuasibility` | The 0-10 parameter that sets the maximum confidence change per turn. |
| `plenary` | The optional general meeting where every agent hears the plenary messages. |
| `private text` | The text in `private/<agent>.md` that only one agent reads. |
| `prompt` | The Spanish text that an agent session or a one-shot request sends to the model. |
| `protocol` | The JSON reply shape that the engine expects from an agent. |
| `provider` | The first part of a model id before the slash. |
| `quorum` | The minimum number of decisive votes: `ceil(agent count / 2)`. |
| `reaction` | The direct reply of a turn to the partner's last argument. |
| `record` | One persisted JSON document, such as a debate record or a run. |
| `red line` | A numbered position that an agent must not abandon. |
| `relation` | A directed link from one agent to another with a kind and an optional note. |
| `relations hash` | The SHA-256 fingerprint of the active relations at snapshot time. |
| `replay` | A read-only view rebuilt from the event log or the record, with no model request. |
| `request` | One prompt sent to the model. |
| `review` | The step that shows a persona or a briefing for the user to accept or change. |
| `run` | One snapshot of the cast and its briefings, stored in `runs/<run-id>/`. |
| `runner` | The worker that starts the engine in one worker thread and applies moderator commands. |
| `runtime` | The object that implements `LLMRuntime` and owns the model sessions. |
| `schema version` | The `schema_version` field of every persisted document. |
| `screen` | One TUI view with a title, a list and a prompt. |
| `seed` | The integer in `DebateConfig` derived from the debate id. |
| `server` | The `opencode serve` program on a loopback port. |
| `service` | A module in `src/services/` that provides one group of use cases. |
| `session` | One persistent model conversation with one agent. |
| `settings file` | The `<data_root>/settings.json` file with model, editor and setup state. |
| `shim` | One of the small entry files `main.py`, `src/main.py`, `src/__main__.py` or a compatibility wrapper. |
| `situation` | One debate topic with its agents, text and debates, stored in `situations/<slug>/`. |
| `slug` | A lowercase ASCII identifier with hyphens, at most 64 characters. |
| `snapshot` | A copy of personas and relations stored in a run. |
| `stance` | One of `a favor`, `en contra` or `abstencion`. |
| `start check` | The background model request at TUI start that reports if the model answers. |
| `state machine` | The phase flow of the engine: `new`, `rounds`, `plenary`, `voting`, `done`. |
| `status` | One state value of a record, a step or a run. |
| `step` | One of the five workspace steps: situation, cast, briefing, debate and result. |
| `store` | A class in `src/storage/` that reads and writes one group of files. |
| `subcommand` | One named command below the top-level CLI, such as `situation status`. |
| `template` | A situation template with roles, a brief skeleton and debate defaults. |
| `test interview` | The short conversation with a persona draft in `src/services/interview.py`. |
| `timeout` | The number of seconds the adapter waits for a model reply. |
| `token` | A credential string of the provider. The app never stores one. |
| `tools menu` | The submenu `t) Herramientas` with listings, edits, replay, compare, settings and migration. |
| `topic` | The user-facing word for a `situation`. |
| `turn` | One agent contribution inside a discussion or the plenary, stored as a `Turn`. |
| `verbosity` | The 0-10 parameter that sets the maximum argument length. |
| `vote` | One agent ballot with a choice, a confidence and a note. |
| `vote table` | The table that shows one vote per agent with confidence and note. |
| `weighted tally` | The sum of confidence per choice, shown as information only. |
| `worker` | The background thread of `EngineRunner` that runs the engine. |
| `workspace` | The five-step checklist screen and its status service. |
| `workspace status` | The `WorkspaceStatus` object with five `StepStatus` values and the next action. |

### Technical verbs

| Term | Meaning |
| --- | --- |
| `cap` | To limit a confidence change to the persuasibility delta. |
| `emit` | To send one event to the event sink. |
| `enforce` | To apply a parameter limit in code. |
| `export` | To write a Markdown document from a debate. |
| `fold` | To turn an event stream into a view model, as `DebateView` or `ReplayView`. |
| `log` | To write one message to the log file. |
| `migrate` | To add schema v2 files to a legacy situation folder. |
| `pair` | To form the pairs of one round with `form_pairs`. |
| `parse` | To extract and check JSON that the model sent. |
| `persist` | To write a model or a state to disk. |
| `render` | To turn a view model or a status object into text for the console. |
| `replay` | To rebuild a saved debate view from its event log or its record. |
| `rerun` | To start a new run from the current personas. |
| `review` | To read and accept or change a persona or a briefing. |
| `seed` | To set the deterministic seed of a debate from its debate id. |
| `slugify` | To fold arbitrary text into a valid slug. |
| `snapshot` | To copy personas and relations into a run folder. |
| `stage` | To write a complete copy in `tmp/` before the final move. |
| `tally` | To compute the official outcome and counts from the votes. |
| `truncate` | To cut an argument to the verbosity limit and add a mark. |
| `validate` | To check a value against a type, a range or a safe path rule. |
