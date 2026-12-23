# Agent map

Read [project.md](../../project.md) first for the stack, the conventions, the language contract and the glossary. This file maps the current repository so an agent can find the right file fast. Every repository path here exists in the current working tree.

## Entry points

| Entry | Path | What it does |
| --- | --- | --- |
| Root shim | `main.py` | Calls `src.ui.cli.main`. |
| Module entry | `src/__main__.py` | Runs `src.ui.cli.main` for `python -m src`. |
| Package script | `pyproject.toml` | Declares `simulador = "src.launch:main"`. |
| Start module | `src/launch.py` | Catches Ctrl+C and unexpected errors. Writes a crash report. With no arguments it gives exit code 0. |
| Launchers | `Simulador.bat`, `Simulador.command`, `simulador.sh` | Find `uv` and start `uv run --frozen simulador` with `UV_PROJECT_ENVIRONMENT=.venv-simulador`. |
| CLI parser | `src/ui/cli.py` | `build_parser` and `main`. Dispatches each subcommand. With no subcommand on a TTY it opens the TUI. |
| TUI start | `src/ui/cli.py` (`_run_tui`) | Builds the `Context`, runs the setup assistant on the first start, runs the start check, then `run_tui`. |
| Start screen | `src/ui/tui/hub.py` (`run_tui`) | The hub loop: continue, new, copy, demo, tools, help and quit. |

The `src.ui.cli.main` sequence does this: set UTF-8 stdio, call `ui.init()` and parse the arguments. Then it calls `set_cli_overrides`, `configure_logging` and `ensure_dirs`. It runs the auto-migration except for `migrate`, then it calls the command handler or the TUI.

## Data flow in short

1. The CLI or the TUI calls a function in `src/services/`.
2. A service reads and writes through a store in `src/storage/` and the models in `src/domain/`.
3. A model request goes through an `LLMRuntime` from `src/llm/port.py`. The real runtime is `OpencodeRuntime` in `src/llm/opencode_adapter.py`. The demo and test runtime is `FakeRuntime` in `src/llm/fake.py`.
4. A debate runs in `DebateEngine` (`src/engine/engine.py`) on the worker in `EngineRunner` (`src/engine/runner.py`).
5. The engine emits `Event` objects through `EventSink`. The sink appends each event to `debates/<debate-id>.events.jsonl` and queues it for the UI. The engine writes `debates/<debate-id>.json` after each change.
6. The plain renderer `src/ui/plain.py` and the TUI screen `src/ui/tui/debate_screen.py` read the same event queue.
7. Replay and compare read the saved record and the event log only. They start no runtime.

## Conventions

- The project contract and the glossary are in [project.md](../../project.md).
- User-facing text is Spanish. Code, identifiers, comments, docstrings, logs and tests are English.
- Screen titles are `Tema`, `Personajes`, `Preparación` and `Resultado`. CLI commands, flags, file names and JSON keys keep the English words.
- Persisted models set `extra="allow"` and `schema_version`. Write files through `src/storage/jsonio.py` only.
- The runtime tree comes from `DataLayout` in `src/storage/paths.py`. The layout diagram is in [architecture.md](../developer/architecture.md).
- The documents use ASD-STE100 English and the glossary terms of `project.md`.

## File map

### Root files

| Path | Role |
| --- | --- |
| `main.py` | Root shim to `src.ui.cli.main`. |
| `pyproject.toml` | Project metadata, dependencies, the `simulador` script, package data, ruff and pytest settings. |
| `requirements.txt` | Contains only `-e .`. |
| `uv.lock` | Lock file of the `uv` environment. |
| `.python-version` | Selects Python 3.13 for `uv`. |
| `.gitignore` | Ignores the virtual environments and the runtime data folders. |
| `.gitattributes` | Line ending rules for the launchers. |
| `Simulador.bat` | Windows launcher. |
| `Simulador.command` | macOS launcher. |
| `simulador.sh` | Linux launcher. |
| `README.md` | Short overview, install, run, CLI and test notes. |
| `LEEME.txt` | Spanish installation and use text for installers and end users. |
| `PLAN.md` | The redesign plan. Section 6 lists the rules. Section 7 lists the decisions. |
| `research.md` | The research input behind the plan. |
| `project.md` | The project contract and the glossary. |
| `settings.json` | A local user settings file in the working tree. The `.gitignore` rules cover the runtime settings file. |

