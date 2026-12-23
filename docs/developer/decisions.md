# Design decisions

This document lists the main design decisions, their reasons and the evidence in the source and the tests. The structure is in [architecture.md](architecture.md). The conventions and the glossary are in [project.md](../../project.md).

## Engine and scheduling

### 1. One deterministic engine with one worker

`DebateEngine` in `src/engine/engine.py` holds the state and does one work item per `tick`. It never prints and never reads input. `EngineRunner` in `src/engine/runner.py` owns one worker thread, a command queue and the event queue. The UI sends commands from the main thread and reads events from the queue.

Reason: tests can drive the engine directly with a `FakeRuntime`, and the live UI stays responsive during a slow model request.

Evidence: `tests/test_runner.py`, `tests/test_engine_schedule.py`, `tests/test_engine_events.py`.

### 2. Turn deltas only, no automatic summaries

Each agent keeps one persistent session for the whole debate. The priming prompt holds the persona, the briefing, the private text, the brief and the turn protocol. Later prompts carry only new facts, new partner turns and the current effective position. `Fact.delivered_to` prevents a second delivery of the same fact.

The engine never calls `Session.compact()`. A fact reaches all agents. A partner turn reaches only the agent in that discussion.

Reason: information isolation is structural. An agent learns from its partner only. The context stays bounded without an extra model call.

Evidence: `src/llm/prompts.py`, `src/engine/engine.py`, `tests/test_engine_prompts.py`, `tests/test_engine_schedule.py`.

### 3. Pairing by opposing stance with a repeat penalty

`form_pairs` in `src/engine/pairing.py` computes a signed score: `+confidence` for `a favor`, `-confidence` for `en contra` and `0` for `abstencion`. The pair weight is the score difference minus 60 for each earlier meeting plus a small assertiveness balance term.

With an odd number of agents, one agent waits. The waiter rotates, so no agent waits two rounds in a row. The opener is the agent with more assertiveness. Ties use the number of earlier openers and the slug order. The result is deterministic.

Reason: the discussion should place opposing positions together and avoid repeated pairs. The weight function lives in one module so a change stays local.

Evidence: `tests/test_pairing.py`, `src/engine/engine.py`.

### 4. Strict turn protocol with one corrective retry

`src/engine/protocol.py` parses the JSON reply. An invalid or missing `argument` makes the reply invalid. `wants_to_end` must be a JSON boolean. An unknown stance keeps the previous effective stance and emits a `protocol_warning`.

The engine sends one corrective message after an invalid reply. A second invalid reply emits `turn_failed`. `max_consecutive_failures` ends a discussion with reason `error`. A transport `LLMError` gets one retry after `retry_delay_s`.

Reason: the code must not infer agreement or a stance from free text.

Evidence: `tests/test_protocol.py`, `tests/test_engine_schedule.py`.

### 5. Personality rules live in code

`src/engine/enforcement.py` applies the parameters:

- `max_confidence_delta(p)` is `persuasibility_base + persuasibility_step * p`. With the defaults, the delta is 4 points at 0 and 44 points at 10.
- `apply_persuasibility` caps the signed-score move per turn. A flip from `en contra` to `a favor` must cross zero.
- `max_argument_chars(v)` is `verbosity_base_chars + verbosity_step_chars * v`. With the defaults, the limit is 300 characters at 0 and 1500 at 10.
- `enforce_verbosity` cuts an overlong argument at a sentence end, or at a space, and adds a mark.

A crossed red line is a self-reported `red_line` field. `red_line_flag` maps a valid 1-based index to the persona text. An invalid index gives a flag with index 0 and a warning.

Reason: the model cannot be trusted to obey its own parameter limits. A self-report avoids a judge call and text heuristics.

Evidence: `tests/test_enforcement.py`, `tests/test_engine_prompts.py`.

### 6. Official outcome by majority with a quorum

`tally` in `src/engine/voting.py` computes the outcome:

- Fewer than half of the agents with a decisive vote (`a favor` or `en contra`) gives `sin quorum`. Exactly half meets the quorum.
- A higher `a favor` count gives `a favor`, and a higher `en contra` count gives `en contra`. A tie gives `empate`.
- A closed debate gives `cerrado` and no vote requests.
- A failed vote counts as `sin respuesta`, never as an abstention.
- The vote table shows the confidence-weighted sum as information only.

Evidence: `tests/test_voting.py`.

