# Developer architecture

This document describes the structure, the module responsibilities and the data flow of `argumentsimulator`. The project contract and the glossary are in [project.md](../../project.md). The design decisions and their evidence are in [decisions.md](decisions.md). Commands are in [run-and-test.md](run-and-test.md), and common edits are in [extending.md](extending.md).

## Overview

The program is a Python package in `src/`. It runs a multi-agent debate in a terminal. One moderator starts the program, prepares a topic and directs the live debate.

The package has six layers:

| Layer | Folder | Role |
| --- | --- | --- |
| Domain | `src/domain/` | Pydantic models, stance helpers and persona checks |
| Storage | `src/storage/` | Safe paths, JSON readers and writers, stores and migration |
| Model access | `src/llm/` | Runtime protocol, HTTP adapter, fake runtime, JSON parsing and prompts |
| Engine | `src/engine/` | Debate state machine, pairing, protocol parsing, enforcement, voting, replay and compare |
| Services | `src/services/` | Use cases that join the domain, the stores and the engine |
| User interface | `src/ui/` | CLI, rich screens, key bar, live debate screen, replay and compare screens |

The root modules hold cross-cutting pieces: `src/config.py`, `src/errors.py`, `src/logging_setup.py`, `src/platform_support.py`, `src/launch.py` and the entry shims `main.py`, `src/main.py` and `src/__main__.py`.

## Import rules

`tests/test_import_rules.py` enforces the layer boundaries by reading the source files.

- `src/domain/` imports only the standard library, pydantic and other domain modules.
- `src/storage/` imports only `domain`, `errors` and other storage modules.
- `src/services/` never imports `ui`, `main`, `opencode_client` or `models`.
- Only `src/ui/` prints to the console or reads stdin. The engine and the services use events, return values and exceptions.
- Only `src/llm/opencode_adapter.py` speaks HTTP to the model server. No module imports an opencode SDK.
- Every persisted write goes through `src/storage/jsonio.py`. No other module calls `write_text`, `write_bytes` or `json.dump`.

## Root modules

| File | Responsibility |
| --- | --- |
| `main.py` | Root shim. It calls `src.ui.cli.main`. |
| `src/__main__.py` | Module entry point for `python -m src`. |
| `src/main.py` | Compatibility shim. It re-exports `src.ui.cli.main`. |
| `src/launch.py` | Entry point of the `simulador` script. It catches Ctrl+C and unexpected errors, writes a crash report and shows a plain message. With no arguments it gives exit code 0. |
| `src/config.py` | `AppConfig` and `load_config`. It resolves the data root, model, timeouts, log level, editor and demo flag. It reads the process overrides set by the CLI. |
| `src/errors.py` | `AppError`, `NotFound`, `InvalidInput`, `Conflict` and `LLMError`. Each error carries a Spanish `message_es`, a stable `code`, optional `details` and optional `params`. |
| `src/logging_setup.py` | `configure_logging` wires one rotating file handler at `<data_root>/logs/argsim.log` with 1 MB and 3 backups. Logs never go to stdout. |
| `src/platform_support.py` | Pure helpers for the system name, the system text editor and the open-folder command. |
| `src/__init__.py` | `ROOT`, `__version__` and path helpers that delegate to `DataLayout`. Each call reads the current configuration. |

## Domain package

| File | Responsibility |
| --- | --- |
| `src/domain/persona.py` | `Persona`, `ArgumentStyle`, `PersonaIssue`, `PersonaCheck`, `check_persona` and `persona_hash`. It reports bad parameters and never hides them. |
| `src/domain/situation.py` | `Situation` metadata and the re-export of the override models. |
| `src/domain/overrides.py` | `AgentOverride` and `OverrideSet`. The store drops an empty override before it writes the file. |
| `src/domain/briefing.py` | `Briefing`, `BriefingSet`, `FieldSource`, `Run`. |
| `src/domain/debate.py` | `DebateConfig`, `Turn`, `Discussion`, `Fact`, `Question`, `Vote`, `Outcome`, `RoundInfo` and the self-contained `DebateRecord` (schema v2). |
| `src/domain/events.py` | `EventType` and `Event`. |
| `src/domain/stance.py` | `STANCES`, `try_normalize_stance`, `normalize_stance`, `display_stance`, `parse_confidence`, `coerce_confidence`, `signed_score` and `from_signed_score`. |
| `src/domain/relations.py` | `RelationKind`, `Relation`, `RelationSet` and `relations_hash`. |
| `src/domain/template.py` | `SituationTemplate`, `TemplateRole`, `TEMPLATE_CONFIG_FIELDS` and `GAP_MARKER`. |
| `src/domain/interview.py` | `InterviewContext`, `InterviewAnswer` and `InterviewLog`. |
| `src/domain/legacy.py` | Read-only v1 models for `opinions.json` and old debate transcripts. |
| `src/domain/_util.py` | `coerce_text` and `utc_now_iso`. |