### `src/` top level

| Path | Role |
| --- | --- |
| `src/__init__.py` | Package metadata and path helpers that delegate to `DataLayout`. |
| `src/__main__.py` | Module entry point for `python -m src`. |
| `src/main.py` | Compatibility shim to `src.ui.cli.main`. |
| `src/launch.py` | The `simulador` entry, the crash report and the exit code rule. |
| `src/config.py` | `AppConfig`, `load_config`, `set_cli_overrides`, `enable_demo` and the defaults. |
| `src/errors.py` | `AppError`, `NotFound`, `InvalidInput`, `Conflict` and `LLMError`. |
| `src/logging_setup.py` | Rotating file log setup and reset. |
| `src/platform_support.py` | Pure system, editor and folder helpers. |

### `src/domain/`

| Path | Role |
| --- | --- |
| `src/domain/__init__.py` | Package marker. |
| `src/domain/_util.py` | `coerce_text` and `utc_now_iso`. |
| `src/domain/stance.py` | Stance tokens, normalization, the user-facing form, confidence parsing and signed scores. |
| `src/domain/persona.py` | `Persona`, `ArgumentStyle`, `check_persona`, `PersonaCheck`, `PersonaIssue` and `persona_hash`. |
| `src/domain/situation.py` | `Situation` metadata and the override re-export. |
| `src/domain/overrides.py` | `AgentOverride` and `OverrideSet`. |
| `src/domain/briefing.py` | `Briefing`, `BriefingSet`, `FieldSource` and `Run`. |
| `src/domain/debate.py` | `DebateConfig`, `Turn`, `Discussion`, `Fact`, `Question`, `Vote`, `Outcome`, `RoundInfo` and `DebateRecord`. |
| `src/domain/events.py` | `EventType` and `Event`. |
| `src/domain/relations.py` | `RelationKind`, `Relation`, `RelationSet` and `relations_hash`. |
| `src/domain/template.py` | `SituationTemplate`, `TemplateRole`, `TEMPLATE_CONFIG_FIELDS` and `GAP_MARKER`. |
| `src/domain/interview.py` | `InterviewContext`, `InterviewAnswer` and `InterviewLog`. |
| `src/domain/legacy.py` | Read-only v1 models for the legacy `opinions.json` format and old debate records. |

### `src/storage/`

| Path | Role |
| --- | --- |
| `src/storage/__init__.py` | Package marker. |
| `src/storage/paths.py` | Slug and id checks, `safe_join` and `DataLayout`. |
| `src/storage/jsonio.py` | `read_json_tolerant`, `write_text_atomic`, `write_json_atomic` and `append_jsonl`. |
| `src/storage/personas.py` | `PersonaStore` for `cast/<slug>.json`. |
| `src/storage/situations.py` | `SituationStore` for situation files, overrides, relations and the staged copy. |
| `src/storage/runs.py` | `RunStore` for run metadata, the persona snapshot, relations and briefings. |
| `src/storage/debates.py` | `DebateStore` for records, event logs, LLM logs and legacy files. |
| `src/storage/migration.py` | `migrate_legacy`, `MigrationReport` and the legacy run id. |
| `src/storage/templates.py` | `TemplateStore` for package data templates. |
| `src/storage/interviews.py` | `InterviewStore` for saved interview logs. |
| `src/storage/settings.py` | `UserSettings`, `load_settings`, `save_settings` and `SettingsStore`. |

### `src/llm/`