### 7. Early end and extra turns

A discussion ends by `agreement` only when the last two turns come from different agents, both set `wants_to_end`, and every agent reached `min_turns_before_early_end` turns. It ends by `min_turns` when every agent reaches its budget.

`grant_extra_turns` adds turns to both budgets. It can reopen a discussion of the current round that ended by `min_turns` or `agreement`.

Evidence: `src/engine/engine.py`, `tests/test_engine_schedule.py`, `tests/test_debate_key_bar.py`.

### 8. Optional plenary with a fixed order

`DebateConfig.plenary` defaults to false. When enabled, the plenary runs after the last round and before the vote. The speaking order sorts agents by assertiveness, then by slug. Each agent speaks `plenary_turns_per_agent` times.

An agent sees its own relations with each speaker once, when that speaker first addresses the plenary.

Evidence: `src/engine/engine.py`, `src/engine/pairing.py`, `tests/test_engine_prompts.py`.

## Persistence and replay

### 9. Self-contained debate records

`prepare_debate` in `src/services/debates.py` copies the brief, private texts, personas, briefings, overrides and the run's relation snapshot into `DebateRecord`. The run snapshot stays the source of truth for old debates.

Reason: replay and compare must work after a later edit to `cast/` or `private/`. The record keeps every fact needed to rebuild the debate view.

Evidence: `src/domain/debate.py`, `src/storage/debates.py`, `tests/test_service_debates.py`, `tests/test_replay.py`.

### 10. Atomic writes and append-only logs

`src/storage/jsonio.py` holds the only write helpers. `write_text_atomic` writes a temporary file in the target folder, flushes it, calls `fsync` and replaces the target with `os.replace`. `append_jsonl` appends one line and flushes it.

Reason: an interrupted write must not corrupt a saved record. The event log and the LLM log grow by append.

Evidence: `tests/test_jsonio.py`, `tests/test_import_rules.py`.

### 11. Run snapshots and staleness hashes

A run in `runs/<run-id>/` stores the persona snapshot and `Run.persona_hashes`. `Run.relations_hash` records the active relations at snapshot time. `workspace_status` compares these hashes with the current files.

A persona edit or a relation edit makes the run stale and suggests a re-run. An override edit does not, because `prepare_debate` reads the current overrides.

Evidence: `src/storage/runs.py`, `src/services/workspace.py`, `tests/test_store_runs.py`, `tests/test_service_workspace.py`.

### 12. Unknown fields survive load and save

Persisted models set `extra="allow"`. Every persisted file carries `schema_version`. The persona store and the settings store keep unknown keys. The stores read with `read_json_tolerant`.

Reason: a file from a newer version must not lose data when an older version loads it.

Evidence: `src/domain/persona.py`, `src/storage/settings.py`, `tests/test_models.py`, `tests/test_store_personas.py`, `tests/test_domain_models.py`.

### 13. A failed briefing never carries an invented stance

A briefing failure stores `status="failed"` with no stance and an error text. If the agent already had a good briefing in the same run, the service keeps it and reports the failure. `require_ready_for_debate` refuses a debate while a briefing is missing or failed.

Evidence: `src/services/briefing.py`, `src/domain/briefing.py`, `tests/test_service_briefing.py`, `tests/test_service_rerun.py`.

### 14. A partial new run stays a draft

A first run becomes current at the first good briefing, so failed agents can be retried in that run. When an earlier run exists, a partial new run stays a draft and the earlier run stays current. A run with no good briefing does not become current. The CLI report explains the state.

Evidence: `src/services/briefing.py`, `tests/test_service_briefing.py`, `tests/test_service_rerun.py`.

### 15. Additive and idempotent migration

`migrate_legacy` in `src/storage/migration.py` adds `situation.json` and the `r000-legacy` run to a legacy situation folder. It reads the personas and briefings from `opinions.json`. It never uses the current `cast/` for that snapshot. It never removes or rewrites old files. A second run skips the migrated folder.

The CLI calls the migration at program start, except for the `migrate` subcommand. The TUI also offers it in the tools menu.

Evidence: `tests/test_migration.py`, `tests/test_legacy_fixes.py`.

### 16. Replay and compare stay read-only and pure

`load_for_replay` reads the record and the event log. `view_from_events` and `view_from_record` give the same `ReplayView` for a finished debate. `render_view` produces the Markdown text.