Rules that the models enforce:

- Persisted models set `extra="allow"`, so unknown JSON fields survive a load and a save.
- `check_persona` returns a runtime-safe `Persona` plus every issue. A missing or bad parameter becomes a default value for runtime use and marks `params_reviewed=False`.
- `persona_hash` ignores the bookkeeping keys `params_reviewed`, `updated_at`, `migrated_from` and `cloned_from`.
- The stored abstention token is `abstencion` without an accent. `display_stance` adds the accent for user-facing text only.

## Storage package

| File | Responsibility |
| --- | --- |
| `src/storage/paths.py` | `slugify`, `slug_from_input`, `validate_slug`, `validate_run_id`, `validate_debate_id`, `safe_join` and `DataLayout`. |
| `src/storage/jsonio.py` | `read_json_tolerant`, `write_text_atomic`, `write_json_atomic` and `append_jsonl`. |
| `src/storage/personas.py` | `PersonaStore` for `cast/<slug>.json`. |
| `src/storage/situations.py` | `SituationStore` for `situation.json`, `brief.md`, `private/<agent>.md`, `overrides.json`, `relations.json` and the staged situation copy. |
| `src/storage/runs.py` | `RunStore` for `runs/<run-id>/run.json`, the persona snapshot, `relations.json` and `briefings.json`. |
| `src/storage/debates.py` | `DebateStore` for the v2 record, the event log, the LLM audit log and the legacy files. |
| `src/storage/migration.py` | `migrate_legacy` and the `MigrationReport`. The migration is additive and idempotent. |
| `src/storage/templates.py` | `TemplateStore` reads package data through `importlib.resources`. |
| `src/storage/interviews.py` | `InterviewStore` for `interviews/<persona>/<interview-id>.json`. |
| `src/storage/settings.py` | `UserSettings`, `load_settings`, `save_settings` and `SettingsStore`. |

Rules that the stores enforce:

- `DataLayout` builds every path through `safe_join`. A path that leaves the data root raises `InvalidInput`.
- `validate_slug` accepts lowercase ASCII letters, digits and hyphens, at most 64 characters, and refuses Windows reserved names.
- `write_text_atomic` writes a temporary file in the target folder, calls `fsync` and replaces the target with `os.replace`.
- `append_jsonl` appends one line, flushes and calls `fsync`.
- `load_settings` keeps valid fields and unknown keys from a partly damaged file. It never raises.
- A missing or damaged file produces a `NotFound` or `InvalidInput` with a Spanish message. A damaged situation folder never breaks the listing.

## Model access package

| File | Responsibility |
| --- | --- |
| `src/llm/port.py` | The `LLMRuntime` and `LLMSession` protocols. |
| `src/llm/opencode_adapter.py` | `OpencodeRuntime`, `OpencodeSession`, `launch_server`, `find_opencode` and `build_config`. It starts `opencode serve` on a free loopback port and talks HTTP. |
| `src/llm/fake.py` | `FakeRuntime`, `FakeSession` and `DemoScript`. Tests and `--fake` use it. |
| `src/llm/parsing.py` | `extract_json_object` and `extract_json_array`. One tolerant extractor removes a code fence and scans for the first JSON value. |
| `src/llm/prompts.py` | Every Spanish prompt template and builder. `wrap_untrusted` puts user or model text between delimiters. |

The adapter details:

- It starts the server with `opencode serve` in a temporary working folder, on `127.0.0.1`, with a random port and a random password.
- It sets `OPENCODE_SERVER_PASSWORD` and uses HTTP Basic auth with user `opencode`. The password stays in memory.
- It injects an agent named `debate-agent` through `OPENCODE_CONFIG_CONTENT`. The agent denies the `bash`, `edit`, `read` and `write` tools.
- Each model session has a creation request, a prompt request, a wait call and a message read. The turn ends when the newest `idle` item appears.
- The runtime retries one failed transport call after `retry_delay_s`. A failed upstream call or an empty reply raises `OpencodeError` with a Spanish message.
- `--fake` replaces the runtime with `demo_runtime()`. Every record carries `model="demo"` and `demo=True`.