| Path | Role |
| --- | --- |
| `src/llm/__init__.py` | Package marker. |
| `src/llm/port.py` | `LLMRuntime` and `LLMSession` protocols. |
| `src/llm/opencode_adapter.py` | `OpencodeRuntime`, `OpencodeSession`, `launch_server`, `find_opencode` and `build_config`. |
| `src/llm/fake.py` | `FakeRuntime`, `FakeSession`, `DemoScript` and `demo_runtime`. |
| `src/llm/parsing.py` | `extract_json_object` and `extract_json_array`. |
| `src/llm/prompts.py` | Every Spanish prompt template and builder. |

### `src/engine/`

| Path | Role |
| --- | --- |
| `src/engine/__init__.py` | Package marker. |
| `src/engine/engine.py` | `DebateEngine`, `EventSink` and `EngineCommandError`. |
| `src/engine/runner.py` | `EngineRunner`, the worker loop and the command handling. |
| `src/engine/commands.py` | The command dataclasses and the `Command` union. |
| `src/engine/pairing.py` | `PairingAgent`, `PairHistory`, `PairingResult`, `form_pairs`. |
| `src/engine/protocol.py` | Turn, answer and vote parsers and `red_line_flag`. |
| `src/engine/enforcement.py` | Persuasibility and verbosity enforcement. |
| `src/engine/voting.py` | `tally` and the outcome labels. |
| `src/engine/replay.py` | Replay view builders, Markdown render, event descriptions. |
| `src/engine/compare.py` | `compare_records` and the comparison view models. |

### `src/services/`

| Path | Role |
| --- | --- |
| `src/services/__init__.py` | Package marker. |
| `src/services/_common.py` | `resolve_layout`, `notify`, `ProgressCallback` and `MAX_AGENTS`. |
| `src/services/situations.py` | Situation use cases: create, get, list, show, brief, private, add/remove agent, duplicate. |
| `src/services/cast.py` | Cast use cases: generate, propose, review, save, edit, duplicate, list. |
| `src/services/briefing.py` | Briefing build, review, regenerate, accept, readiness. |
| `src/services/debates.py` | Prepare, start, re-run, list, load for replay, compare. |
| `src/services/overrides.py` | Get, set and clear overrides. |
| `src/services/relations.py` | Get, set, clear, clear all, propose and accept relations. |
| `src/services/interview.py` | Interview context, run and save log. |
| `src/services/templates.py` | List templates, get one, create a situation from one. |
| `src/services/workspace.py` | `workspace_status`, `StepStatus`, `Action`, `STEP_LABELS`. |
| `src/services/model_check.py` | `check_model`, `HealthMonitor`, `TrackedRuntime`, `TrackedSession`. |

### `src/ui/`

| Path | Role |
| --- | --- |
| `src/ui/__init__.py` | ANSI helpers: `c`, `red`, `green`, `yellow`, `cyan`, `bold`, `dim`, `error`, `warn`, `success`. |
| `src/ui/cli.py` | The argparse parser, the command handlers and the TUI launcher. |
| `src/ui/console.py` | Theme, agent styles, menu and key text, help text, console singleton. |
| `src/ui/input.py` | `Prompter`, `resolve_editor`, `run_editor`, reader factories and the cancel exceptions. |
| `src/ui/texts.py` | The plain-language terms, help texts, settings questions and message templates. |
| `src/ui/friendly.py` | Plain error text, next step and action per error code. |
| `src/ui/render.py` | Rich tables, workspace panel, compare tables and the live `DebateView`. |
| `src/ui/plain.py` | Plain renderer, command aliases, `parse_command`, `command_loop` and `run_plain`. |
| `src/ui/progress.py` | `StatusLine`, `llm_status` and `ServiceProgress`. |
| `src/ui/scales.py` | Word scales and style phrases. |
| `src/ui/crash.py` | The plain crash message and the console wait. |

### `src/ui/tui/`

