# Extending the system

This document lists the edit locations for common changes. The architecture is in [architecture.md](architecture.md). The decisions are in [decisions.md](decisions.md). The conventions and the glossary are in [project.md](../../project.md).

## Ground rules for every change

- Keep the import rules of `tests/test_import_rules.py`. Only `src/ui/` prints or reads stdin. Only `src/llm/opencode_adapter.py` speaks HTTP. Every write goes through `src/storage/jsonio.py`.
- Keep the screen text in Spanish and the code, comments, docstrings and tests in English.
- Keep unknown JSON fields. Use `extra="allow"` on persisted models and `schema_version` on every persisted file.
- Write tests first when the change has a deterministic test. Put a new test file next to the related tests in `tests/`.
- Add or update the help text in `src/ui/cli.py` and the related documents when a command, a flag or a message changes.

## Add or change a CLI subcommand

1. Add a `cmd_<name>(args)` function in `src/ui/cli.py`. It calls a service in `src/services/` and gives an exit code.
2. Add the parser in `build_parser` with the class `SpanishParser`. The parent parser sets the Spanish help headings.
3. Keep the output in Spanish. Use `ui.error`, `ui.warn` and `ui.success` for the lines.
4. Add a test in `tests/test_cli.py`, `tests/test_cli_phase1.py`, `tests/test_cli_phase2.py` or `tests/test_cli_relations.py`. `tests/test_cli.py` checks that every command path has a working `--help`.

## Add a global flag or a setting

- For a process-wide flag, add the argument in `build_parser` and pass it to `set_cli_overrides` in `main`. Resolve it in `load_config` in `src/config.py`.
- For a persistent user setting, add the field to `UserSettings` in `src/storage/settings.py`. `load_settings` keeps valid fields and drops an invalid type without a crash.
- The order is CLI flag, environment variable, `settings.json`, default.
- Add tests in `tests/test_config.py` or `tests/test_model_setup.py`. Use `monkeypatch.setenv` for the environment.

## Change a debate rule

| Rule | Edit location | Tests |
| --- | --- | --- |
| Pair selection, waiter rotation, opener | `src/engine/pairing.py` | `tests/test_pairing.py` |
| Turn JSON fields and parsing | `src/engine/protocol.py` and `src/llm/prompts.py` | `tests/test_protocol.py` |
| Persuasibility cap and argument length | `src/engine/enforcement.py` and `DebateConfig` in `src/domain/debate.py` | `tests/test_enforcement.py`, `tests/test_engine_prompts.py` |
| Vote count, quorum, outcome labels | `src/engine/voting.py` | `tests/test_voting.py` |
| Rounds, early end, plenary, phases | `src/engine/engine.py` | `tests/test_engine_schedule.py`, `tests/test_engine_events.py` |
| Live commands and worker commands | `src/engine/commands.py`, `src/engine/engine.py`, `src/engine/runner.py` | `tests/test_runner.py` |
| Typed live command words and aliases | `src/ui/plain.py` and `src/ui/tui/debate_screen.py` | `tests/test_debate_key_bar.py`, `tests/test_tui_debate_screen.py` |
| Live help text and key bar words | `src/ui/texts.py` | `tests/test_debate_key_bar.py` |
| Event types and payloads | `src/domain/events.py` and the emit sites | `tests/test_engine_events.py`, `tests/test_replay.py` |

A command that needs a new worker action goes through these files in order:

1. `src/engine/commands.py`: add a dataclass to the `Command` union.
2. `src/engine/engine.py`: add the method that changes the record.
3. `src/engine/runner.py`: add the branch in `_apply`.
4. `src/ui/plain.py`: add the typed word to `COMMAND_ALIASES` and `parse_command`.
5. `src/ui/tui/debate_screen.py`: add the key or command handling.
6. `src/ui/texts.py`: add the help line to `DEBATE_COMMAND_HELP`.

## Add a persona field or a parameter

1. Add the field to `Persona` in `src/domain/persona.py`. Set a default so old files still load.
2. Add the field to `check_persona` when the value needs validation or a default report. Add it to `_HASH_IGNORED` only when the field is bookkeeping, not character data.
3. Add the label to `PARAM_LABELS_ES` or the label map in the same module.
4. Add the field to the review list in `src/ui/tui/cast_screen.py` (`REVIEW_FIELDS`) and the CLI review in `src/ui/cli.py` (`_REVIEW_FIELDS`, `_FIELD_LABELS`).
5. Add the field to the prompts in `src/llm/prompts.py` when the model must see it.
6. Add tests in `tests/test_domain_persona.py`, `tests/test_models.py`, `tests/test_service_cast.py` and `tests/test_tui_cast.py`.

## Add a persisted file or field

1. Add a path method to `DataLayout` in `src/storage/paths.py`. Use `safe_join` and `validate_slug`, `validate_run_id` or `validate_debate_id`.
2. Add the pydantic model in `src/domain/` with `extra="allow"` and `schema_version`.
3. Add a store class in `src/storage/` that reads with `read_json_tolerant` and writes with `write_json_atomic` or `append_jsonl`.
4. Add a `.gitignore` rule when the new path holds runtime data.
5. Add tests in `tests/test_paths.py` and `tests/test_store_*.py`. Cover unknown fields, a damaged file and a path escape attempt.