## Engine package

| File | Responsibility |
| --- | --- |
| `src/engine/engine.py` | `DebateEngine`, the single-threaded state machine, and `EventSink`. |
| `src/engine/runner.py` | `EngineRunner`, one worker thread, the command queue and the event queue. |
| `src/engine/commands.py` | The moderator command dataclasses: `Pause`, `Resume`, `Step`, `More`, `Fact`, `Ask`, `Vote`, `Close` and `Quit`. |
| `src/engine/pairing.py` | `PairingAgent`, `PairHistory`, `form_pairs`. |
| `src/engine/protocol.py` | `parse_turn`, `parse_vote`, `parse_answer`, `parse_interview_answer`, `red_line_flag`. |
| `src/engine/enforcement.py` | `max_confidence_delta`, `apply_persuasibility`, `max_argument_chars` and `enforce_verbosity`. |
| `src/engine/voting.py` | `tally`. It computes the official outcome and the informational weighted tally. |
| `src/engine/replay.py` | `view_from_events`, `view_from_record`, `render_view`, `describe_event` and `conversation_label`. |
| `src/engine/compare.py` | `compare_records` and the comparison view models. |

The engine phases are `new`, `rounds`, `plenary`, `voting` and `done`. The `tick` method does one work item: start the sessions, open a round, run one turn, run one plenary turn or request one vote. The record status is one of `running`, `paused`, `voting`, `completed`, `closed`, `interrupted` or `failed`.

## Services package

| File | Responsibility |
| --- | --- |
| `src/services/situations.py` | Create, read, edit and list situations. Add and remove agents. Copy a situation. |
| `src/services/cast.py` | Generate personas, propose one from a description, review and save, edit one field, duplicate a persona. |
| `src/services/briefing.py` | Make briefings in a run, review and edit them, regenerate one agent, accept them and check debate readiness. |
| `src/services/debates.py` | Prepare a debate, start it, re-run, list, load for replay and compare. |
| `src/services/overrides.py` | Set, show and clear per-agent overrides. |
| `src/services/relations.py` | Set, show and clear relations. Ask the model for proposals and accept them. |
| `src/services/interview.py` | Run a persona test interview and save the log on demand. |
| `src/services/templates.py` | List built-in templates and create a situation from one. |
| `src/services/workspace.py` | `workspace_status`. It computes the five steps, the reasons and the one next action. |
| `src/services/model_check.py` | `check_model`, `HealthMonitor` and `TrackedRuntime`. |
| `src/services/_common.py` | `resolve_layout`, `notify`, `ProgressCallback` and `MAX_AGENTS`. |

Most service functions accept an optional `DataLayout`. Without it they call `resolve_layout`, which reads the current configuration.

## User interface package

| File | Responsibility |
| --- | --- |
| `src/ui/cli.py` | The argparse parser, every subcommand handler and the TUI launcher. |
| `src/ui/console.py` | The rich console theme, agent styles, menu and key highlight helpers. |
| `src/ui/input.py` | `Prompter` with line, `confirm`, choose, integer and multiline editor input. |
| `src/ui/texts.py` | The plain-language text layer and the help text of each screen. |
| `src/ui/friendly.py` | The plain error text and next step for the TUI. |
| `src/ui/render.py` | The shared rich renderables: workspace panel, tables, compare tables and the live `DebateView`. |
| `src/ui/plain.py` | The plain debate renderer and the plain command loop. It uses no rich and no prompt_toolkit. |
| `src/ui/progress.py` | Status lines with a spinner, an elapsed time and `n/N` progress. |
| `src/ui/scales.py` | The five word scales of the four numeric personality parameters. |
| `src/ui/crash.py` | The plain crash message and the Enter prompt in a console. |
| `src/ui/__init__.py` | ANSI color helpers used by the CLI output. |

The TUI package in `src/ui/tui/`:

| File | Responsibility |
| --- | --- |
| `src/ui/tui/context.py` | `Context`, the shared console, prompter, runtime factory, health monitor and error handling. |
| `src/ui/tui/hub.py` | The start screen: continue, new, copy, demo, tools, help and quit. |
| `src/ui/tui/guided.py` | The guided menu pattern: the next panel, numbered entries and `Más opciones`. |
| `src/ui/tui/workspace.py` | The five-step checklist screen and the runner for the suggested next action. |
| `src/ui/tui/situation_screen.py` | Step 1: brief, agents, private text and the new-topic flow. |
| `src/ui/tui/cast_screen.py` | Step 2: create with AI, use existing, edit, review, interview and copy. |
| `src/ui/tui/briefing_review.py` | Step 3: build, overrides, review and re-run. |
| `src/ui/tui/relations_screen.py` | Relations: add, edit, remove and AI proposals. |
| `src/ui/tui/debate_screen.py` | Step 4: settings, live panel, key bar and command line. |
| `src/ui/tui/result_screen.py` | Step 5: vote table, outcome, red-line flags, replay, export, compare and details. |
| `src/ui/tui/replay_screen.py` | Step-through and full replay, plus Markdown export. |
| `src/ui/tui/compare_screen.py` | Side-by-side comparison of two debates. |
| `src/ui/tui/interview_screen.py` | The persona test interview screen. Never saves the persona. |
| `src/ui/tui/setup_screen.py` | The first-run setup assistant and the connection test. |
| `src/ui/tui/tools.py` | The tools menu: listings, edits, settings, assistant and migration. |
| `src/ui/tui/names.py` | Names to show, agent styles and plain warnings. |
| `src/ui/tui/files.py` | Open a folder in the system file manager. |

## Data flow

### Workspace status

`workspace_status(slug)` in `src/services/workspace.py` reads the situation, its brief, its private texts, the persona files, the current run, the briefings and the debates. It returns five `StepStatus` objects plus one `Action`.

Each step is `hecho`, `pendiente` or `bloqueado`. The reason names the missing item. The next action belongs to the first step that is not `hecho`.

Staleness has two causes:

- A persona changed after the run snapshot. The run stores `persona_hashes`, and the service compares them with `persona_hash` of the current persona.
- The relations changed after the run snapshot. The run stores `relations_hash`.

An override change does not make a run stale. `prepare_debate` copies the current overrides into the new debate record.

### Situation and cast

`situation init` or the TUI new-topic flow makes a folder under `situations/<slug>/` and writes `situation.json`. The TUI saves a topic when the user accepts its name. `situation edit` and the TUI brief editor write `brief.md`. Private texts go to `private/<agent>.md`.

`cast generate` writes unreviewed personas into `cast/`. `cast propose` sends the description to the model, checks the result and saves it unreviewed. The review flow edits a draft and calls `save_reviewed` only when every parameter is valid. `save_reviewed` sets `params_reviewed=True`.

### Briefing and run

`build_briefings` in `src/services/briefing.py` does this:

1. Read the situation and the brief. Stop when the brief is empty.
2. Create a new run when `new_run` is true or the situation has no current run. The run snapshots the current personas and the active relations.
3. Load `briefings.json` for the run, or make an empty set.
4. For each target agent, build the briefing from the run snapshot, the brief, the agent's private text and its overrides.
5. A fully overridden agent needs no model request. A partly overridden agent gets a prompt that names the fixed fields.
6. A failure stores a briefing with `status="failed"` and no stance, unless the agent already has a good briefing in this run. In that case the good briefing stays.
7. A new run becomes current when every agent has a good briefing. Without an earlier run, a new run becomes current at the first good briefing, so failed agents can be retried in that run. With an earlier run, a partial new run stays a draft and the earlier run stays current.

### Debate preparation and start

`prepare_debate` in `src/services/debates.py` builds a self-contained `DebateRecord`:

- It checks that the brief exists and the situation has at least 2 agents.
- It calls `require_ready_for_debate`, so every agent needs a good briefing.
- It refuses a cast that changed after the current run.
- It merges `DebateConfig` defaults with the options from the request and sets `seed` from the debate id.
- It copies the brief, private texts, personas, briefings, overrides and the run's relation snapshot into the record.

`start_debate` constructs the `DebateEngine` and the `EngineRunner` and starts the worker.

### Live debate

The engine starts an `LLMSession` for each agent and sends one priming prompt. Each round forms pairs with `form_pairs`. The engine interleaves turns across the running discussions of the round.

For each turn, the engine builds the prompt from the agent's own state and the partner's new turns. It sends the prompt, parses the JSON, applies the persuasibility cap and the verbosity limit, and appends a `Turn` to the record.