| Path | Role |
| --- | --- |
| `src/ui/tui/__init__.py` | Package marker. |
| `src/ui/tui/context.py` | `Context`, `guarded`, `close_when_stopped`, `went_back`. |
| `src/ui/tui/hub.py` | The start screen loop. |
| `src/ui/tui/guided.py` | `GuidedOption` and `guided_choice`. |
| `src/ui/tui/workspace.py` | The workspace screen and the next-action runner. |
| `src/ui/tui/situation_screen.py` | Step 1 screen, new topic flows and topic copy. |
| `src/ui/tui/cast_screen.py` | Step 2 screen, the review loop and the cast flows. |
| `src/ui/tui/briefing_review.py` | Step 3 screen, overrides flow, build and review flows. |
| `src/ui/tui/relations_screen.py` | The relations screen and proposal review. |
| `src/ui/tui/debate_screen.py` | The live debate screen, the settings form and the start flow. |
| `src/ui/tui/result_screen.py` | Step 5 screen. |
| `src/ui/tui/replay_screen.py` | Replay and Markdown export. |
| `src/ui/tui/compare_screen.py` | The comparison screen and flow. |
| `src/ui/tui/interview_screen.py` | The test interview screen. |
| `src/ui/tui/setup_screen.py` | The setup assistant and the connection check. |
| `src/ui/tui/tools.py` | The tools menu, settings form and advanced view. |
| `src/ui/tui/names.py` | Names to show, styles and plain warnings. |
| `src/ui/tui/files.py` | Open a folder in the file manager. |

### `src/templates/situations/`

| Path | Role |
| --- | --- |
| `src/templates/situations/juicio.json` | Built-in court template. |
| `src/templates/situations/negociacion.json` | Built-in negotiation template. |
| `src/templates/situations/reunion.json` | Built-in meeting template. |

### `tests/`