`compare_records` in `src/engine/compare.py` reads two records and returns a comparison view model. The service refuses legacy records and two references to the same debate.

Evidence: `tests/test_replay.py`, `tests/test_compare.py`, `tests/test_cli_phase2.py`.

## Model access and configuration

### 17. The HTTP adapter is the only server client

`src/llm/opencode_adapter.py` starts `opencode serve` on a loopback port. It sets a random password in `OPENCODE_SERVER_PASSWORD` and uses HTTP Basic auth with user `opencode`. It injects the `debate-agent` through `OPENCODE_CONFIG_CONTENT`. The agent denies the file and shell tools.

Each session gets a separate conversation. A failed transport call gets one retry. `abort` sends an interrupt request. The adapter marks a session as stuck when it could not interrupt that session's turn. A new prompt then does not queue behind the old turn.

Evidence: `tests/test_opencode_http.py`, `tests/test_opencode_import_guard.py`, `tests/test_import_rules.py`.

### 18. The runtime port and the fake runtime

`src/llm/port.py` defines `LLMRuntime` and `LLMSession`. `FakeRuntime` in `src/llm/fake.py` scripts the replies. `DemoScript` produces canned replies for `--fake`. The `no_network` fixture in `tests/conftest.py` blocks non-loopback connects and real server starts.

Reason: the full suite runs without network access and without a model.

Evidence: `tests/test_fake_runtime.py`, `tests/test_demo_mode.py`, `tests/test_harness.py`.

### 19. Configuration resolves at call time

`load_config` in `src/config.py` reads the CLI overrides, the environment and `settings.json` on each call. The order is CLI flag, environment variable, `settings.json`, default. The data root defaults to the repository root. `settings.json` lives inside the data root.

The file stores the model id, the editor choice and the setup state. It never stores a key, a token or a password.

Evidence: `src/storage/settings.py`, `tests/test_config.py`, `tests/test_model_setup.py`.

### 20. Thin launchers and one start module

`Simulador.bat`, `Simulador.command` and `simulador.sh` only find `uv` and start `uv run --frozen simulador`. They set `UV_PROJECT_ENVIRONMENT=.venv-simulador`, so they do not touch the developer `.venv`. All the start logic lives in `src/launch.py`.

`launch.main` catches Ctrl+C and unexpected errors. On an unexpected error it writes the traceback to the log or to a crash file and shows a plain message. With no arguments it gives exit code 0. With arguments it gives the CLI exit code.

Evidence: `src/launch.py`, `src/ui/crash.py`, `tests/test_launch.py`, `tests/test_launchers_static.py`, `tests/test_packaging.py`.

## Domain rules

### 21. The code reports persona parameters and never hides them

`check_persona` in `src/domain/persona.py` builds a safe persona and a list of `PersonaIssue` objects. A missing parameter goes to `defaulted_fields`. An invalid value becomes a default for runtime use and gets an issue. In both cases `params_reviewed` is false.

`save_reviewed` in `src/services/cast.py` refuses to save while an issue or a defaulted field remains. It sets `params_reviewed=True` only after a valid check. The raw draft keeps the user values for review.

Evidence: `tests/test_domain_persona.py`, `tests/test_service_cast.py`, `tests/test_store_personas.py`.

### 22. A relation points from a source to a target and stays private to the holder

A relation has a `source`, a `target`, a kind and a note of at most 300 characters. Only the holder sees it, and only about a partner in the current discussion or the plenary. The priming prompt, the ask prompt and the vote prompt carry no relations.

`propose_relations` sends the brief and the public persona data only. `accept_proposals` never replaces a relation that the user set. A relation change makes the current run stale.

Evidence: `src/domain/relations.py`, `src/services/relations.py`, `src/llm/prompts.py`, `tests/test_relations.py`, `tests/test_cli_relations.py`, `tests/test_tui_relations.py`.

### 23. The test interview is not a debate

`run_interview` in `src/services/interview.py` opens one new session and asks 1 to 3 questions. It reads only the draft, the agent's own private text, its own briefing and the relations it holds. It writes no persona, no run, no debate and no event. `save_log` writes a short log only when the user asks for it.

Evidence: `src/domain/interview.py`, `src/storage/interviews.py`, `tests/test_interview.py`, `tests/test_tui_interview.py`.

### 24. Duplicate copies the user data, not the history