Events go through `EventSink.emit`. The sink numbers the event, appends it to `<debate-id>.events.jsonl` and puts it in the queue for the UI. The engine rewrites `<debate-id>.json` after each change. The LLM audit log `<debate-id>.llm.jsonl` holds every prompt and reply.

Moderator commands pass through `EngineRunner.send` to a command queue. `pause`, `resume`, `step`, `more`, `fact`, `ask`, `vote`, `close` and `quit` take effect at the next safe point. `quit` aborts the in-flight sessions.

After the last round, the optional plenary runs. Then the engine asks each agent for one vote. `tally` computes the official outcome. The final status is `completed`, `closed`, `interrupted` or `failed`.

### Replay and compare

`load_for_replay` reads the record and the event log. `view_from_events` folds the event log into a `ReplayView`. Without an event log, `view_from_record` builds the same view from the record. `render_view` turns the view into Markdown text.

`compare_debates` loads two v2 records of one situation and passes them to `compare_records`. The comparison is pure. It reads no other file and starts no runtime.

### Interview

`run_interview` in `src/services/interview.py` opens one new session with label `interview-<slug>`. It sends one priming prompt with the persona draft and, if requested, the agent's own context. It asks 1 to 3 questions. A failed reply gets one corrective message. It saves a log only when the user asks for it.

### Migration

`migrate_legacy` scans `situations/` for folders without `situation.json`. For each folder it reads `opinions.json`, builds the `r000-legacy` run snapshot and writes `situation.json`. It does not remove or rewrite old files. The CLI calls it automatically at start, except for the `migrate` subcommand.

## Disk layout

All paths use the configured data root.

```text
<data_root>/
  settings.json
  cast/<persona-slug>.json
  situations/<situation-slug>/
    situation.json
    brief.md
    overrides.json
    relations.json
    private/<agent-slug>.md
    runs/<run-id>/
      run.json
      personas/<agent-slug>.json
      relations.json
      briefings.json
    debates/<debate-id>.json
    debates/<debate-id>.events.jsonl
    debates/<debate-id>.llm.jsonl
  debates/<legacy>.json
  interviews/<persona-slug>/<interview-id>.json
  exports/<document>.md
  logs/argsim.log
  tmp/
```

The program ignores the runtime folders and `settings.json` in git. The `.gitignore` rules cover `cast/`, `situations/`, `debates/`, `runs/`, `tmp/`, `logs/`, `interviews/` and `settings.json`.

## Configuration

`load_config` in `src/config.py` resolves each value in this order: CLI flag, environment variable, `settings.json`, default.

| Value | Default | Source |
| --- | --- | --- |
| `data_root` | repository root | `--data-root`, `ARGSIM_HOME` |
| `model` | `opencode-go/deepseek-v4.1-flash` | `--model`, `OPENCODE_MODEL`, `settings.json` |
| `llm_timeout_s` | 300.0 | `ARGSIM_LLM_TIMEOUT` |
| `server_timeout_s` | 60.0 | fixed default |
| `log_level` | `INFO` | `--log-level`, `ARGSIM_LOG_LEVEL` |
| `editor` | system editor | `ARGSIM_EDITOR`, `settings.json`, `VISUAL`, `EDITOR`, `notepad.exe` on Windows |
| `demo` | false | `--fake` |

In demo mode the model id becomes `demo`. `set_cli_overrides` stores the CLI values for the process, so every later `load_config` call sees them.

## Errors and plain-language layer

The services raise `AppError` subclasses with a Spanish message. The CLI prints `message_es` and returns exit code 1.

The TUI calls `friendly(exc, names)` in `src/ui/friendly.py`. A known `code` gives a plain sentence and one next step. An `InvalidInput` or `Conflict` keeps its message only when `is_plain` accepts it. The technical details stay behind `D` or `Detalles técnicos`.

The screen text comes from `src/ui/texts.py`. That module maps each technical term to a plain Spanish term and holds the help of each screen.

## Related documents

- [decisions.md](decisions.md) explains the design choices and the tests that protect them.
- [run-and-test.md](run-and-test.md) gives the commands.
- [extending.md](extending.md) lists the edit locations.
- [docs/agents/map.md](../agents/map.md) gives the file and code map for agents.
- [docs/user/guide.md](../user/guide.md) is the user manual.
- [project.md](../../project.md) holds the conventions and the glossary.