| Path | Focus |
| --- | --- |
| `tests/__init__.py` | Test package marker. |
| `tests/conftest.py` | Fixtures: `data_root`, `real_cast`, `make_situation`, `make_v2`, `fake_runtime`, `no_network` and state cleanup. |
| `tests/engine_helpers.py` | Helpers to build and drive `DebateEngine` tests. |
| `tests/tui_helpers.py` | `make_ctx` and `screen_text` for TUI tests. |
| `tests/test_cli.py` | CLI help for every command, plain mode, wording audit and shims. |
| `tests/test_cli_phase1.py` | CLI hardening and path safety. |
| `tests/test_cli_phase2.py` | Status, persona proposal, overrides, briefings, migration. |
| `tests/test_cli_relations.py` | Relation CLI, relation prompts and the relation views. |
| `tests/test_compare.py` | Compare: pure engine, service, screens and CLI. |
| `tests/test_config.py` | Configuration resolution order. |
| `tests/test_debate_key_bar.py` | The key bar, Spanish command words and panel text. |
| `tests/test_debate_store.py` | Debate record, event log and audit log round trips. |
| `tests/test_demo_mode.py` | The `--fake` demo path and its labels. |
| `tests/test_domain_models.py` | Defaults, bounds, round trips and unknown fields. |
| `tests/test_domain_persona.py` | `check_persona` reports every parameter problem. |
| `tests/test_duplicate.py` | Duplicate persona and duplicate situation. |
| `tests/test_enforcement.py` | Persuasibility cap and verbosity limit. |
| `tests/test_engine_events.py` | Enforcement and events through the engine. |
| `tests/test_engine_prompts.py` | Priming, deltas, facts once, isolation and private questions. |
| `tests/test_engine_schedule.py` | Turns, limits, early end, extra turns, rounds and votes. |
| `tests/test_fake_runtime.py` | The scripted fake runtime. |
| `tests/test_guided_workspace.py` | The guided workspace pattern and back behavior. |
| `tests/test_harness.py` | The package is runnable and the suite is executable. |
| `tests/test_hub_navigation.py` | Start screen navigation. |
| `tests/test_import_rules.py` | Import layers, print/input ownership and direct writes. |
| `tests/test_interview.py` | Interview service, prompts and the optional log. |
| `tests/test_jsonio.py` | Tolerant reads, atomic writes and append-only logs. |
| `tests/test_launch.py` | Crash message, log, crash file and exit codes. |
| `tests/test_launchers_static.py` | Launchers read as text. No real run. |
| `tests/test_legacy_fixes.py` | The Phase 1 defect fixes. |
| `tests/test_logging.py` | File logging and the adapter log calls. |
| `tests/test_migration.py` | Additive and idempotent migration. |
| `tests/test_model_setup.py` | Settings, start check, health monitor, setup and friendly errors. |
| `tests/test_models.py` | Characterization tests for the model layer. |
| `tests/test_opencode_http.py` | The HTTP layer against a fake local server. |
| `tests/test_opencode_import_guard.py` | No Python SDK dependency. |
| `tests/test_packaging.py` | Package discovery, script, lock, ignores and launchers. |
| `tests/test_pairing.py` | Pairing rules and determinism. |
| `tests/test_parsing.py` | The single JSON extractor. |
| `tests/test_paths.py` | Slug checks and safe joins. |
| `tests/test_plain_text.py` | The plain-language layer. |
| `tests/test_platform_support.py` | System, editor and folder helpers on three systems. |
| `tests/test_protocol.py` | Turn, answer and vote parsing. |
| `tests/test_relations.py` | Relations: model, storage, snapshot, staleness, prompts, engine and proposal. |
| `tests/test_replay.py` | Replay from events and from the record. |
| `tests/test_runner.py` | Worker, pause, step, resume, commands, quit and crashes. |
| `tests/test_scales.py` | Word scales, review screen, numbers, lists, compare and interview. |
| `tests/test_service_briefing.py` | Briefing build, review, regenerate and readiness. |
| `tests/test_service_cast.py` | Cast generate, propose, save and edit. |
| `tests/test_service_debates.py` | Prepare, start, rerun, list, replay and confirmation. |
| `tests/test_service_overrides.py` | Overrides and briefing respect for fixed fields. |
| `tests/test_service_rerun.py` | New run from current personas. |
| `tests/test_service_workspace.py` | Workspace status over the life cycle. |
| `tests/test_store_personas.py` | Tolerant reads, atomic saves and no overwrite by default. |
| `tests/test_store_runs.py` | Run ids, snapshots and briefings. |
| `tests/test_store_situations.py` | Situation store and service. |
| `tests/test_targeted_fixes.py` | Regressions after Phase 3. |
| `tests/test_templates.py` | Templates as package data, creation, gap check, TUI and CLI. |
| `tests/test_tui_briefing_review.py` | Step 3 flows and interruptions. |
| `tests/test_tui_cast.py` | Step 2 flows. |
| `tests/test_tui_debate_screen.py` | Live debate screen commands, Ctrl+C and panel. |
| `tests/test_tui_interview.py` | Interview screens and CLI. |
| `tests/test_tui_relations.py` | Relations screen. |
| `tests/test_tui_workspace.py` | Workspace checklist and next action. |
| `tests/test_ui_input.py` | Prompter lines, choices, numbers, yes/no questions and editor. |
| `tests/test_ui_progress.py` | Status lines and plain output. |
| `tests/test_ui_render.py` | Renderables, the live view and tables. |
| `tests/test_ui_styles.py` | Theme segments and plain mode. |
| `tests/test_voting.py` | The vote tally table. |

Fixtures and golden files:

| Path | Content |
| --- | --- |
| `tests/fixtures/cast/alvaro.json` | Saved persona fixture. |
| `tests/fixtures/cast/elena-marchetti.json` | Saved persona fixture. |
| `tests/fixtures/cast/marcus-vale.json` | Saved persona fixture. |
| `tests/fixtures/cast/pepe.json` | Saved persona fixture. |
| `tests/fixtures/persona_no_params.json` | Persona without the newer parameters. |
| `tests/fixtures/situation/opinions_v1.json` | Legacy v1 `opinions.json`. |
| `tests/fixtures/debate_v1.json` | Legacy v1 debate record. |
| `tests/golden/priming_prompt.txt` | Golden priming prompt. |
| `tests/golden/compare_plain.txt` | Golden plain compare output. |