## Add a relation kind

1. Add the value to `RelationKind` and its Spanish label to `RELATION_KIND_ES` in `src/domain/relations.py`.
2. Add the kind to `SYMMETRIC_KINDS` when its inverse has the same kind.
3. The CLI choices, the UI picker and the proposal prompt read the enum, so they update without extra code.
4. Add cases to `tests/test_relations.py`, `tests/test_cli_relations.py` and `tests/test_tui_relations.py`.

## Add a situation template

1. Add `src/templates/situations/<slug>.json`. The file name must equal the slug.
2. Fill these fields: `schema_version`, `slug`, `title_es`, `description_es`, `brief_skeleton`, `roles` and `debate_defaults`.
3. Give the template 2 to 12 roles. Each role has `key`, `label_es` and optional hint fields.
4. Use only these `debate_defaults` keys: `min_turns_per_agent`, `max_rounds`, `plenary` and `plenary_turns_per_agent`.
5. Mark a placeholder in the brief with `[[...]]`. The workspace checks the marker only for a situation with a `template` value.
6. Add a test in `tests/test_templates.py`. The `pyproject.toml` package data pattern already includes `src/templates/situations/*.json`.

## Change a model prompt

1. Edit `src/llm/prompts.py`. Prompt text is Spanish.
2. Wrap user or model text with `wrap_untrusted`. The priming prompt tells the model that text inside delimiters is data.
3. Keep an unmodified prompt byte-identical for a situation without relations. `tests/test_engine_prompts.py` and `tests/golden/priming_prompt.txt` protect this rule.
4. Run `tests/test_engine_prompts.py`, `tests/test_interview.py` and `tests/test_engine_schedule.py`.

## Add or change a TUI screen

1. Add the screen in `src/ui/tui/`. Show the breadcrumb with `ctx.breadcrumb(slug, step_key)` for a step screen.
2. Use `guided_choice` for a menu. Put the main actions first and the secondary actions in the `more` list.
3. Keep every earlier key and typed word as a hidden alias when a screen changes.
4. Add the Spanish text to `src/ui/texts.py`. The TUI text must not show a slug, a file name, a CLI command, JSON or an English field key in the default path.
5. Handle errors with `guarded(ctx, action)` and `ctx.error(exc)`.
6. Add a test in `tests/test_tui_*.py`. Use `make_ctx` and `screen_text` from `tests/tui_helpers.py`.

## Change the plain-language text or an error message

- Change the screen words in `src/ui/texts.py`. `tests/test_plain_text.py` checks the plain glossary and the banned words.
- To add a plain error, add the `code` branch in `_BY_CODE` in `src/ui/friendly.py`.
- Keep `message_es` on the `AppError` unchanged for the CLI.
- `src/ui/console.py` gives a status color from the first words of a message. Keep those first words stable when you move a message.

## Change the model adapter or the start check

- The adapter is `src/llm/opencode_adapter.py`. Only this module speaks to `opencode`.
- Never write the server password to a file or the log.
- `tests/test_opencode_http.py` fakes the HTTP layer. `tests/test_opencode_import_guard.py` and `tests/test_import_rules.py` block an SDK import.
- The start check is in `src/services/model_check.py`. It warns and never blocks an action.
- The start flow is in `src/launch.py`. The launchers stay thin. `tests/test_launchers_static.py` reads them as text.

## Add a dependency or change packaging

1. Change `pyproject.toml`. Keep `requirements.txt` at `-e .`.
2. The package discovery pattern must include every `src.*` package. `tests/test_packaging.py` checks this rule.
3. The script entry is `simulador = "src.launch:main"`. `tests/test_packaging.py` checks this value.
4. Start the test suite and the ruff check. Add a test when a new rule matters.

## Add a migration step

1. Edit `src/storage/migration.py`.
2. Keep the step additive and idempotent. Never remove or rewrite a legacy file.
3. Report each new file in `SituationMigration.files`. Add a note for a skipped entry.
4. Add a fixture under `tests/fixtures/` and a test in `tests/test_migration.py`.

## Update the documentation

- `project.md` holds the stack, the conventions, the language contract, the document map and the glossary.
- Update the glossary when you add a term that the documents use.
- Run the ASD-STE100 linter on each Markdown file that you write or change. Fix each `advisory-free` finding.
- Keep every cited path equal to a real path in the repository.

## Related documents

- [architecture.md](architecture.md) describes the modules and the data flow.
- [decisions.md](decisions.md) explains the design decisions.
- [run-and-test.md](run-and-test.md) gives the commands.
- [docs/agents/map.md](../agents/map.md) gives the file and code map for agents.
- [docs/user/guide.md](../user/guide.md) is the user manual.
- [project.md](../../project.md) holds the conventions and the glossary.