`duplicate` in `src/services/situations.py` and `SituationStore.copy_situation` copy the per-agent private Markdown files, `overrides.json` and `relations.json`. They do not copy the `runs` folder, the `debates` folder or `opinions.json`. The store stages the copy in `<data_root>/tmp/dup-<hex>/` and moves it into place with one `os.replace`. An existing target slug raises `Conflict`.

A persona duplicate becomes an unreviewed draft with `cloned_from` set. It uses no model request.

Evidence: `src/storage/situations.py`, `src/services/cast.py`, `tests/test_duplicate.py`.

### 25. Templates are package data

`TemplateStore` reads JSON files from `src/templates/situations/` through `importlib.resources`. `SituationTemplate` accepts only `min_turns_per_agent`, `max_rounds`, `plenary` and `plenary_turns_per_agent` in `debate_defaults`. A template needs 2 to 12 roles.

The role assignment guides the persona picker. The app does not store it and does not send it to a prompt. A template brief can use `[[...]]` gap markers. `workspace_status` checks the gaps only when the situation has a `template` value.

Evidence: `src/domain/template.py`, `src/storage/templates.py`, `src/services/templates.py`, `tests/test_templates.py`.

### 26. Word scales and the plain-language layer

`src/ui/scales.py` maps each 0-10 parameter to five words. The ranges are 0-1, 2-3, 4-6, 7-8 and 9-10. The fixed values are 0, 3, 5, 7 and 10. A word sets its fixed value unless the current value is already inside the range.

`src/ui/texts.py` holds the plain Spanish terms. `src/ui/friendly.py` maps an error code to a plain sentence and one next step. The CLI keeps the exact `message_es` text. The TUI hides technical words behind `Detalles técnicos` and `Opciones avanzadas`.

Evidence: `tests/test_scales.py`, `tests/test_plain_text.py`, `tests/test_ui_styles.py`, `tests/test_guided_workspace.py`.

## UI and process rules

### 27. The CLI stays for scripting and the TUI calls the services

`src/ui/cli.py` keeps the argparse subcommands for scripts. The TUI screens call the same services. Screen titles use `Tema`, `Personajes`, `Preparación` and `Resultado`. The CLI, the files and the JSON keys keep the words `situation`, `cast` and `briefing`.

Old keys and typed words remain as hidden aliases, so a simplified screen keeps every earlier feature reachable.

Evidence: `src/ui/cli.py`, `src/ui/texts.py`, `tests/test_cli.py`, `tests/test_plain_text.py`, `tests/test_hub_navigation.py`.

### 28. The key bar acts only on an empty command line

`DebateScreen` in `src/ui/tui/debate_screen.py` binds P, D, G, V, S and ? only when the command line is empty. A key handler returns a token. The main loop asks the follow-up questions with the normal prompter and sends a command to the runner.

Typing a letter on a non-empty line types text. Enter on an empty line opens the typed command line. A leading `/` also starts a command.

Evidence: `tests/test_debate_key_bar.py`, `tests/test_tui_debate_screen.py`, `tests/test_ui_input.py`.

### 29. The start check warns and never blocks

`HealthMonitor` in `src/services/model_check.py` runs one real request in a background thread at TUI start. It runs only on a TTY, outside plain mode, outside demo mode, and when `start_check` is true in `settings.json`. The result follows the last real model result.

When the model does not respond, the screens show a notice. An action that needs the model asks before it continues, with `No` as the default answer. An action that does not need the model still works.

The setup assistant runs on the first TUI start until the user finishes or selects `Saltar`. It runs `opencode auth login`, selects the model id and tests the connection.

Evidence: `tests/test_model_setup.py`, `src/ui/tui/setup_screen.py`, `src/ui/tui/context.py`.

### 30. No secret and no extra layer

The application never writes a key, a token or a password to a file or to the log. The model credentials stay in the store of `opencode`.

The program uses no asyncio, no `Session.compact()` and no UI library beyond `rich` and `prompt_toolkit`. The rules of `PLAN.md` section 6, the import tests and the packaging tests protect these limits.

Evidence: `tests/test_model_setup.py`, `tests/test_import_rules.py`, `tests/test_packaging.py`, `PLAN.md`.

## Related documents

- [architecture.md](architecture.md) gives the module map and the data flow.
- [extending.md](extending.md) lists the edit points for each rule.
- [docs/agents/map.md](../agents/map.md) gives the file map for agents.
- [project.md](../../project.md) holds the conventions and the glossary.