## Code map

| Symbol | Path | Role |
| --- | --- | --- |
| `AppConfig`, `load_config`, `set_cli_overrides`, `enable_demo` | `src/config.py` | Resolve configuration at call time. |
| `AppError`, `NotFound`, `InvalidInput`, `Conflict`, `LLMError` | `src/errors.py` | Error types with `message_es`, `code`, `details`, `params`. |
| `Persona`, `check_persona`, `persona_hash`, `ArgumentStyle` | `src/domain/persona.py` | Persona model and checks. |
| `Situation` | `src/domain/situation.py` | Situation metadata. |
| `AgentOverride`, `OverrideSet` | `src/domain/overrides.py` | Per-agent fixed fields. |
| `Briefing`, `BriefingSet`, `Run`, `FieldSource` | `src/domain/briefing.py` | Briefings and run metadata. |
| `DebateConfig`, `Turn`, `Discussion`, `DebateRecord`, `Outcome` | `src/domain/debate.py` | Debate schema v2. |
| `EventType`, `Event` | `src/domain/events.py` | Event types. |
| `RelationSet`, `Relation`, `RelationKind`, `relations_hash` | `src/domain/relations.py` | Relations. |
| `SituationTemplate`, `TemplateRole`, `GAP_MARKER` | `src/domain/template.py` | Templates. |
| `DataLayout`, `safe_join`, `validate_slug` | `src/storage/paths.py` | Path rules. |
| `write_json_atomic`, `write_text_atomic`, `append_jsonl`, `read_json_tolerant` | `src/storage/jsonio.py` | Only write path. |
| `PersonaStore` | `src/storage/personas.py` | Cast files. |
| `SituationStore` | `src/storage/situations.py` | Situation files and copy. |
| `RunStore` | `src/storage/runs.py` | Run snapshots and briefings. |
| `DebateStore` | `src/storage/debates.py` | Debate records and logs. |
| `migrate_legacy` | `src/storage/migration.py` | Legacy conversion. |
| `LLMRuntime`, `LLMSession` | `src/llm/port.py` | Runtime protocol. |
| `OpencodeRuntime`, `OpencodeSession`, `launch_server` | `src/llm/opencode_adapter.py` | Real model access. |
| `FakeRuntime`, `DemoScript`, `demo_runtime` | `src/llm/fake.py` | Test and demo runtime. |
| `extract_json_object`, `extract_json_array` | `src/llm/parsing.py` | JSON extraction. |
| `build_priming_prompt`, `build_first_turn_prompt`, `build_next_turn_prompt`, `wrap_untrusted` | `src/llm/prompts.py` | Prompt builders. |
| `DebateEngine`, `EventSink` | `src/engine/engine.py` | State machine and event sink. |
| `EngineRunner` | `src/engine/runner.py` | Worker, commands and queues. |
| `form_pairs`, `PairHistory`, `PairingAgent` | `src/engine/pairing.py` | Pairing. |
| `parse_turn`, `parse_vote`, `parse_answer`, `red_line_flag` | `src/engine/protocol.py` | Protocol parsing. |
| `apply_persuasibility`, `enforce_verbosity`, `max_argument_chars`, `max_confidence_delta` | `src/engine/enforcement.py` | Personality limits. |
| `tally` | `src/engine/voting.py` | Vote tally. |
| `view_from_events`, `view_from_record`, `render_view`, `describe_event` | `src/engine/replay.py` | Replay. |
| `compare_records`, `DebateComparison`, `FieldDiff` | `src/engine/compare.py` | Comparison. |
| `workspace_status`, `WorkspaceStatus`, `StepStatus`, `Action`, `STEP_LABELS` | `src/services/workspace.py` | Workspace status. |
| `build_briefings`, `review_update`, `regenerate_agent`, `accept`, `require_ready_for_debate` | `src/services/briefing.py` | Briefing use cases. |
| `prepare_debate`, `start_debate`, `prepare_rerun`, `list_debates`, `load_for_replay`, `compare_debates` | `src/services/debates.py` | Debate use cases. |
| `generate`, `propose_from_description`, `save_reviewed`, `edit_field`, `duplicate_draft` | `src/services/cast.py` | Cast use cases. |
| `create`, `duplicate`, `set_brief`, `set_private`, `add_agent`, `remove_agent` | `src/services/situations.py` | Situation use cases. |
| `set_override`, `clear_override`, `get_overrides` | `src/services/overrides.py` | Overrides. |
| `set_relation`, `clear_relation`, `clear_all`, `propose_relations`, `accept_proposals` | `src/services/relations.py` | Relations. |
| `run_interview`, `build_context`, `save_log`, `limits_for` | `src/services/interview.py` | Interview. |
| `check_model`, `HealthMonitor`, `TrackedRuntime` | `src/services/model_check.py` | Model health. |
| `build_parser`, `main`, `cmd_*` | `src/ui/cli.py` | CLI surface. |
| `Prompter`, `resolve_editor`, `ask_*` | `src/ui/input.py` | Input. |
| `guided_choice`, `GuidedOption` | `src/ui/tui/guided.py` | Menu pattern. |
| `run_tui` | `src/ui/tui/hub.py` | Start screen. |
| `workspace_screen`, `run_action` | `src/ui/tui/workspace.py` | Workspace screen. |
| `DebateScreen`, `start_debate_flow`, `run_debate_screen` | `src/ui/tui/debate_screen.py` | Live debate. |
| `run_plain`, `parse_command`, `COMMAND_ALIASES` | `src/ui/plain.py` | Plain debate mode. |
| `friendly`, `FriendlyMessage` | `src/ui/friendly.py` | Plain errors. |
| `TERMS`, `HELP_BY_SCREEN`, `STEP_TITLES` | `src/ui/texts.py` | Plain Spanish text layer. |

## Invariants

Do not break these rules. Each one has at least one test.

- `domain` imports no project module outside `domain`. `storage` imports only `domain`, `errors` and `storage`. `services` never import `ui`, `main`, `opencode_client` or `models`. `tests/test_import_rules.py` reads the imports.
- Only `src/ui/` calls `print` or `input`. `tests/test_import_rules.py` checks the AST of every other source file.
- Only `src/storage/jsonio.py` writes files. No other module calls `write_text`, `write_bytes` or `json.dump`. `tests/test_import_rules.py` checks the text.
- No module imports an opencode SDK. Only `src/llm/opencode_adapter.py` speaks HTTP. `tests/test_import_rules.py` and `tests/test_opencode_import_guard.py` check this rule.
- Tests never reach the network or start a real opencode server. `tests/conftest.py` blocks non-loopback sockets and `_spawn`.
- Persisted models keep unknown fields. `tests/test_domain_models.py` and `tests/test_store_personas.py` check round trips.
- `check_persona` reports bad parameters and does not clamp them silently. Saving through `save_reviewed` needs a clean check. `tests/test_domain_persona.py` and `tests/test_service_cast.py` check this rule.
- Legacy files stay read-only. `migrate_legacy` adds files and skips a migrated folder. `tests/test_migration.py` checks this rule.
- Replay gives the same view from the event log and from the record. `tests/test_replay.py` checks this rule.
- Relations reach only the holder, and an AI proposal never replaces a user relation. `tests/test_relations.py` checks this rule.
- A failed briefing carries no stance. An earlier good briefing stays on a failed retry. `tests/test_service_briefing.py` checks this rule.
- An interview writes no persona, run, debate or event. It writes a log only when the user asks. `tests/test_interview.py` checks this rule.
- A key bar letter acts only when the command line is empty. `tests/test_debate_key_bar.py` checks this rule.
- The TUI text uses plain Spanish words and shows no slug, path, command or English field key on the default path. `tests/test_plain_text.py` checks the text layer.
- The launchers hold no Python, no `pip` and no installer. `tests/test_launchers_static.py` checks them as text.
- Every CLI command path has a working `--help`. `tests/test_cli.py` checks this rule.
- The app stores no key, token or password. `src/ui/tui/setup_screen.py` runs `opencode auth login`. `tests/test_model_setup.py` checks the settings and assistant behavior.
- The engine uses no automatic summaries and never calls `Session.compact()`. The prompt builders in `src/llm/prompts.py` and `tests/test_engine_prompts.py` encode the deltas-only rule.
- The `src` package name, the `simulador` script, the file paths and the JSON keys stay stable. `tests/test_packaging.py` and `tests/test_import_rules.py` check parts of this rule.

## Test commands

Run these commands from the repository root. On Windows:

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\ruff.exe check src tests
```

On macOS and Linux, use the `python` and `ruff` programs of your virtual environment.

Focused runs:

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_voting.py
.venv\Scripts\python.exe -m pytest -q tests/test_import_rules.py
.venv\Scripts\python.exe -m pytest -q tests/test_engine_schedule.py tests/test_runner.py
.venv\Scripts\python.exe -m pytest -q tests/test_cli.py tests/test_plain_text.py
```

Test rules:

- The conftest points `ARGSIM_HOME` at a temporary folder. Never point a test at the real `cast/`, `situations/` or `debates/`.
- Use `FakeRuntime` or `DemoScript` for model replies. Never construct a real runtime in a test.
- Synchronize threads with `threading.Event`. Do not use `time.sleep` for synchronization.
- The default suite needs no network. The marker `network` exists but the default tests do not use it.
- Copy fixture personas into the temporary data root with `real_cast` or `make_v2`. Never edit the fixture files in place.

## Likely edit locations

| Task | Files to read first | Files to edit |
| --- | --- | --- |
| Change a debate rule | `src/engine/engine.py`, `src/domain/debate.py` | The matching engine module and its test |
| Change a prompt | `src/llm/prompts.py`, `tests/test_engine_prompts.py` | `src/llm/prompts.py`, `tests/golden/priming_prompt.txt` when needed |
| Add a CLI subcommand | `src/ui/cli.py`, `src/services/` | `src/ui/cli.py`, the service, the CLI tests |
| Add a TUI entry | `src/ui/tui/guided.py`, the screen file, `src/ui/texts.py` | The screen, `src/ui/texts.py`, the TUI test |
| Change the plain text | `src/ui/texts.py`, `src/ui/friendly.py` | Those files and `tests/test_plain_text.py` |
| Add a persona parameter | `src/domain/persona.py`, `src/services/cast.py` | Domain, review screens, prompts, tests |
| Add a relation kind | `src/domain/relations.py` | The enum, its Spanish label, the tests |
| Add a template | `src/templates/situations/`, `src/domain/template.py` | A new template JSON and `tests/test_templates.py` |
| Change storage layout | `src/storage/paths.py`, the store, `src/storage/migration.py` | Path method, store, migration step, tests |
| Change the adapter | `src/llm/opencode_adapter.py` | The adapter and `tests/test_opencode_http.py` |
| Change launchers or the start flow | `Simulador.bat`, `Simulador.command`, `simulador.sh`, `src/launch.py` | The launchers as text or `src/launch.py`, plus the static tests |
| Change the setup or start check | `src/services/model_check.py`, `src/ui/tui/setup_screen.py`, `src/ui/tui/context.py` | Those files and `tests/test_model_setup.py` |
| Change the document text | `project.md`, the document, the glossary | The document and `project.md` when a new term appears |

## Related documents

- [project.md](../../project.md) holds the stack, the conventions, the language contract and the glossary.
- [architecture.md](../developer/architecture.md) describes the layers, the modules and the data flow.
- [decisions.md](../developer/decisions.md) explains the reasons behind the rules.
- [run-and-test.md](../developer/run-and-test.md) gives the full command list.
- [extending.md](../developer/extending.md) lists detailed edit steps.
- [docs/user/guide.md](../user/guide.md) is the user manual.
