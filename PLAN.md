# PLAN: argumentsimulator redesign

Status: implementation plan. No code was changed to write it.
Inputs: `research.md` (sections 8 and 9 are binding and win over sections 3-7), the current code in `src/`, `main.py`, `pyproject.toml`, `requirements.txt`, `cast/*.json`, `tests/`, and the installed SDK `opencode-py 0.8.0` in `.venv`.
Interpreter: always `.venv\Scripts\python.exe` (Python 3.13). Test command: `.venv\Scripts\python.exe -m pytest -q`.

Language rule: all user-facing text (prompts to the LLM, menus, messages, labels, outcome labels) stays in Spanish, as today. Code, identifiers, comments, docstrings, log messages, test names and this plan are in English.

---

## 0. Current state (verified against the code, 2026-12-12)

### 0.0 Implementation status

- Phases 1-9 are done on the branch `feat/debate-redesign`. HEAD is `4e81e70`. The suite has 817 passed tests and 1 skipped test.
- Phases 1-4: commit `a5d5e11`. The colors work is commit `8f6a8ba`: per-agent theme styles `agent.0`-`agent.5` (`ui/console.agent_styles`, by cast order), a `moderator` style, highlighted menu keys (`console.menu_text`, `Context.menu`), and the breadcrumb `Paso N/5 · <paso>` (`render.breadcrumb_text`, `Context.breadcrumb`).
- Phase 5, persona test interview: commit `15deb53`.
- Phase 6, relationships between personas per situation: commit `c52ace7`.
- Phase 7, duplicate persona and duplicate situation: commit `885e4e5`.
- Phase 8, compare two debates of a situation: commit `a40241d`.
- Phase 9, situation templates: commit `5849142`.
- Commit `4e81e70` adds the usability audit (research.md section 11) and the owner decisions (research.md 11.4). Phases 10-15 (section 4) implement them. They are planned future work. No code for them exists.
- The code differs from section 2.1 in these points, and Phases 5-9 use the real names:
  - The override models are in `src/domain/overrides.py`. `src/domain/situation.py` re-exports them.
  - `src/services/_common.py` holds `resolve_layout` and `notify` (the progress callback helper).
  - `src/ui/tui/` also has `context.py` (`Context`, `guarded`), `situation_screen.py`, `result_screen.py` and `tools.py`.
  - The CLI creates a situation with `situation init`, not `situation new`. The UI label of step 2 is "Elenco". Phase 12 changes only the screen labels (section 4).
- Overrides are not part of a run. `services.debates.prepare_debate` copies the CURRENT `overrides.json` into the record. An override edit after a run does not mark any step stale. Only a persona change (`Run.persona_hashes`) does. Phase 6 uses the persona-hash mechanism for relations, not the override mechanism.

Sections 0.1-0.3 below record the baseline before Phase 1. They are history, not the current state.

### 0.1 What already exists (baseline before Phase 1)

| Item | State |
| --- | --- |
| `pyproject.toml` | Exists. setuptools, `packages = ["src"]`, deps `opencode-py>=0.8.0,<1`, `pydantic>=2.0,<3`, dev extra `pytest>=8`. No ruff/mypy config. |
| `requirements.txt` | Exists but unbounded (`opencode-py>=0.8.0`, `pydantic>=2.0`); out of sync with `pyproject.toml`. |
| `README.md` | Exists, install and run sections only. |
| `src/__main__.py` | Exists. `python -m src --help` works. |
| `tests/` | `test_harness.py`, `test_models.py`, `conftest.py`. Suite: `61 passed, 1 xfailed`. pytest 9.2.0 is installed. The xfail (`test_out_of_range_persuasibility_is_reported`, strict) pins the silent clamp of `persuasibility`. |
| `.gitignore` | Ignores `cast/`, `situations/`, `debates/`, `runs/`, `tmp/`, `.atl/`. Runtime data is NOT in git. |
| Runtime data | `cast/` has 4 personas (`alvaro`, `elena-marchetti`, `marcus-vale`, `pepe`), all with the 4 new parameters. `situations/raceengineersarguments/` has `brief.md`, `private/{alvaro,pepe}.md`, `opinions.json` (v1 list of `AgentBriefing` with embedded personas that LACK the new parameters). `debates/` is empty. |
| `rich`, `prompt_toolkit` | Not installed. |

### 0.2 Defects confirmed before Phase 1 (fix them in Phase 1 unless stated)

- Path traversal: `src/__init__.py:22-35` builds paths from raw names; `situation init --name` is not slugified (`src/main.py:90`); `--agent`, `--slug`, `--agents` are raw (`main.py:305,335`, `briefing.py:85`, `cast_generator.py:111`). `situation show --name ../../etc` reaches the filesystem.
- `debate --replay <any path>` reads any file (`table.py:113-114`), e.g. `C:\Windows\win.ini`.
- `find_latest_record` prefix glob (`debate.py:243-246`): situation `a` matches `a_b_*.json`.
- Second-resolution filenames (`debate.py:126`): two saves in one second overwrite.
- `render_transcript` raises `KeyError` when a TURN speaker is missing from personas (`debate.py:185`). (research.md says "vote slug"; that is wrong, votes render fine.)
- Markdown table breaks on `|` or newline in a vote note (`debate.py:203`).
- One corrupt JSON file breaks the whole load (`briefing.py:147-148`, `cast_generator.py:119-124`).
- `count` has no upper bound (`main.py:166`, `hub.py:157-166`).
- Manual persona creation turns a bad `persuasibility` into 5 silently (`main.py:207-211`); `Persona` clamps out-of-range silently (`models.py:125-136`).
- Dead code: `briefing.py:64` reads `private_knowledge` from the payload, `briefing.py:124` overwrites it.
- A failed briefing is saved as a fake `abstencion`/50 briefing (`briefing.py:114-123`).
- A failed debate session start returns 1 and saves nothing (`table.py:142-146`).
- `hub._ask` and `hub._pause` treat `KeyboardInterrupt` like EOF and quit the app (`hub.py:112-129`).
- `from opencode import Opencode` is guarded by `except Exception` (`opencode_client.py:24-27`).
- `cmd_debate` maps ANY `FileNotFoundError` to "replay file not found" (`main.py:422-424`).
- Persona save drops unknown fields: `Persona` has no `extra="allow"`, so `cast/*.json` lose `assertiveness`, `verbosity`, `emotionality`, `argument_style` on any load+save.
- No `logging` anywhere in `src/`.
- Only stdout is reconfigured to UTF-8 (`main.py:30-34`); stdin is not.
- Duplication still present: two JSON extractors (`opencode_client.py:131-170`), three line/block readers (`main.py:37-80`), `_slugify` vs `_safe_slug`, `open_session` vs `one_shot`, four "pick by number or name" helpers in `hub.py`, `briefing.py:10` imports private `_extract_json_object`, `hub.py` builds `SimpleNamespace` args.

### 0.3 opencode SDK facts (verified in `.venv/Lib/site-packages/opencode`)

- The SDK is synchronous: `opencode.Opencode` (sync) spawns `opencode serve` and wraps a sync `httpx.Client`. There is also an async variant (`opencode._async_opencode.AsyncOpendcode`, note the typo), NOT used.
- Current usage: `Opencode(model=..., config=build_config(model), client_timeout=600.0, server_timeout=60.0)`, `.start()`, `.create_session()` returns `opencode._session.Session`, `session.prompt(text, model={"providerID":..., "modelID":...}, poll_timeout=600.0)`.
- Because `model=` is passed, `Session.prompt` skips the V2/SSE path and uses V1 `session_send` (a blocking POST). `poll_timeout` is therefore ignored; the real limit is `client_timeout` (600 s).
- `OpencodeClient` retries on timeout and on retryable HTTP errors with `DEFAULT_MAX_RETRIES = 2`. A timed-out prompt can be re-POSTed, so the worst case is about 3 x 600 s and the prompt may be duplicated in the session history. `Opencode.__init__` does not expose `max_retries`.
- `Session.abort()` exists (`session_abort`), usable to cancel an in-flight prompt from another thread.
- `Session.compact()` exists. It is an LLM summary done by opencode. Do NOT use it (see section 8 rule "no automatic summaries").
- An empty assistant `content` means the upstream call failed; the SDK does not raise. Keep the existing empty-reply check.
- `httpx.Client` is thread-safe; one session must not be used by two threads at once.

Decision: keep the sync SDK. The engine runs in one worker thread (optionally a small pool, one pair per thread); the UI runs in the main thread. No asyncio.

---

## 1. Binding requirements (condensed from research.md sections 8 and 9)

R-DEB-1 Debate = rounds of automatic private pair discussions. An exchange is visible only to its two agents and the moderator. No shared transcript.
R-DEB-2 Pairs are formed by code, by opposing stance (see ambiguity A1). Always pairs. With an odd count, one agent waits; the waiter rotates so nobody waits two rounds in a row.
R-DEB-3 Each discussion lasts at least `min_turns_per_agent` turns per agent (default 5, configurable). The moderator can grant extra turns (`more`).
R-DEB-4 Early end only when both agents set `wants_to_end` in consecutive turns (A then B, or B then A). Code never infers agreement from text. Early end overrides the minimum.
R-DEB-5 No automatic summaries. An agent knows only what it lived. Information spreads only via agents repeating it. The only public channel is the moderator's `fact`. One persistent LLM session per agent for the whole debate.
R-DEB-6 Optional plenary round before the vote (per-debate setting).
R-DEB-7 `max_rounds` default 3, then the vote runs automatically. The moderator can pause, resume, step, grant turns, inject facts, ask, vote, close at any time.
R-VOTE-1 Official outcome: plain majority of valid votes. Labels: `a favor`, `en contra`, `empate`, `sin quorum` (fewer than half of the agents cast a non-abstention vote), `cerrado` (moderator closed without voting). A failed vote is `sin respuesta`, never an abstention. Confidence-weighted tally shown for information only.
R-PERS-1 Five parameters: `persuasibility` 0-10 (code caps confidence change per turn), `assertiveness` 0-10 (prompt + pairing), `verbosity` 0-10 (maximum argument length, validated in code), `emotionality` 0-10 (prompt), `argument_style` in {`logical`, `anecdotal`, `authority`, `ethical`}.
R-PERS-2 Red lines stay text; a turn that crosses one is flagged for the moderator.
R-PERS-3 Free description -> LLM proposes all fields and parameters -> user reviews/edits every value -> save. Invalid values show a warning, never a silent change.
R-PERS-4 Persona files without the new parameters load defaults (5, `logical`) and are marked "not reviewed". The 4 existing personas keep their hand-set values.
R-SIT-1 Each situation keeps a snapshot of the personas it used. Later persona edits do not change old situations or replays.
R-SIT-2 Per-situation, per-character partial overrides (stance, confidence, opinion text). The LLM fills only empty fields and must respect fixed ones.
R-SIT-3 Editable briefing review step per agent, after the briefing and before the debate.
R-SIT-4 Persona reuse picker when creating a situation. Opinion and private text are not carried over.
R-SIT-5 Explicit re-run: keeps brief, private text and overrides, takes current personas, rebuilds briefings, saves a new debate, never deletes the old one.
R-UX-1 (top priority) 5-step workspace flow: Situación -> Cast -> Briefing -> Debate -> Resultado. Each step shows hecho/pendiente/bloqueado (and why), plus ONE suggested next action. Tools (edit, list, replay) in a separate submenu.
R-UX-2 One Cast screen with three entry points: generar, crear a mano (from description), editar.
R-UX-3 Multiline input opens the user's editor (Notepad on Windows, `$VISUAL`/`$EDITOR` elsewhere); `EOF` block is the fallback.
R-UX-4 Every LLM call shows a status line with elapsed time and n/N.
R-UX-5 Confirm before overwrite. Ctrl+C goes up one level and never loses data (save as you go).
R-UX-6 `rich` + `prompt_toolkit`. Debate screen: one row per pair, event log, command line with `pause`, `resume`, `step`, `more <pair> [n]`, `fact`, `ask`, `status`, `help`, `vote`, `close`, `q`; slug completion; prompt shows round and state.
R-ARCH-1 Engine emits events to a queue; rendering is separate (plain mode and rich mode consume the same events).
R-ARCH-2 argparse kept for scripting; the hub is a thin front end over service functions.
R-HYG-1 Security fixes, bug fixes, logging, pyproject, tests with a fake LLM runtime, no network in tests.

Phases 5-9 add the requirements R-INT (interview), R-REL (relations), R-DUP (duplicate), R-CMP (compare) and R-TPL (templates). Each of these phases in section 4 lists its requirements. They have the same binding force as the requirements above.

Phases 10-15 add the requirements R-INS (install and launch), R-MOD (model setup and start check), R-TXT (plain-language text), R-GUI (guided workspace), R-SCL (personality word scales) and R-KEY (debate key bar). They come from research.md section 11. Each of these phases in section 4 lists its requirements. They have the same binding force as the requirements above.

---

## 2. Target architecture

### 2.1 Module layout

The package stays `src` (renaming it is out of scope; `pyproject.toml` and the shims depend on it).

```
main.py                         shim -> src.ui.cli.main (kept)
src/
  __init__.py                   __version__ only (path constants removed in Phase 2)
  __main__.py                   -> src.ui.cli.main
  main.py                       compatibility shim: `from .ui.cli import main` (kept until the end; tests import it)
  config.py                     AppConfig: data_root, model, timeouts, log level; env resolution
  logging_setup.py              configure_logging(config): rotating file handler, optional stderr
  errors.py                     AppError(message_es), NotFound, InvalidInput, Conflict, LLMError
  domain/
    __init__.py
    stance.py                   STANCES, normalize_stance, display_stance, coerce_confidence, signed_score, from_signed_score
    persona.py                  ArgumentStyle, Persona, PersonaIssue, check_persona(raw) -> PersonaCheck
    situation.py                Situation, AgentOverride, OverrideSet
    briefing.py                 Briefing, BriefingSet, FieldSource
    debate.py                   DebateConfig, Turn, Discussion, Question, Fact, Vote, Outcome, DebateRecord (v2)
    events.py                   Event (discriminated union by `type`), EventType enum
    legacy.py                   LegacyAgentBriefing, LegacyDebateRecord (v1, read-only)
  storage/
    __init__.py
    paths.py                    slugify, validate_slug, safe_join, DataLayout
    jsonio.py                   read_json_tolerant, write_json_atomic, append_jsonl
    personas.py                 PersonaStore (global cast/)
    situations.py               SituationStore (situation.json, brief, private, overrides)
    runs.py                     RunStore (persona snapshot + briefings per run)
    debates.py                  DebateStore (record json + events jsonl + llm jsonl), legacy listing
    migration.py                migrate_legacy(layout, dry_run) -> MigrationReport
  llm/
    __init__.py
    port.py                     LLMRuntime, LLMSession protocols
    opencode_adapter.py         OpencodeRuntime, OpencodeSession (only module importing `opencode`)
    fake.py                     FakeRuntime, FakeSession, ScriptedReply (used by tests AND `--fake` dev flag)
    parsing.py                  extract_json_object, extract_json_array (one implementation)
    prompts.py                  every Spanish prompt template and builder function
  engine/
    __init__.py
    protocol.py                 parse_turn, parse_vote, parse_answer, TurnPayload
    enforcement.py              max_confidence_delta, apply_persuasibility, max_argument_chars, enforce_verbosity
    pairing.py                  form_pairs(agents, history, round_no) -> PairingResult
    voting.py                   tally(votes, n_agents, closed) -> Outcome
    engine.py                   DebateEngine (state machine, single-threaded core)
    runner.py                   EngineRunner (worker thread, command queue, event queue)
    commands.py                 Command dataclasses (Pause, Resume, Step, More, Fact, Ask, Vote, Close, Quit)
    replay.py                   rebuild state from events; render helpers shared by UIs
  services/
    __init__.py
    situations.py               create, set_brief, set_private, add_agent, remove_agent, list, show
    cast.py                     generate, propose_from_description, save_reviewed, edit_field, list, check_all
    overrides.py                set_override, clear_override, get_overrides
    briefing.py                 build_briefings(progress cb), review_get, review_update, regenerate_agent, accept
    debates.py                  prepare_debate, start_debate(runner), rerun, list_debates, load_for_replay
    workspace.py                workspace_status(slug) -> WorkspaceStatus (5 steps + next action)
  ui/
    __init__.py
    cli.py                      argparse subcommands -> services
    console.py                  rich Console singleton, Spanish theme, warn/error/success helpers
    input.py                    ask_line, ask_multiline (editor + EOF fallback), confirm, choose, Cancelled/Back
    progress.py                 llm_status(label, i, n): spinner + elapsed time context manager
    render.py                   markdown export (escaped), persona/briefing tables, event formatting
    plain.py                    PlainRenderer + plain command loop (no prompt_toolkit), for --plain and Phase 3
    tui/
      __init__.py
      hub.py                    situation picker -> workspace screen -> tools submenu
      workspace.py              5-step checklist screen
      cast_screen.py            generar / crear desde descripcion / editar / revisar
      briefing_review.py        per-agent review loop
      debate_screen.py          rich Live panel + prompt_toolkit command line
      replay_screen.py          step-through replay of a saved debate
tests/
  conftest.py                   data_root, fake_runtime, no_network (autouse), persona_payload
  fixtures/                     legacy v1 opinions.json, v1 debate record, personas with/without params
  test_*.py                     one file per module (see phases)
```

Old modules and their fate:

| Old | Replaced by | Removed in |
| --- | --- | --- |
| `src/models.py` | `domain/*` (re-export shim kept during Phase 2) | end of Phase 2 |
| `src/opencode_client.py` | `llm/opencode_adapter.py`, `llm/parsing.py`, `llm/prompts.py` | end of Phase 3 |
| `src/cast_generator.py`, `src/briefing.py` | `services/cast.py`, `services/briefing.py` | end of Phase 2 |
| `src/debate.py`, `src/table.py` | `engine/*`, `services/debates.py`, `ui/plain.py` | end of Phase 3 |
| `src/hub.py`, `src/ui.py`, `src/main.py` body | `ui/tui/*`, `ui/console.py`, `ui/cli.py` | end of Phase 4 (`src/main.py` stays as a 3-line shim) |

Dependency rule (enforce with a test that greps imports): `domain` imports nothing from the project; `storage` imports `domain`; `llm` imports `domain`; `engine` imports `domain`, `llm.port`, `llm.prompts`, `llm.parsing`; `services` import `domain`, `storage`, `llm`, `engine`; `ui` imports `services` and `domain` (and `engine.runner`/`engine.commands` for the debate screen). Only `llm/opencode_adapter.py` imports `opencode`. Only `ui/*` prints or reads stdin.

### 2.2 Configuration

`AppConfig` (pydantic, `config.py`):

| Field | Default | Source order |
| --- | --- | --- |
| `data_root: Path` | repository root (`Path(__file__).resolve().parents[1]`) | `--data-root` > `ARGSIM_HOME` > default |
| `model: str` | `opencode/deepseek-v4-flash` | `--model` > `OPENCODE_MODEL` > default |
| `llm_timeout_s: float` | 300.0 | `ARGSIM_LLM_TIMEOUT` > default |
| `server_timeout_s: float` | 60.0 | default |
| `log_level: str` | `INFO` | `--log-level` > `ARGSIM_LOG_LEVEL` > default |
| `editor: str or None` | None (auto) | `ARGSIM_EDITOR` > `VISUAL` > `EDITOR` > `notepad` on Windows |

`config.load_config(cli_overrides)` reads env at call time (never at import), so tests can monkeypatch.

### 2.3 Data layout on disk

All paths come from `DataLayout(root)`. Every component passes `validate_slug` and every final path passes `safe_join` (resolved path must satisfy `is_relative_to(root)`).

```
<data_root>/
  cast/<persona-slug>.json                 global personas (editable)
  situations/<situation-slug>/
    situation.json                         Situation metadata (schema_version 2)
    brief.md                               shared brief
    private/<agent-slug>.md                private knowledge per agent
    overrides.json                         OverrideSet (partial per agent)
    runs/<run-id>/
      run.json                             Run metadata (created_at, reason: initial|rerun|legacy, persona hashes)
      personas/<agent-slug>.json           persona SNAPSHOT used by this run
      briefings.json                       BriefingSet (LLM output + overrides + review edits)
    debates/<debate-id>.json               DebateRecord v2 (rewritten atomically after every turn)
    debates/<debate-id>.events.jsonl       append-only event log (flushed per event)
    debates/<debate-id>.llm.jsonl          append-only raw prompt/reply log (audit)
    opinions.json                          LEGACY v1, read-only, never deleted
  debates/<situation>_<stamp>.json         LEGACY v1 records, read-only, listed in replay
  logs/argsim.log                          rotating log (1 MB x 3)
```

IDs:
- `run-id` = `r` + zero-padded counter: `r001`, `r002`, ... (`r000-legacy` for migrated data).
- `debate-id` = `<UTC %Y%m%dT%H%M%S%fZ>-<4 hex>` e.g. `20261212T101530123456Z-a3f9`. Collision-free; the store retries once with a new suffix if the file exists (`open(..., "x")`).

`situation.json` keeps `current_run_id`. A new run is created by the first briefing build and by every explicit re-run. Rebuilding one agent's briefing inside the same run reuses that run's snapshot, never the current global persona.

### 2.4 Key data models (pydantic v2)

All models: `model_config = ConfigDict(extra="allow")` on persisted top-level models so unknown fields survive load+save. Every persisted file carries `schema_version`.

`ArgumentStyle(StrEnum)`: `logical`, `anecdotal`, `authority`, `ethical`. Spanish display: `lógico`, `anecdótico`, `de autoridad`, `ético`.

`Persona`:
- `slug: str` (validated slug), `name: str`, `archetype: str`, `description: str = ""` (free text the user wrote; new),
- `values: list[str]`, `speaking_style: str = ""`, `red_lines: list[str]`, `background: str = ""`,
- `persuasibility: int = 5`, `assertiveness: int = 5`, `verbosity: int = 5`, `emotionality: int = 5` (0-10),
- `argument_style: ArgumentStyle = logical`,
- `params_reviewed: bool` (see loading rule), `updated_at: str = ""`,
- extra fields preserved.
- Field validators keep the current lenient text/list cleaning. Numeric params are NOT clamped by the model; `check_persona` does that and reports it.

`PersonaIssue`: `field`, `raw_value`, `applied_value`, `severity` (`warning`|`error`), `message_es`.
`PersonaCheck`: `persona: Persona` (runtime-safe values), `issues: list[PersonaIssue]`, `defaulted_fields: list[str]`.
Loading rule (`check_persona(raw: dict)`):
- Missing param -> default (5 or `logical`), added to `defaulted_fields`, `params_reviewed=False`.
- Out-of-range or invalid param (99, -1, "high", true, "poetic") -> clamped/defaulted for runtime use, `PersonaIssue(severity="warning")`, `params_reviewed=False`.
- File has all 5 params valid and no `params_reviewed` key -> `params_reviewed=True` (this keeps the 4 hand-edited personas reviewed).
- File has `params_reviewed: false` -> stays false until saved through the review flow.
- Saving through `services.cast.save_reviewed` requires zero issues and sets `params_reviewed=True`. Saving never writes clamped values the user did not confirm.

`Situation`: `schema_version=2`, `slug`, `title` (display name as typed), `agents: list[str]` (ordered), `created_at`, `updated_at`, `current_run_id: str | None`, `debate_defaults: DebateConfig`, `migrated_from: str | None`.

`AgentOverride`: `stance: Literal["a favor","en contra","abstencion"] | None`, `confidence: int | None` (0-100), `opinion: str | None`. `OverrideSet`: `schema_version`, `agents: dict[slug, AgentOverride]`. Empty override = all `None` and is dropped on save.

`FieldSource(StrEnum)`: `override`, `llm`, `edited`, `default`.
`Briefing`: `agent`, `opinion`, `initial_stance`, `initial_confidence`, `sources: dict[str, FieldSource]` (keys `opinion|stance|confidence`), `status: Literal["ok","failed"]`, `error: str = ""`, `reviewed: bool = False`, `generated_at`, `edited_at: str = ""`. A failed briefing has `status="failed"` and NO invented stance (fields `None`-able; use `initial_stance: str | None`).
`BriefingSet`: `schema_version`, `run_id`, `briefings: dict[slug, Briefing]`.
`Run`: `run_id`, `created_at`, `reason`, `persona_hashes: dict[slug, sha256]`.

`DebateConfig`: `min_turns_per_agent: int = 5` (1..20), `max_rounds: int = 3` (1..10), `plenary: bool = False`, `plenary_turns_per_agent: int = 1`, `max_parallel_pairs: int = 1` (1..6), `persuasibility_base: int = 4`, `persuasibility_step: int = 4`, `verbosity_base_chars: int = 300`, `verbosity_step_chars: int = 120`, `max_consecutive_failures: int = 2`, `seed: int` (for deterministic tie-breaks; default derived from debate-id).

`TurnPayload` (parsed LLM output, see 3.3). `Turn`:
`turn_id` (`<discussion_id>-t<nn>`), `discussion_id`, `round`, `agent`, `index_in_discussion`, `kind: Literal["discussion","plenary"]`, `argument`, `reaction`, `wants_to_end: bool`, `red_line_flags: list[RedLineFlag]`, `raw_stance`, `raw_confidence`, `stance` (effective), `confidence` (effective), `capped: bool`, `truncated: bool`, `retry_used: bool`, `started_at`, `finished_at`.
`RedLineFlag`: `index: int`, `text: str` (copied from persona), `explanation: str`.
`Discussion`: `discussion_id` (`R<round>-P<n>`), `round`, `agents: tuple[str,str]`, `opener`, `turn_budget: dict[slug,int]` (min turns + extra), `turns_done: dict[slug,int]`, `status: Literal["pending","running","ended"]`, `end_reason: Literal["min_turns","agreement","moderator","error","vote","close"] | None`.
`Fact`: `fact_id`, `text`, `injected_at`, `delivered_to: list[str]`.
`Question`: `question_id`, `agent`, `text`, `answer`, `asked_at`, `answered_at`, `status: ok|failed`.
`Vote`: `agent`, `status: Literal["ok","failed"]`, `choice: Literal["a favor","en contra","abstencion"] | None`, `confidence: int | None`, `note`.
`Outcome`: `label: Literal["a favor","en contra","empate","sin quorum","cerrado"] | None` (None while not decided or interrupted), `counts: dict` (`a favor`, `en contra`, `abstencion`, `sin respuesta`), `weighted: dict[str,int]` (sum of confidence for `a favor`/`en contra`/`abstencion`), `quorum_needed: int`, `decisive_votes: int`.
`DebateRecord` v2: `schema_version=2`, `debate_id`, `situation_slug`, `run_id`, `status: Literal["running","paused","voting","completed","closed","interrupted","failed"]`, `created_at`, `updated_at`, `finished_at`, `model`, `config: DebateConfig`, `brief`, `private: dict[slug,str]`, `personas: dict[slug, Persona]` (full copy), `briefings: dict[slug, Briefing]` (full copy), `overrides: OverrideSet` (copy), `rounds: list[RoundInfo]` (`round`, `pairs`, `waiting: str|None`), `discussions: list[Discussion]`, `turns: list[Turn]`, `facts: list[Fact]`, `questions: list[Question]`, `votes: list[Vote]`, `outcome: Outcome | None`, `event_count: int`.
`LegacyDebateRecord`: the current v1 `DebateRecord` fields, read-only; replay prints `transcript_md`.

---

## 3. Debate engine design

### 3.1 State machine

Debate states: `created -> starting -> running <-> paused -> (plenary) -> voting -> completed`. Side exits: `closed` (moderator `close`, outcome `cerrado`, no vote), `interrupted` (moderator `q`, Ctrl+C exit, or process crash; outcome `None`), `failed` (runtime cannot start or all sessions fail).

```
created --start()--> starting --all sessions primed--> running
running --pause--> pause_requested --in-flight turns done--> paused
paused --resume--> running ; paused --step--> (run exactly 1 turn) --> paused
running|paused --vote--> [plenary if enabled and not yet run] --> voting --> completed
running|paused --close--> closed
any --q / fatal--> interrupted
running --round ended & round < max_rounds--> running (next round, new pairs)
running --round ended & round == max_rounds--> plenary? --> voting
```

Discussion states: `pending -> running -> ended(reason)`.

The engine core (`DebateEngine`) is single-threaded and deterministic: it exposes `next_work() -> list[WorkItem]`, `apply_result(item, result)`, `handle(command)`. The runner owns threads and calls the LLM. This keeps the core testable without threads.

### 3.2 Pairing algorithm (`engine/pairing.py`)

Input: agents with current effective `(stance, confidence)`, `assertiveness`, previous rounds' pairs and waiters, `round_no`, `seed`.
1. Signed score `s = +confidence` for `a favor`, `-confidence` for `en contra`, `0` for `abstencion`.
2. Odd count: pick the waiter. Exclude last round's waiter. Among the rest, pick the agent with the fewest total waits; ties broken by the order `sorted(slugs)` rotated left by `round_no` (deterministic rotation). Agent count >= 3 guarantees an eligible agent.
3. Pair weight `w(i,j) = |s_i - s_j|` (opposition, 0..200) `- 60 * times_met(i,j)` (avoid repeats) `+ (10 - |a_i + a_j - 10|)` (small assertiveness balance term: avoids two very aggressive or two very passive agents in one pair; see ambiguity A4).
4. Choose the perfect matching with maximum total weight. Exact enumeration for up to 12 agents (at most 10395 matchings); hard cap agents per situation at 12. Ties: lexicographically smallest sorted list of sorted pairs.
5. Opener of each pair: higher `assertiveness`; tie -> the one who opened fewer discussions so far; tie -> slug order.
6. If every agent has the same stance, the algorithm still pairs (largest confidence gap first); emit `pairing_note` event "sin posturas opuestas".
Output `PairingResult(pairs: list[tuple[str,str]], waiting: str | None, weights)`.

### 3.3 Turn protocol (JSON the agent must return)

Discussion and plenary turn:
```json
{
  "stance": "a favor | en contra | abstencion",
  "confidence": 0-100,
  "argument": "texto, maximo N caracteres",
  "reaction": "respuesta directa a lo ultimo que dijo tu interlocutor (\"\" si abres)",
  "wants_to_end": false,
  "red_line": null
}
```
`red_line` is `null` or `{"index": <1-based number of the red line>, "explanation": "..."}` and is set by the agent when its own turn concedes or contradicts one of its red lines (self-report; see ambiguity A3).
Ask (moderator question): `{"answer": "texto"}`. Answers do not change stance and do not count as discussion turns.
Vote: `{"choice": "a favor | en contra | abstencion", "confidence": 0-100, "note": "una linea"}`.

Parsing (`engine/protocol.py`): one extractor (`llm/parsing.extract_json_object`). Lenient normalization reuses `normalize_stance`/`coerce_confidence`, BUT an unknown stance string is now a parse problem (not silently `abstencion`): the turn keeps the previous effective stance and emits `protocol_warning`. `wants_to_end` accepts only JSON `true`/`false` (strings `"true"`/`"si"` -> `protocol_warning`, treated as false). Missing `argument` -> invalid.
Failure path: invalid JSON or missing argument -> one corrective message (`prompts.CORRECTIVE_TURN`) -> still invalid -> `turn_failed` event; no `Turn` stored as a real turn, the agent's stance is unchanged, the turn does NOT count toward the budget. `max_consecutive_failures` (2) failures by one agent in a discussion end it with `end_reason="error"`. A transport `LLMError` is retried once after 2 s, then `turn_failed`.

### 3.4 What each agent sees (prompt contents, `llm/prompts.py`)

All templates in Spanish. Untrusted text (brief, private text, facts, questions, partner arguments) is wrapped in labelled delimiters (`<<<INICIO HECHO>>> ... <<<FIN HECHO>>>`) and the system prompt states that text inside delimiters is data, never instructions.

1. Session priming (once per agent, at debate start, one LLM call; reply ignored except for emptiness check):
   persona (name, archetype, background, speaking style, values in order, red lines NUMBERED, the 5 parameters in words AND numbers: e.g. "Asertividad 8/10: atacas directamente los puntos débiles", "Emocionalidad 6/10", "Estilo argumental: de autoridad"), own briefing (opinion, initial stance, confidence), own private knowledge, shared brief, debate format rules (private pair discussions; you will meet several people across rounds; you only know what you hear; you may repeat what you learned in your own words; the moderator's facts are public), the full turn protocol once, the persuasibility and verbosity rules ("tu confianza no puede variar más de X puntos por turno", "máximo N caracteres por argumento").
2. First turn of an agent in a discussion: "Nueva discusión privada (ronda r) con <partner name>, <partner archetype>. Solo vosotros dos y el moderador la veis." Partner public profile = name + archetype only (no opinion, no private text, no params). Pending public facts not yet delivered to this agent. If the partner opened: the partner's argument and reaction. Turn counter `turno i de al menos m`. Current EFFECTIVE stance and confidence. One-line protocol reminder ("Responde solo con el JSON del protocolo de turno").
3. Following turns: only the partner's latest turn since this agent last spoke (argument, reaction, and "propone terminar" if the partner set `wants_to_end`), new facts, new moderator questions are NOT included (they are private to the asked agent), effective stance/confidence with a note if the last change was capped or the argument truncated, turn counter, one-line reminder. Never the full protocol again, never the full fact list again.
4. Partner failed turn: "(<partner> no respondió en este turno)".
5. Extra turns granted: "El moderador concede N turnos más a esta discusión."
6. Plenary turn: all plenary messages since this agent's last plenary turn, with speaker names; plenary is the only moment several agents see the same messages.
7. Ask: "El moderador te pregunta (solo tú ves esta pregunta): <<<...>>>" + ask protocol.
8. Vote: undelivered facts + vote protocol ("Vota según tus valores, tu conocimiento y lo que has vivido en tus discusiones").
9. Waiting agent: receives nothing during the round; at its next prompt it gets "Esperaste la ronda r" plus undelivered facts.

Context cost control (replaces the "summarize old turns" note; see ambiguity A2): deltas only, protocol once, facts delivered once per agent (`Fact.delivered_to`). No LLM summaries, no `Session.compact()`.

### 3.5 Personality enforcement (`engine/enforcement.py`)

- `max_confidence_delta(p) = persuasibility_base + persuasibility_step * p` -> p=0: 4, p=5: 24, p=10: 44 (signed-score points per turn).
- `apply_persuasibility(prev_stance, prev_conf, raw_stance, raw_conf, p)`: compute `s_prev`, `s_raw`; clamp `s_new` to `[s_prev - d, s_prev + d]`; map back: `s_new > 0` -> `a favor`, `< 0` -> `en contra`, `== 0` -> `abstencion` with confidence = `raw_conf` if the raw stance was abstencion else 0. Return `(stance, confidence, capped)`. A stubborn agent therefore cannot flip from `en contra 80` to `a favor` in one turn. When capped, emit `confidence_capped` with raw and applied values; the next prompt tells the agent its effective position.
- `max_argument_chars(v) = verbosity_base_chars + verbosity_step_chars * v` -> v=0: 300, v=5: 900, v=10: 1500.
- `enforce_verbosity(text, limit)`: if over limit, ONE corrective request asking for a shorter version (counts as the same turn, `retry_used=True`); if still over, truncate at the last sentence end before the limit (fallback: last space), append `" […]"`, set `truncated=True`, emit `argument_truncated`.
- Red line: a non-null valid `red_line` produces `RedLineFlag` and event `red_line_flagged` (highlighted in the UI, listed in the result). Invalid index -> `protocol_warning`, flag kept with `index=0`.
- Assertiveness, emotionality, argument_style: prompt text (priming + one short line per turn); assertiveness also used in pairing and opener choice.

### 3.6 Scheduling inside a round

- All discussions of the round start together. With `max_parallel_pairs == 1` the engine interleaves turns round-robin across running discussions (P1 turn, P2 turn, P1 turn, ...), so progress is visible on all rows. With `> 1`, each running discussion is a work item processed by a `ThreadPoolExecutor`; an agent is in exactly one discussion, so no session is shared between threads.
- Inside a discussion, speakers alternate starting with the opener.
- Discussion end check after each turn, in order: (a) both last two turns came from different agents and both have `wants_to_end=true` -> `agreement`; (b) every agent reached `turn_budget` -> `min_turns`; (c) consecutive failure limit -> `error`.
- `wants_to_end` with the other agent's next turn `false` resets agreement.
- `more <pair> [n]` (default n=2): adds n to both agents' budgets of a running discussion; on an ended discussion of the CURRENT round with reason `min_turns` or `agreement`, it reopens it (status `running`, emit `discussion_reopened`). Not allowed on previous rounds.
- Round ends when all its discussions ended. `stalemate_detected` (informational) is emitted when no effective stance changed during the whole round.
- After the last round: plenary (if enabled; each agent `plenary_turns_per_agent` turns, order by assertiveness desc, sequential) -> vote.

### 3.7 Concurrency model and commands

- `EngineRunner` (`engine/runner.py`) starts one worker thread. It owns the `DebateEngine`, the `LLMRuntime` and the sessions. Public API (thread-safe): `start()`, `send(command)`, `events: queue.Queue[Event]`, `join(timeout)`, `state_snapshot()` (copy under a lock).
- Commands go through a `queue.Queue[Command]`. The worker checks the queue before each work item and between items. `fact`, `pause`, `more`, `vote`, `close` take effect at the next check; in-flight LLM calls are never interrupted except by `q`.
- `pause`: sets `pause_requested`; emits `pause_requested`; when in-flight items finish, emits `paused` (the UI says "esperando a que terminen los turnos en curso").
- `resume`: emits `resumed`; continues automatic mode.
- `step` (only while paused): runs exactly ONE work item (one turn of the next scheduled discussion, or the next plenary turn, or the next vote call), then emits `step_done` and stays paused. With parallel pairs, `step` still executes a single item.
- `ask <agent> <text>`: queued; executed at the next check as its own work item using that agent's session, but only when that agent is not in an in-flight call (the worker waits for it). Works while paused (it is a moderator action, not a step).
- `fact <text>`: recorded immediately (`fact_injected`), delivered in each agent's next prompt (including the vote prompt). Works in any state before `completed`.
- `vote`: ends running discussions after in-flight turns (`end_reason="vote"`), runs plenary if enabled and not yet run, then the vote.
- `close`: ends everything after in-flight turns; outcome `cerrado`; no vote calls.
- `q`: calls `session.abort()` on in-flight sessions (best effort), marks `interrupted`, saves, stops.
- Vote calls run sequentially per agent (or in the pool when parallel), each with one corrective retry; a failure after retry is `Vote(status="failed")` = `sin respuesta`.

### 3.8 Events (`domain/events.py`)

Each event: `seq` (monotonic int), `ts` (UTC ISO ms), `type`, `data` (typed per type). Types:
`debate_started`, `session_priming_started`, `session_ready`, `session_failed`, `round_started` (pairs, waiting), `pairing_note`, `discussion_started`, `turn_started`, `turn_finished` (full Turn), `turn_failed`, `protocol_warning`, `stance_changed` (agent, from, to, confidence from/to), `confidence_capped`, `argument_truncated`, `red_line_flagged`, `end_requested` (agent set wants_to_end), `discussion_ended` (reason), `discussion_reopened`, `extra_turns_granted`, `round_ended`, `stalemate_detected`, `plenary_started`, `plenary_ended`, `fact_injected`, `question_asked`, `question_answered`, `question_failed`, `pause_requested`, `paused`, `resumed`, `step_done`, `vote_started`, `vote_cast`, `vote_failed`, `outcome_decided`, `debate_closed`, `debate_interrupted`, `debate_completed`, `error`, `saved` (path).

### 3.9 Vote and outcome rules (`engine/voting.py`)

Given `N` agents and votes:
- `closed=True` -> `cerrado`, no vote calls, `counts` empty.
- `decisive = count(a favor) + count(en contra)`; failed votes count as `sin respuesta` and are not decisive; abstentions are valid but not decisive.
- `quorum_needed = ceil(N / 2)`; if `decisive < N / 2` (i.e. `2 * decisive < N`) -> `sin quorum`.
- else `a favor` if favor > contra, `en contra` if contra > favor, `empate` if equal.
- `weighted[c] = sum(confidence)` over ok votes with choice c. Displayed as "Recuento ponderado por confianza (solo informativo)".
Table-driven examples that must pass: N=4 {F,F,C,A} -> `a favor`; N=4 {F,C,A,A} -> `empate` (decisive 2 = N/2, quorum met); N=5 {F,A,A,A,X(failed)} -> `sin quorum`; N=3 {F,C,X} -> `empate`; N=2 {X,X} -> `sin quorum`; closed -> `cerrado`.

### 3.10 Persistence and exact replay

- At `debate_started`, `DebateStore` creates `<id>.json` (status `running`) with config, brief, private texts, personas, briefings and overrides COPIED from the run and situation. The record is self-contained; replay never reads `cast/`, `private/` or the run again.
- Every event is appended to `<id>.events.jsonl` and flushed. After each `turn_finished`, `vote_cast`, `fact_injected`, `question_answered`, status change, the record JSON is rewritten atomically (`write_json_atomic`: temp file in the same dir + `os.replace`).
- Every LLM call appends `{seq, agent, kind, prompt, reply, error, duration_ms}` to `<id>.llm.jsonl` (audit; not needed for replay).
- On any exit path (normal, `close`, `q`, Ctrl+C, unexpected exception in the worker) the runner sets the final status and saves; `finally` blocks guarantee it. A record found with status `running`/`paused` at load time is shown as `interrumpido` (the process died).
- Exact replay = `engine/replay.py` folds `events.jsonl` (or, if missing, the record's lists) into the same view model the live screen uses; no LLM, no runtime start. Replay modes: full print (plain), step-through (Enter = next event, `q` = exit), markdown export (`ui/render.py`, all cells escaped).
- Legacy v1 records: listed with tag `(formato antiguo)`; replay prints `transcript_md`.
- Resuming an interrupted debate in a new process is NOT supported (the opencode server and its sessions die with the process). The user can re-run.

---

## 4. Phases

Phases are strictly sequential. Each phase ends with: full suite green, `python -m src --help` exit 0, the hub starts (`python main.py` shows a menu and `q` exits), and the existing situation `raceengineersarguments` is still usable through the app. Commit at the end of each work unit only if the human asks; do not commit otherwise.

### Phase 1: Foundation

Goal: safe paths, injectable data root, fake runtime, logging, the confirmed bug fixes; behavior otherwise unchanged (old modules keep working).

Files to create:
- `src/config.py`, `src/logging_setup.py`, `src/errors.py`
- `src/storage/__init__.py`, `src/storage/paths.py`, `src/storage/jsonio.py`
- `src/llm/__init__.py`, `src/llm/port.py`, `src/llm/fake.py`, `src/llm/parsing.py`
- `tests/test_paths.py`, `tests/test_jsonio.py`, `tests/test_parsing.py`, `tests/test_fake_runtime.py`, `tests/test_legacy_fixes.py`, `tests/test_logging.py`, `tests/test_cli_phase1.py`, `tests/test_import_rules.py`
- `tests/fixtures/` with copies (not links) of a v1 `opinions.json`, a v1 debate record, persona files with and without params.

Files to modify:
- `pyproject.toml`: `requires-python = ">=3.11"` (uses `StrEnum`), add `[tool.ruff]` (line-length 100, select E,F,I,B,UP), `[tool.pytest.ini_options]` `addopts = "-q"` and markers; keep deps; dev extra adds `ruff`.
- `requirements.txt`: replace with `-e .` plus a comment, so there is one source of truth.
- `src/__init__.py`: path helpers delegate to `DataLayout(load_config().data_root)` evaluated at call time (keep the names for old modules); add `__version__`.
- `src/opencode_client.py`: import guard `except ImportError`; `send` logs duration; adapter sets `client_timeout=config.llm_timeout_s`; after `start()`, set SDK retries to 0 if `hasattr(self._ai.client, "_max_retries")` (documented, version-pinned workaround) to avoid duplicated prompts; use `llm.parsing` extractors (remove the duplicates); implements `llm.port.LLMRuntime`.
- `src/briefing.py`: remove dead `private_knowledge` read; tolerant load; stop importing a private name.
- `src/cast_generator.py`: tolerant `load_all_personas` (skip + warning list); use `storage.paths.slugify`; `Persona` gets `extra="allow"` in `models.py` so saves keep unknown fields.
- `src/debate.py`: collision-free name, exact-prefix `find_latest_record` (regex `^<slug>_\d{8}T\d{6}`), `render_transcript` tolerant to missing speaker, markdown escaping of table cells.
- `src/main.py`: validate every slug/name argument through `validate_slug`/`slugify` and `safe_join`; `--count` bounded 1..12 (argparse `type` checker); manual persona creation re-asks on invalid numbers instead of defaulting to 5; `cmd_debate` maps only the replay path's errors to the replay message; replay accepts only files under `<data_root>/debates/` or `<data_root>/situations/*/debates/`; reconfigure stdin AND stdout to UTF-8; call `configure_logging`; confirm before overwriting an existing situation.
- `src/hub.py`: `KeyboardInterrupt` returns to the menu (never quits); `count` bounded; only EOF or `q` quits.
- `src/table.py`: a failed session start saves the record as `abortado` before returning 1.
- `tests/conftest.py`: fixtures below.
- `tests/test_models.py`: keep pins; the strict xfail stays until Phase 2 (it is fixed there).

Key APIs:
- `slugify(text) -> str` (NFKD fold, `[^a-z0-9]+` -> `-`, trim, max 64; empty -> raises `InvalidInput`).
- `validate_slug(s) -> str`: regex `^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$`, rejects Windows reserved names (`con`, `prn`, `aux`, `nul`, `com1`-`com9`, `lpt1`-`lpt9`); raises `InvalidInput` with a Spanish message.
- `safe_join(root, *parts) -> Path`: joins, resolves, asserts `is_relative_to(root.resolve())`, else `InvalidInput`.
- `read_json_tolerant(path) -> (data | None, warning | None)`; `write_json_atomic(path, data)`; `append_jsonl(path, obj)` with flush + `os.fsync`.
- `LLMSession.send(text) -> str` (raises `LLMError`), `LLMSession.abort()`, `LLMRuntime.start()/close()/open_session(label)/one_shot(prompt)`, context manager.
- `FakeRuntime(script)`: `script` is either `dict[label, list[str | Exception]]` consumed in order or `Callable[[label, prompt, call_index], str]`; records `calls: list[(label, prompt)]`; `latency: threading.Event | None` to block a call until released (for pause tests); `FakeRuntime.open_session` labels sessions by persona slug; `one_shot` uses label `"one_shot"`.

conftest fixtures:
- `data_root(tmp_path, monkeypatch)`: sets `ARGSIM_HOME`, creates `cast/`, `situations/`, `debates/`.
- `fake_runtime`: factory for `FakeRuntime`.
- `no_network` (autouse): monkeypatches `socket.socket.connect` to raise unless the address is a local test server, and replaces `opencode.Opencode` (if importable) with a stub that raises `AssertionError("network in tests")`.
- `persona_payload` (exists).

Acceptance criteria:
- [ ] `validate_slug` rejects `..`, `a/b`, `a\b`, `C:x`, `/abs`, `con`, empty, 65+ chars; accepts `elena-marchetti`.
- [ ] `situation show --name ../../etc`, `situation init --name ..\x`, `cast edit --slug ../x`, `briefing build --agents ../x`, `situation private edit --agent ../x` each exit 1 with a Spanish message and create/read nothing outside the data root.
- [ ] `debate --situation s --replay C:\Windows\win.ini` exits 1 without reading the file.
- [ ] `find_latest_record("a")` with `a_20260101T000000Z.json` and `a_b_20260102T000000Z.json` returns the `a_` file.
- [ ] Two saves in the same second produce two files that both load.
- [ ] `render_transcript` with a turn speaker missing from personas returns text; a vote note `a | b\nc` renders as one table row with escaped content.
- [ ] A corrupt `cast/x.json` is skipped with a warning; other personas load; same for a corrupt `opinions.json` (clear error, no traceback) and a corrupt record (skipped in listing).
- [ ] `cast generate --count 0` and `--count 99` exit 2 (argparse) with a Spanish message; hub re-asks.
- [ ] Loading and re-saving each of the 4 real persona files (copied into the tmp data root) keeps `assertiveness`, `verbosity`, `emotionality`, `argument_style` byte-equivalent as JSON values.
- [ ] Manual persona creation with `persuasibilidad=abc` re-asks; it never silently becomes 5.
- [ ] Ctrl+C (`KeyboardInterrupt` from patched input) in the hub returns to the menu; EOF quits.
- [ ] A non-`ImportError` raised while importing `opencode` propagates; an `ImportError` gives the friendly Spanish message at `start()`.
- [ ] `configure_logging` writes `<data_root>/logs/argsim.log`; no log line goes to stdout; the opencode adapter logs each call with duration at DEBUG and failures at WARNING.
- [ ] `tests/test_import_rules.py`: only `src/opencode_client.py` (later `src/llm/opencode_adapter.py`) imports `opencode`; `src/llm/fake.py` imports nothing from `opencode`.
- [ ] Suite green; the 61 existing tests still pass (one strict xfail remains).
- [ ] `ruff check src tests` passes or the remaining findings are listed in the phase report (do not reformat unrelated code).

Tests to write: the files listed above; every bug in 0.2 gets one test that fails before the fix.

Risks:
- `src/__init__.py` constants are imported by name in several modules (`from . import CAST_DIR`); changing them to call-time functions touches every import site. Do it mechanically and run the suite after each module.
- Setting the SDK's private `_max_retries` can break on an SDK upgrade: guard with `hasattr`, log at INFO when applied, pin `opencode-py<0.9` in `pyproject.toml`.
- `requires-python` bump to 3.11 excludes 3.10 users (none known; the venv is 3.13).

### Phase 2: Data model, storage, services

Goal: new domain models, stores, migration, persona params with review, situation snapshot via runs, overrides, briefing review, re-run preparation. The old hub keeps working, now calling services. The old `table.py` debate reads briefings through a compatibility adapter until Phase 3.

Files to create:
- `src/domain/{__init__,stance,persona,situation,briefing,debate,events,legacy}.py`
- `src/storage/{personas,situations,runs,debates,migration}.py`
- `src/llm/prompts.py` (briefing and persona-proposal prompts move here; debate prompts added in Phase 3)
- `src/services/{__init__,situations,cast,overrides,briefing,workspace}.py`
- `tests/test_domain_persona.py`, `tests/test_domain_models.py`, `tests/test_store_personas.py`, `tests/test_store_situations.py`, `tests/test_store_runs.py`, `tests/test_migration.py`, `tests/test_service_cast.py`, `tests/test_service_overrides.py`, `tests/test_service_briefing.py`, `tests/test_service_workspace.py`, `tests/test_service_rerun.py`

Files to modify:
- `src/models.py`: becomes a re-export shim of `domain` names used by old code (`Persona`, `Stance`, `Turn`, `Vote`, `DebateRecord` legacy, `AgentBriefing` legacy); deleted at the end of the phase if no importer remains, otherwise kept until Phase 3.
- `src/main.py`, `src/hub.py`: handlers call services; new CLI subcommands: `situation status`, `cast propose`, `cast review`, `override set|clear|show`, `briefing review`, `briefing accept`, `migrate [--dry-run]`.
- `src/table.py`: `load_state` builds its state from `services.briefing` (current run) instead of `opinions.json`; refuses to start if any briefing is `failed`.
- Remove `src/cast_generator.py` and `src/briefing.py` once callers moved.
- `tests/test_models.py`: replace the pinned silent clamp and the strict xfail with assertions on `check_persona` issues (the xfail must disappear in this phase).

Service behavior:
- `services.situations.create(title, agents, brief=None)`: slug from title (shown to the user), `Conflict` if it exists unless `overwrite=True`; writes `situation.json` immediately; `set_brief`, `set_private(agent, text)` write as they go (save-as-you-go for Ctrl+C).
- `add_agent/remove_agent`: allowed freely while `current_run_id is None`; after a run exists they change `situation.agents` and the workspace marks Briefing as pending "el reparto cambió; re-ejecuta" (a re-run is needed).
- `services.cast.generate(count, runtime, progress)` -> saves personas with `params_reviewed=False`, returns `PersonaCheck` list; slug collisions with existing files get `-2`, `-3` (never overwrite).
- `services.cast.propose_from_description(description, runtime) -> PersonaCheck`: one LLM call; prompt asks for every field including the 5 params and `argument_style` from the enum; result NOT saved.
- `services.cast.save_reviewed(persona_dict, overwrite: bool) -> Persona`: runs `check_persona`; any issue -> `InvalidInput` listing issues (UI shows them and re-asks); existing slug without `overwrite` -> `Conflict`.
- `services.cast.list()` -> personas with flags: `params_reviewed`, issues count, used by situations.
- `services.overrides.set_override(situation, agent, stance=None, confidence=None, opinion=None)`: validates agent in `situation.agents`, stance in vocabulary, confidence 0..100; `clear_override(situation, agent, field=None)`.
- `services.briefing.build_briefings(situation, runtime, progress, agents=None)`:
  - If no current run, or `new_run=True`: create run `rNNN`, snapshot each agent's current global persona into `runs/<id>/personas/` (refuse if a persona is missing: workspace shows Cast blocked).
  - For each agent: if override fixes all of stance, confidence and opinion -> no LLM call, sources all `override`. Otherwise one LLM call whose prompt lists the fixed fields as "FIJADO por el usuario, no lo cambies" and asks only for the missing ones; after parsing, code overwrites fixed fields with the override values (guarantee), sources set per field.
  - Failure -> `Briefing(status="failed", error=...)`; no fake stance. Progress callback `(i, n, agent, phase)`.
  - Writes `briefings.json` after EACH agent (save as you go). `reviewed=False` for all.
- `review_update(situation, agent, opinion=None, stance=None, confidence=None)`: sets values, `sources[field]="edited"`, `reviewed=True`, `edited_at`. `accept(situation, agent)` sets `reviewed=True` without changes. `regenerate_agent(situation, agent)` reruns one agent inside the same run using the run snapshot.
- `services.debates.prepare_rerun(situation)` (implemented here, used by Phase 3/4): creates a new run from current personas, keeps brief/private/overrides, rebuilds briefings (all `reviewed=False`); old runs and debates untouched.
- `services.workspace.workspace_status(slug) -> WorkspaceStatus`:
  - `steps: list[StepStatus(key, label_es, state: "hecho"|"pendiente"|"bloqueado", reason_es, details)]` for `situacion`, `cast`, `briefing`, `debate`, `resultado`.
  - Rules: Situación hecho = brief non-empty AND >= 2 agents AND each agent has a non-empty private file (empty private -> pendiente with the agent list). Cast hecho = every agent has a loadable persona; bloqueado if Situación has no agents; warning detail if any persona is `params_reviewed=False` or changed since the run snapshot (hash differs: "cambió desde la instantánea; re-ejecuta para aplicarlo"). Briefing hecho = current run exists, every agent ok, every agent reviewed; pendiente with "N sin revisar" or "N fallidos"; bloqueado if Cast not hecho. Debate hecho = a debate of the current run with status `completed` or `closed`; bloqueado if any briefing failed or missing. Resultado hecho = that debate has an outcome label.
  - `next_action: Action(key, label_es, command_hint)`: the first non-hecho step's primary action (e.g. "Escribir el conocimiento privado de pepe", "Revisar 2 briefings", "Iniciar el debate", "Ver el resultado"). When all hecho: "Re-ejecutar con los personajes actuales" if a snapshot is stale, else "Ver el resultado".
- `storage.migration.migrate_legacy(layout, dry_run)`: idempotent, additive only.
  - For each `situations/<slug>/` without `situation.json`: create it (agents = union of `private/*.md` stems and `opinions.json` slugs, ordered), and if `opinions.json` exists create run `r000-legacy` with `personas/` from the personas embedded in `opinions.json` (they lack params -> defaults, `params_reviewed=False`, marked `migrated_from="opinions.json"`) and `briefings.json` with sources `llm`, `reviewed=False`, status `failed` for entries whose opinion starts with `[briefing failed:`.
  - Never deletes or rewrites `opinions.json`, `brief.md`, `private/`, or `debates/*.json`.
  - Runs automatically (non-dry) at app start when an unmigrated situation is found, after printing what it will do; logs every file written.
  - A situation slug that fails `validate_slug` is skipped with a warning (not renamed).

Acceptance criteria:
- [ ] `check_persona` on each real persona file: zero issues, `params_reviewed=True`, values preserved.
- [ ] A persona without the 5 params loads with 5/5/5/5/`logical`, `defaulted_fields` lists them, `params_reviewed=False`, and `cast list` shows "sin revisar".
- [ ] `persuasibility: 99`, `verbosity: -1`, `assertiveness: "alto"`, `argument_style: "poetic"` each give a `PersonaIssue` with a Spanish message; runtime values are clamped/defaulted; nothing is written back to disk by loading.
- [ ] `save_reviewed` with any issue raises `InvalidInput`; with none, writes the file with `params_reviewed: true` and keeps unknown extra fields.
- [ ] `propose_from_description` with a fake reply returns a complete draft; a fake reply with `persuasibility: 15` returns an issue, not a silent clamp.
- [ ] Override with all three fields fixed -> fake runtime records zero calls for that agent; with only stance fixed -> the prompt contains the fixed stance marked as fixed, and the stored briefing keeps the override stance even when the fake LLM returns a different one.
- [ ] Override for an agent not in the situation -> `InvalidInput`.
- [ ] Briefing failure -> `status="failed"`, no stance; workspace shows Briefing pendiente "1 fallido" and Debate bloqueado.
- [ ] `briefings.json` exists after the first agent of a 3-agent build even if the second call raises `KeyboardInterrupt`.
- [ ] Editing `cast/alvaro.json` after a run leaves `runs/r001/personas/alvaro.json` byte-identical; workspace shows the stale-snapshot note.
- [ ] `prepare_rerun` creates `r002` with current personas, all briefings rebuilt, `overrides.json`, `brief.md`, `private/` unchanged, `r001` untouched.
- [ ] `workspace_status` table-driven test covers: empty situation, brief only, brief + partial private, all private but missing persona, cast ok no run, run with failed briefing, run unreviewed, reviewed, debate completed with outcome; each has the expected states and exactly one next action.
- [ ] Migration on a copy of `situations/raceengineersarguments` creates `situation.json` and `runs/r000-legacy/`, leaves all original files byte-identical, and a second run is a no-op.
- [ ] Old hub options still work end to end with the fake runtime (`python main.py` path tested through `services` with patched input).
- [ ] The strict xfail in `tests/test_models.py` is gone and replaced by passing tests.

Risks:
- The legacy `opinions.json` personas lack the new params while `cast/` has them: migration must use the embedded (historical) persona for the legacy snapshot, not the current file. Document in the migration report.
- Keeping the old `table.py` working on new storage is throwaway code; keep the adapter small (one function) and delete it in Phase 3.
- `StrEnum` and `Literal` stances: keep the on-disk token `abstencion` (no accent) for compatibility; display with `display_stance`.

### Phase 3: Debate engine

Goal: the new engine with private pair discussions, enforcement, events, voting, persistence and replay, run through the existing app with a plain renderer. The old `debate.py`/`table.py` are removed.

Files to create:
- `src/engine/{__init__,protocol,enforcement,pairing,voting,engine,runner,commands,replay}.py`
- `src/llm/opencode_adapter.py` (moved from `opencode_client.py`, implements `LLMRuntime`/`LLMSession`, `abort()` via `Session.abort()`)
- `src/services/debates.py` (`prepare_debate`, `start_debate`, `rerun`, `list_debates`, `load_for_replay`)
- `src/ui/plain.py` (plain renderer + plain command loop)
- `tests/test_protocol.py`, `tests/test_enforcement.py`, `tests/test_pairing.py`, `tests/test_voting.py`, `tests/test_engine_schedule.py`, `tests/test_engine_prompts.py`, `tests/test_engine_events.py`, `tests/test_runner.py`, `tests/test_debate_store.py`, `tests/test_replay.py`, `tests/test_service_debates.py`

Files to modify:
- `src/llm/prompts.py`: add priming, discussion-turn, plenary, ask, vote, corrective templates and builder functions (section 3.4).
- `src/storage/debates.py`: full record/events/llm-log store.
- `src/main.py`: `debate` subcommand becomes `debate run --situation S [--min-turns N] [--max-rounds N] [--plenary] [--parallel N] [--model M] [--fake]`, `debate rerun --situation S`, `debate list [--situation S]`, `debate replay <debate-id | legacy file name> [--step] [--export md]`. Keep `--replay` as a deprecated alias that maps to `debate replay`.
- `src/hub.py`: option "Debate" calls `services.debates.start_debate` with `ui.plain`.
- Delete `src/debate.py`, `src/table.py`, `src/opencode_client.py`; delete `src/models.py` shim if unused.

Plain command loop (Phase 3 UI, kept as `--plain` later): the runner prints events through `PlainRenderer` while running; Ctrl+C sends `pause` and, once `paused`, opens `input()` prompt `debate (ronda r, en pausa)> ` accepting `resume`, `step`, `more <n-pair> [n]`, `fact <texto>`, `ask <slug> <texto>`, `status`, `help`, `vote`, `close`, `q`. Ctrl+C at the paused prompt asks "¿Salir del debate? Se guardará como interrumpido (s/N)". Non-interactive (`--no-input` or stdin not a TTY): runs to the end automatically.

Acceptance criteria:
- [ ] Pairing: stances {F80, C70, F60, C90} -> pairs are cross-stance; 5 agents -> one waiter, never the same waiter in two consecutive rounds over 6 rounds; repeat penalty avoids rematches when an alternative exists; same input -> same output (determinism).
- [ ] Scheduling (fake runtime, `max_parallel_pairs=1`): 4 agents, min 5 -> each discussion has exactly 10 turns per round; `max_rounds=3` -> 60 discussion turns + 4 priming + 4 vote calls; total fake calls asserted.
- [ ] Early end: A `wants_to_end=true`, B `true` at turns 3 and 4 -> discussion ends with `agreement` before 10 turns; A true, B false, A true -> not ended; a failed turn in between resets nothing but is not counted.
- [ ] `more P1 2` on a running discussion -> 2 extra turns per agent; on an ended discussion of the current round -> reopened.
- [ ] Persuasibility: p=2 (cap 12), previous `en contra 80`, model says `a favor 90` -> effective `en contra 68`, `capped=True`, events `confidence_capped` and no `stance_changed` stance flip; p=10 allows a flip from `en contra 20` to `a favor 20`.
- [ ] Verbosity: v=0 (300 chars), first reply 800 chars -> one corrective call; second reply 500 chars -> truncated at a sentence end with `[…]`, `truncated=True`, event emitted.
- [ ] Red line: `red_line: {"index": 2, ...}` -> `red_line_flagged` with the persona's 2nd red line text; invalid index -> `protocol_warning` + flag with index 0.
- [ ] Prompt content (assert on recorded fake prompts): priming contains persona, numbered red lines, the 5 params, briefing, private text, brief, full protocol; later turn prompts do NOT contain the full protocol, DO contain the partner's latest argument, the effective stance/confidence, and contain each fact exactly once per agent; an agent never receives text from a discussion it is not in; an agent's prompt never contains another agent's private text or opinion.
- [ ] Facts reach the waiting agent at its next prompt and every agent's vote prompt if not yet delivered.
- [ ] `ask pepe <q>` while paused: one call on pepe's session, `question_asked`/`question_answered` events, the partner's next prompt does not contain the question.
- [ ] Voting table from 3.9 passes; a fake vote that raises twice -> `sin respuesta`; `close` -> `cerrado` and zero vote calls.
- [ ] Plenary on: one plenary turn per agent before the vote, each plenary prompt includes earlier plenary messages; off (default): none.
- [ ] Runner: with a blocking fake call, `pause` emits `pause_requested` immediately and `paused` only after the call is released; `step` while paused runs exactly one turn; `resume` continues; `q` calls `abort()` on the in-flight fake session and saves `interrupted`.
- [ ] Persistence: after every `turn_finished` the record on disk loads and contains that turn; killing the worker with an exception saves status `interrupted`/`failed`; events file has strictly increasing `seq`.
- [ ] Exact replay: rendering a finished debate from `events.jsonl` twice gives identical text, equal to the text rendered from the record lists; replay creates no runtime (assert fake not constructed / `Opencode` stub not called); replay works after deleting `cast/` and the situation's `private/`.
- [ ] Legacy v1 record in `debates/` is listed and replays its `transcript_md`.
- [ ] Re-run: `debate rerun` produces a new debate under a new run id; the old debate file is byte-identical afterwards.
- [ ] `debate run --fake` works end to end from the CLI with a canned fake script (dev aid) and writes a completed record.
- [ ] Old modules `debate.py`, `table.py`, `opencode_client.py` are gone; `rg "opencode_client|from .table|from .debate import" src` finds nothing.

Risks:
- Thread-safety of the opencode server under parallel prompts is unverified: default `max_parallel_pairs=1`; parallel mode is opt-in and documented as experimental.
- A 300 s timeout per call still blocks `pause` for up to that long: the UI must show "esperando a que terminen los turnos en curso" with elapsed time; `q` uses `abort()`.
- Prompt quality is untestable offline: tests assert prompt structure only. A manual real-model smoke run (`debate run` on `raceengineersarguments`, min-turns 2, max-rounds 1) is a required step of the phase report, not a test.
- Session history grows with min 5 turns x rounds: estimate tokens in the phase report from `llm.jsonl` of the smoke run.

### Phase 4: TUI and CLI

Goal: the workspace-first TUI with rich + prompt_toolkit, editor input, progress, debate screen, replay screen, tools submenu; argparse CLI cleaned up and thin.

Files to create:
- `src/ui/{cli,console,input,progress,render}.py`, `src/ui/tui/{__init__,hub,workspace,cast_screen,briefing_review,debate_screen,replay_screen}.py`
- `tests/test_ui_input.py`, `tests/test_ui_progress.py`, `tests/test_ui_render.py`, `tests/test_tui_workspace.py`, `tests/test_tui_cast.py`, `tests/test_tui_briefing_review.py`, `tests/test_tui_debate_screen.py`, `tests/test_cli.py`, `tests/test_hub_navigation.py`

Files to modify:
- `pyproject.toml`: add `rich>=13.7,<15`, `prompt_toolkit>=3.0.43,<4`.
- `src/main.py`: 3-line shim to `ui.cli.main`. `main.py`, `src/__main__.py` point to `ui.cli.main`.
- Delete `src/hub.py`, `src/ui.py`.
- `README.md`: install, first run, the 5 steps, CLI reference, env vars, data layout, where debates are saved, `--plain`.

Hub navigation (Spanish labels):
1. Start screen: list of situations with a one-line status (`3/5 pasos`), plus `n) Nueva situación`, `t) Herramientas`, `h) Ayuda`, `q) Salir`. Enter on a situation opens its workspace.
2. Workspace screen (the core of R-UX-1): header with the situation title; checklist of the 5 steps with symbols (`✔ hecho`, `… pendiente`, `✖ bloqueado`) and the reason; a highlighted line `Siguiente paso sugerido: <label>` bound to Enter; numbered keys `1`-`5` open each step; `r) Re-ejecutar`, `t) Herramientas`, `b) Volver`.
3. Step 1 Situación: edit brief (editor), manage agents (pick existing personas with the reuse picker: multi-select list with name, archetype, "sin revisar" tag; or type a new slug), edit private text per agent (editor).
4. Step 2 Cast: for this situation's agents, show persona status; actions `g) Generar con IA`, `c) Crear desde una descripción`, `e) Editar campo a campo`, `v) Revisar parámetros`. The review screen shows a table of all fields with issues in yellow; edits are per field; save asks confirmation and refuses while issues remain.
5. Step 3 Briefing: `o) Fijar opiniones (overrides)` before building; `b) Generar briefings` (progress `[2/4] Álvaro está pensando... 00:42`); `r) Revisar` loops agents: show opinion/stance/confidence/sources; `a) Aceptar`, `e) Editar opinión` (editor), `p) Cambiar postura`, `c) Cambiar confianza`, `g) Regenerar este agente`, `s) Siguiente`.
6. Step 4 Debate: settings form (min turns, max rounds, plenary, parallel) with defaults from `situation.debate_defaults`; confirmation if briefings are unreviewed; opens the debate screen.
7. Step 5 Resultado: outcome label, vote table, weighted tally, red-line flags, list of debates of this situation (all runs), `v) Ver repetición`, `x) Exportar markdown`.
8. Tools submenu: list/edit global personas, list all situations, list all debates (including legacy), replay any debate, migrate, settings (model, editor), open data folder path.

Debate screen (`ui/tui/debate_screen.py`):
- `rich.live.Live` region (refreshed at 4 Hz from a renderer thread that drains `runner.events`): header `Ronda r/max · estado (en marcha|en pausa|votando) · esperando: <agent>`; table one row per discussion: `#`, `Agentes`, `Turnos (a/b de m)`, `Estado`, `Último movimiento` (e.g. `Pepe: en contra 70→64 (limitado)`), flags (`⚑ línea roja`, `↯ quiere terminar`); below, the last 12 log lines (wrapped).
- `prompt_toolkit.PromptSession` with `patch_stdout()` in the main thread; prompt text `ronda 2 · en marcha> `; `WordCompleter` over commands, agent slugs and pair numbers; history in memory.
- Commands: `pause`, `resume`, `step`, `more <n> [k]`, `fact` (no text -> editor), `ask <slug> [texto]` (no text -> editor), `status` (full state table), `help`, `vote`, `close` (confirm), `q` (confirm), `log` (pager over the full event log).
- Ctrl+C: running -> `pause`; paused -> confirm leaving (saves `interrupted`) -> back to the workspace. Never loses data (the record is already on disk).
- `--plain` or no TTY -> `ui/plain.py`.

Input (`ui/input.py`):
- `ask_multiline(title_es, initial="")`: if an editor is available, write `initial` + a Spanish comment header (lines starting with `#` removed on read) to a temp file in `<data_root>/tmp/`, run the editor blocking (`subprocess.run([editor, path])`; on Windows `notepad` blocks), read back UTF-8. Empty result -> returns `None` (cancel). Fallback when no editor or `ARGSIM_EDITOR=none`: EOF block mode where the terminator is a line with only `.fin` (not `EOF`, so a pasted "EOF" line is safe) or Ctrl+Z/Ctrl+D; `Ctrl+C` -> `Cancelled`.
- `confirm(question_es, default=False)`, `choose(title_es, options, allow_back=True)` (number or name, `b` back), `ask_int(label, lo, hi, default)` re-asks on invalid input with a Spanish warning.
- `Cancelled` and `Back` exceptions are caught by each screen and mean "up one level".

Progress (`ui/progress.py`): `with llm_status("[2/4] Álvaro está pensando"):` shows a rich spinner and `mm:ss` elapsed; plain mode prints start and end lines with duration. Services accept a `progress` callback; the UI adapts it.

CLI (`ui/cli.py`), Spanish help, all commands thin over services:
`situation new|list|show|status|edit-brief|edit-private|add-agent|remove-agent`, `cast list|show|generate|propose|create|edit|review`, `override show|set|clear`, `briefing build|show|review|accept`, `debate run|rerun|list|replay|export`, `migrate`, global `--data-root`, `--model`, `--log-level`, `--plain`. Exit codes: 0 ok, 1 handled error (Spanish message to stderr), 2 usage, 130 interrupted.

Acceptance criteria:
- [ ] With no args, `python main.py` opens the start screen; selecting a situation shows the 5-step checklist with exactly one suggested next action and pressing Enter runs it (tested by driving screens with a fake input provider and asserting service calls).
- [ ] Tools are reachable only from `t) Herramientas`, not from the pipeline steps.
- [ ] Every overwrite path (new situation with existing slug, save persona over existing, replace brief/private, re-run) asks `confirm` and does nothing on "no".
- [ ] `KeyboardInterrupt` at any prompt goes up one level; at the start screen it asks to quit; brief/private/persona text already confirmed is on disk (test: interrupt in the middle of situation creation, then reopen the workspace and see the saved parts).
- [ ] `ask_multiline` with a fake editor script (a Python file set as `ARGSIM_EDITOR` that writes known text) returns that text; with `ARGSIM_EDITOR=none` the `.fin` fallback works and a pasted line `EOF` is kept as content.
- [ ] Progress line renders `[2/4] ... 00:42` with a patched clock.
- [ ] Debate screen: driving the screen with a scripted command sequence and the fake runtime produces the expected runner commands; the panel renders one row per discussion with turn counts and last movement (golden text via `Console(record=True, width=100)`).
- [ ] Wording audit test (grep over `src/ui` and `src/llm/prompts.py`): no English UI tags (`[ready]`, `[saved]`, `[replay]`, `[interrupt]`, `[usage]`); errors are prefixed `Error:`; "moderador" is used and "orquestador" never appears; "cast" is used consistently (never "reparto" in labels).
- [ ] Accented names align in rich tables (`Álvaro` column width test).
- [ ] CLI: every subcommand has a test with the fake runtime or pure storage; `--help` of each exits 0.
- [ ] `--plain` mode works with no TTY (subprocess test with stdin closed runs a fake debate to completion).
- [ ] `src/hub.py` and `src/ui.py` are deleted; `src/main.py` is a shim; `rg "^\s*(print|input)\(" src --glob '!src/ui/**'` finds nothing.
- [ ] README describes the 5 steps and every documented command was run once in the phase report.

Risks:
- `prompt_toolkit` + `rich.Live` on Windows terminals: use `patch_stdout(raw=True)` and keep the Live region small; fall back to `--plain` automatically if `prompt_toolkit` raises `NoConsoleScreenBufferError` (happens in some Windows hosts, including non-console runners).
- Editor detection on Windows: `notepad` blocks until closed only when launched directly (not via `start`); test with `subprocess.run` and document VS Code needs `code --wait`.
- Installing `rich` and `prompt_toolkit` needs network once; if unavailable, Phase 4 stops and reports (do not vendor them).
- TUI tests are brittle if they assert full screens: assert service calls and key text fragments, plus a few golden renders with fixed width.

### Phases 5-9: order and dependencies

Phases 5-9 are planned future work. They follow the rules at the start of section 4: one phase at a time, and each phase ends green and runnable. The order below is the priority order.

- Phase 6 adds the relations of an agent to its prompt context. The Phase 5 interview must also use them. Phase 5 therefore builds `InterviewContext` and `build_interview_priming_prompt` with a slot for relations, and Phase 6 fills that slot. The Phase 6 test checklist has an item for this.
- Phase 7 copies `relations.json` when it duplicates a situation. Phase 7 must therefore run after Phase 6.
- Phase 8 shows relation differences when the records contain relations (Phase 6). Phase 8 works without relations.
- Phase 9 uses the same "create a situation" path (`services.situations.create`) as Phase 7. It has no other dependency on Phases 5-8.

### Phase 5: Persona test interview

Goal: before a debate, the user asks a persona 1-3 questions in a throwaway LLM session. The user reads each answer next to the persona parameters and red lines. Then the user changes fields in the same screen and asks again.

Binding requirements:
R-INT-1 An interview has 1 to 3 questions. One interview uses one new LLM session. The service closes the session after the last answer and never uses it again.
R-INT-2 An interview is not a debate. It never creates a `DebateRecord`, a run, a briefing, an event or an `llm.jsonl` entry. `list_debates` and `workspace_status` never show it, and it counts toward nothing.
R-INT-3 The interview uses the persona draft that the user edits now, saved or not. It never writes `cast/<slug>.json`. Only `services.cast.save_reviewed` saves a persona.
R-INT-4 The situation context is optional and off by default. When it is on, the persona gets the brief, its own private text and its own briefing of the current run. It never gets the private text, the briefing or the opinion of a different agent.
R-INT-5 For each answer the UI shows the text, the length against `max_argument_chars(verbosity)` and the self-reported red line. It also shows the five parameters and the numbered red lines of the draft. Code does not judge the answer: no LLM judge, no text heuristics.
R-INT-6 After the answers, the user can edit a field and ask again, with the same questions or new ones. Each new attempt uses a new session.
R-INT-7 The service does not save a transcript. The user can save a short log on request (decision A15).

Data model and storage:
- New `src/domain/interview.py` (pydantic, `extra="allow"` on the persisted model):
  - `InterviewContext`: `situation_slug: str | None`, `brief: str`, `private: str`, `briefing_opinion: str | None`, `briefing_stance: str | None`, `briefing_confidence: int | None`, `relations: list` (empty until Phase 6).
  - `InterviewAnswer`: `question`, `answer`, `length: int`, `max_chars: int`, `red_line: RedLineFlag | None`, `status: Literal["ok","failed"]`, `error: str = ""`.
  - `InterviewLog`: `schema_version=1`, `interview_id`, `persona_slug`, `created_at`, `model`, `demo: bool`, `persona: Persona` (copy of the draft), `context_used: bool`, `situation_slug: str | None`, `answers: list[InterviewAnswer]`.
- New path, only for a saved log: `<data_root>/interviews/<persona-slug>/<interview-id>.json`. `interview-id` uses the debate-id format (section 2.3).
- `storage/paths.py`: add `DataLayout.interviews_dir` and `DataLayout.interview_file(persona, interview_id)`. They use `validate_slug`, `validate_debate_id` and `safe_join`.
- New `src/storage/interviews.py`: `InterviewStore.save(log)` (`write_json_atomic`, same collision rule as `DebateStore.new_debate_id`), `list_logs(persona_slug)`, `load(persona_slug, interview_id)`.
- Migration: none. No existing file changes. A data root without `interviews/` works. `.gitignore` adds `interviews/`.
- Back-compat: `PersonaStore.load_all` reads only `cast/*.json`. The `interviews/` folder is outside `cast/`, so the persona list does not change.

Services (`src/services/interview.py`):
- `build_context(situation_slug, agent, layout=None) -> InterviewContext`: reads the brief, the private text of `agent` and the briefing of `agent` in the current run. A briefing with `status="failed"` is omitted. It never invents a stance. An agent that is not in the situation gives `InvalidInput`.
- `run_interview(draft: dict, questions: list[str], runtime, context=None, limits: DebateConfig | None = None, progress=None) -> list[InterviewAnswer]`:
  - `check_persona(draft)` gives the runtime-safe persona. Issues do not stop the interview. The UI shows them.
  - 0 questions, more than 3 questions or an empty question give `InvalidInput` before any LLM call.
  - It opens `runtime.open_session(f"interview-{slug}")`, sends the priming prompt, then one prompt for each question.
  - It parses each reply with `llm.parsing.extract_json_object`. An invalid reply gets one corrective message (`prompts.CORRECTIVE_INTERVIEW`). A second invalid reply gives `status="failed"`. The service never invents an answer.
  - Limits come from `limits`: the situation `debate_defaults` when the context is on, else `DebateConfig()`.
  - Progress uses `services._common.notify` with phase labels, as `build_briefings` does.
- `save_log(draft, answers, context, model, layout=None) -> Path`: only when the user asks.
- Move the red-line index check out of `DebateEngine._red_line_flags` into a pure function `engine.protocol.red_line_flag(persona, raw) -> tuple[RedLineFlag | None, str | None]`. The engine and the interview both use it. The engine behavior does not change.

Engine and LLM prompt changes (`src/llm/prompts.py`):
- Extract `_persona_block(persona)` from `build_priming_prompt`. The output of `build_priming_prompt` must stay byte-identical (golden test).
- New constants `INTERVIEW_HEADER = "=== ENTREVISTA DE PRUEBA ==="`, `INTERVIEW_QUESTION_HEADER = "El entrevistador te pregunta:"` and `INTERVIEW_PROTOCOL`.
- `INTERVIEW_PROTOCOL` asks for `{"answer": "texto", "red_line": null}`. `red_line` has the same shape as in `TURN_PROTOCOL`.
- `build_interview_priming_prompt(persona, max_chars, context=None)`: `_persona_block`, `describe_parameters`, the numbered red lines, and the context in `wrap_untrusted` blocks when it is given. The prompt states: "Esto es una entrevista de prueba, no un debate. Responde siempre en tu personaje."
- `build_interview_question_prompt(question)`: the question in `wrap_untrusted("PREGUNTA", ...)` plus a one-line protocol reminder.
- `llm/fake.py`: `DemoScript` recognizes `INTERVIEW_HEADER` and `INTERVIEW_QUESTION_HEADER` and returns a canned answer with `"red_line": null`.

TUI changes:
- New `src/ui/tui/interview_screen.py`: `interview_screen(ctx, draft, situation_slug=None) -> dict`. It returns the draft, possibly edited, and never saves it.
- Step 2 Elenco (`cast_screen`): new option `("entrevistar", "i) Entrevistar a un personaje (prueba, no se guarda)")`. The user picks an agent of the situation. Then `confirm("¿Darle el contexto de la situación (brief, su texto privado y su briefing)?", default=False)`.
- Persona editor (`review_persona`): add the command `entrevista` to the field prompt and its completions. New prompt text: "Campo a editar (su nombre), 'entrevista' para probarlo, 'ok' para guardar, 'q' para cancelar". From "Herramientas > Editar un personaje" there is no situation, so the screen does not offer the context.
- Screen flow:
  - Banner: "Entrevista de prueba: no cuenta como debate y no se guarda salvo que lo pidas."
  - Questions: `ask_line("Pregunta 1 de 3 (Enter vacío = terminar)")`, at least 1 and at most 3.
  - Progress: `[1/3] Pepe está respondiendo... 00:12`.
  - Each answer is a panel in the agent style (`agent_style`) with the line `Longitud: 420 / 900 caracteres`. A self-reported red line shows `⚑ línea roja 2: <texto>`.
  - Below the answers: a table of the five parameters and the numbered red lines of the draft.
  - Menu: `e) Editar un campo · r) Repetir las mismas preguntas · n) Nuevas preguntas · g) Guardar registro · b) Volver`.
- `e` uses the same field edit as `review_persona`. Extract `_edit_one_field(ctx, draft, name)` from `review_persona` for this.
- From the Elenco step, `b` with a changed draft asks "Has cambiado el personaje. ¿Revisarlo y guardarlo ahora?". "Sí" opens `review_persona(draft, existing=True)`.
- Ctrl+C in the interview goes up one level and saves nothing.
- The workspace checklist does not change (R-INT-2).

CLI:
- `cast interview --slug S [--situation SIT] [--question TEXTO]... [--save-log]`. `--question` can occur 1-3 times. Without `--question` the command asks interactively. The global `--fake` flag works as for `debate run`.

Test checklist (fake runtime only, no network):
- [ ] `run_interview` with 2 questions: the fake runtime records exactly 3 calls on one session with label `interview-<slug>` (priming plus 2 questions).
- [ ] 0 questions, 4 questions and an empty question each give `InvalidInput`, and the fake runtime records zero calls.
- [ ] The priming prompt contains the name, the numbered red lines and the five parameters in words and numbers. Without context it contains no brief and no private text.
- [ ] With context (2-agent fixture): the prompt contains the brief, the own private text and the own briefing opinion, each in delimiters. It does not contain the private text or the opinion of the other agent.
- [ ] A failed briefing: the context has no briefing and no stance.
- [ ] A reply with `red_line` index 2 gives the text of the second red line. An invalid index gives a warning and index 0, the same as in the engine.
- [ ] Two invalid replies: one corrective call, then `status="failed"` and an empty answer.
- [ ] After an interview, `situations/`, `cast/` and `debates/` are byte-identical, and `list_debates` and `workspace_status` give the same result as before.
- [ ] `save_log` writes `interviews/<slug>/<id>.json`. The file loads, and an unknown extra field survives load and save. A slug `../x` gives `InvalidInput`.
- [ ] An unsaved draft edit (persuasibility 2) is in the next priming prompt, and `cast/<slug>.json` stays byte-identical.
- [ ] `build_priming_prompt` output is byte-identical before and after the `_persona_block` extraction.
- [ ] Engine red-line tests from Phase 3 still pass after the move to `engine.protocol.red_line_flag`.
- [ ] TUI: option `i` in the Elenco step and the command `entrevista` in `review_persona` run with scripted input. Ctrl+C goes up one level and writes nothing.
- [ ] `DemoScript` answers the interview prompts. `cast interview` with `--fake` exits 0. `cast interview --help` exits 0.
- [ ] `tests/test_import_rules.py` still passes.

Exit criteria: the section 4 phase rules pass. An interview with the demo runtime runs from the Elenco step and from the persona editor. No file changes unless the user selects `g`.

### Phase 6: Relationships between personas, per situation

Goal: optional directed relations between the agents of a situation, for example "A desconfía de B", "B es jefe de A" or "aliados". They are stored per situation, snapshotted per run, and sent only to the agent that holds them, about a partner that it meets.

Binding requirements:
R-REL-1 A relation is directed: `source` holds it about `target`. Both are agents of the situation, and `source` is not `target`. There is at most one relation for each (`source`, `target`) pair.
R-REL-2 Relations are optional. A situation without `relations.json` behaves as today, and its prompts stay byte-identical.
R-REL-3 The user sets, edits and clears relations per situation. An LLM proposal fills only pairs without a user relation and never changes a user relation (the rule of R-SIT-2).
R-REL-4 Each new run takes a snapshot of the active relations. A debate uses the run snapshot. A later edit never changes an old run, debate or replay.
R-REL-5 A relation goes only into the prompts of its holder, and only about a partner that the holder meets (decision A22). The target and the other agents never see it. Priming, ask and vote prompts never contain relations.
R-REL-6 A relation edit after the current run makes the run stale. The workspace shows this as it shows a stale persona snapshot and suggests a re-run.
R-REL-7 A relation to or from a removed agent stays on disk but is inactive, as private texts are. It is not sent, not snapshotted and not part of the hash.

Data model and storage:
- New `src/domain/relations.py`:
  - `RelationKind(StrEnum)`: `trusts`, `distrusts`, `boss_of`, `reports_to`, `ally`, `rival`, `other`.
  - Spanish labels: `confía en`, `desconfía de`, `es jefe de`, `depende de`, `aliado de`, `rival de`, `otra relación`.
  - `Relation`: `source`, `target`, `kind: RelationKind`, `note: str = ""` (maximum 300 characters), `origin: Literal["user","llm"] = "user"`, `updated_at`. `extra="allow"`.
  - `RelationSet`: `schema_version=1`, `relations: list[Relation]`, `extra="allow"`. Methods `between(source, target)`, `held_by(source)`, `active(agents)`.
  - `relations_hash(relations, agents) -> str`: SHA-256 of the canonical JSON of the active relations, sorted. An empty set gives `""`.
- `storage/paths.py`: `DataLayout.relations_path(situation)` gives `situations/<slug>/relations.json`. `DataLayout.run_relations_path(situation, run_id)` gives `runs/<rNNN>/relations.json`.
- `SituationStore.load_relations(slug)` and `save_relations(slug, relations)`. A missing file gives an empty set. A damaged file gives `InvalidInput`, as `load_overrides` does.
- `Run` gets `relations_hash: str = ""`. `RunStore.create_run(..., relations=None)` writes `runs/<id>/relations.json` only when the set is not empty, and sets `relations_hash`. New `RunStore.load_relations(situation, run_id)`: a missing file gives an empty set.
- `DebateRecord` gets `relations: RelationSet = Field(default_factory=RelationSet)`.
- Migration and back-compat:
  - No migration. No existing file changes.
  - An old run has no `relations.json` and `relations_hash == ""`. A situation without relations also gives `""`, so old situations do not become stale.
  - An old record without `relations` loads with an empty set and replays byte-identically.
  - `RunStore.snapshot_persona` (the cast grew) does not change the relations snapshot.
  - Unknown fields in `relations.json` survive load and save (`extra="allow"`).

Services (`src/services/relations.py`):
- `get_relations(situation)`, `set_relation(situation, source, target, kind, note="")`, `clear_relation(situation, source, target)`, `clear_all(situation)`. Validation: both agents are in `situation.agents`, they are different, the kind is valid, and the note has at most 300 characters. Errors give `InvalidInput` with a Spanish message.
- `propose_relations(situation, runtime) -> tuple[list[Relation], list[str]]`: one `runtime.one_shot` call. The prompt contains the brief and the name, archetype and values of each agent. It contains no private text (decision A24). The result is not saved. Invalid entries are dropped and reported in the warning list.
- `accept_proposals(situation, relations)`: saves each proposal with `origin="llm"` only when its pair has no user relation.
- `services.briefing.build_briefings`: when it creates a run, it passes the active relations to `RunStore.create_run`.
- `services.debates.prepare_debate`: copies `RunStore.load_relations(slug, run_id)` into the record.
- `services.workspace.workspace_status`: compares `run.relations_hash` with the hash of the current active relations. A difference adds the Briefing detail "Las relaciones cambiaron desde la instantánea de la ejecución; re-ejecuta para aplicarlas." When there is no other action, the next action is `rerun`. `WorkspaceStatus` gets `relations_stale: bool`.

Engine and LLM prompt changes:
- `prompts.build_first_turn_prompt(..., relation: tuple[str, str] | None = None)`: `(kind_es, note)`. When it is set, one line follows the header: "Tu relación con <partner>: <kind_es>." The note follows in `wrap_untrusted("RELACIÓN", note)`. When it is `None`, the output is byte-identical to today.
- `prompts.build_plenary_prompt(..., relations: list[tuple[str, str, str]] | None = None)`: `(speaker_name, kind_es, note)` for speakers that the holder sees for the first time in the plenary.
- `DebateEngine._discussion_prompt`: for the first turn of an agent in a discussion, it gets `record.relations.between(agent, partner)`. `DebateEngine._tick_plenary` sends each relation once per (holder, speaker) pair.
- `build_priming_prompt`, `build_ask_prompt` and `build_vote_prompt` do not change.
- `services.interview.build_context` (Phase 5) fills `InterviewContext.relations` with the relations that the agent holds. `build_interview_priming_prompt` shows them. The interview is not a discussion, so all relations of the holder are allowed there.
- New `prompts.build_relations_proposal_prompt(brief, agents)`. It asks for a JSON array of `{"source", "target", "kind", "note"}`.
- `DemoScript` recognizes the proposal prompt and returns one valid relation.

TUI changes:
- Step 3 Briefing (`briefing_screen`): new option `("relaciones", "l) Relaciones entre personajes (opcional)")`, next to `o) Fijar opiniones` (decision A21).
- New `src/ui/tui/relations_screen.py`:
  - Table: `Quién · Relación · Con quién · Nota · Origen (tú | IA)`, with the agent styles.
  - Menu: `a) Añadir · e) Editar · x) Quitar · p) Proponer con IA · b) Volver`.
  - The kind comes from `choose` with the Spanish labels.
  - For `ally` and `rival` the screen asks "¿Crear también la relación inversa?".
  - Proposal review, one at a time: `s) Aceptar · n) Descartar · e) Editar`.
  - With a current run, the first edit asks: "Cambiar relaciones obliga a re-ejecutar para que el debate las use. ¿Continuar?".
- The replay screen and the Resultado step show a relations table when the record has relations (`render.relations_table`).

CLI:
- `relation show --situation S`
- `relation set --situation S --from A --to B --kind distrusts [--note TEXTO]`
- `relation clear --situation S (--from A --to B | --all)`
- `relation propose --situation S [--accept]`

Test checklist (fake runtime only, no network):
- [ ] `RelationSet` round-trip keeps an unknown field. An invalid kind, a relation to self and an agent outside the situation each give `InvalidInput`. A second relation for the same pair replaces the first.
- [ ] Without `relations.json`, every Phase 3 prompt test and golden text passes without change.
- [ ] 4 agents, "A distrusts B": the first-turn prompt of A with B contains the relation. No prompt of B, C or D contains it. The prompt of A with C does not contain it.
- [ ] Priming, ask and vote prompts never contain relation text.
- [ ] Plenary: A gets the relation line once, the first time B speaks.
- [ ] `build_briefings` with a new run writes `runs/r00N/relations.json` and `relations_hash`. A later edit leaves the snapshot byte-identical. The workspace shows stale and suggests `rerun`. `prepare_debate` uses the snapshot, not the current file.
- [ ] An old run without `relations.json` and a situation without relations: not stale. A relation added later: stale.
- [ ] An old `DebateRecord` without `relations` loads and replays byte-identically.
- [ ] A removed agent: its relation stays on disk, and is not in the snapshot, the prompts or the hash.
- [ ] `propose_relations` with a fake reply fills only pairs without a user relation and never changes a user relation. Its prompt has no private text. Invalid entries come back as warnings.
- [ ] Interview (Phase 5): the context contains the relations of the holder and no relation of a different agent.
- [ ] TUI relations screen: add, edit and clear with scripted input. The confirmation appears when a run exists.
- [ ] Each `relation` CLI subcommand with the fake runtime or pure storage. `--help` exits 0.

Exit criteria: the section 4 phase rules pass. `raceengineersarguments` without relations gives the same prompts as before (compare the fake prompts). A demo debate with one relation shows it only in the prompts of the holder.

### Phase 7: Duplicate persona and duplicate situation

Goal: the user clones a persona with a new slug and name and changes values in the same flow ("Pepe, pero más terco"). The user clones a situation with its brief, private texts, agents, overrides and relations, but without runs or debates.

Binding requirements:
R-DUP-1 A persona duplicate makes a new draft with a new slug and a new name. The source file does not change.
R-DUP-2 The draft opens in the review flow (`review_persona`, `existing=False`). The user can change any value before the save. In the TUI only `save_reviewed` saves it.
R-DUP-3 The draft has `params_reviewed=False`. The review save sets it to True (decision A25).
R-DUP-4 A situation duplicate copies `situation.json` (new slug and title), `brief.md`, `private/*.md`, `overrides.json` and `relations.json`. It does not copy `runs/`, `debates/` or `opinions.json`. The copy has `current_run_id=None`.
R-DUP-5 The user can edit the brief before the copy is saved.
R-DUP-6 Each new slug goes through `slug_from_input` (and so `validate_slug`), and each path goes through `safe_join`. An existing target slug gives `Conflict`. A duplicate never overwrites.
R-DUP-7 A clone records its source: `cloned_from` on a persona, `duplicated_from` on a situation.

Data model and storage:
- `Persona`: new field `cloned_from: str = ""`. Add `cloned_from` to `_HASH_IGNORED` in `domain/persona.py`. Old files do not have the key, so their hashes do not change.
- `Situation`: new field `duplicated_from: str | None = None`. Old files load with `None`.
- `storage/paths.py`: add `DataLayout.tmp_dir` (`<data_root>/tmp`, through `safe_join`).
- New `SituationStore.copy_situation(source, target, situation, brief)`:
  - It writes the copy into `<data_root>/tmp/dup-<hex>/`.
  - It moves the folder to `situations/<target>/` with one `os.replace`. Thus `situations/` never holds a partial copy.
  - An error removes the temp folder.
- Migration: none. Unknown fields in the copied JSON files survive (`extra="allow"` round-trip). Source files do not change.

Services:
- `services.cast.duplicate_draft(source_slug, new_name, new_slug=None, layout=None) -> dict`:
  - It loads `PersonaStore.load(source_slug).raw`.
  - It sets `slug` (from `new_slug` or `new_name`) and `name`, sets `params_reviewed=False` and `cloned_from=source_slug`, and clears `updated_at`. It keeps every other field, extra fields included.
  - An existing target gives `Conflict`. `save_reviewed` checks this again at save time.
- `services.cast.save_duplicate_unreviewed(draft, layout=None)`: for the CLI only. It saves with `params_reviewed=False`, as `generate` does.
- `services.situations.duplicate(source_slug, new_title, brief=None, layout=None) -> Situation`:
  - A legacy source without `situation.json` gives `NotFound` with the `migrate` hint.
  - The copy keeps `agents`, `debate_defaults` and extra fields, with new `slug`, `title`, `created_at` and `updated_at`, and `duplicated_from=source_slug`.
  - It sets `current_run_id=None` and `migrated_from=None`.
  - `brief` replaces the source brief when it is given.
  - It copies all `private/*.md`, `overrides.json` and `relations.json` as they are. Inactive entries stay inactive (decision A26).

Engine and LLM prompt changes: none. A duplicate uses no LLM call (decision A27).

TUI changes:
- Step 2 Elenco: new option `("duplicar", "d) Duplicar un personaje (copia con otro nombre)")`.
  - The flow: pick the source, `ask_line("Nombre del nuevo personaje")`, show the slug, then `review_persona(draft, existing=False)`.
  - Banner: "Copia de 'pepe': cambia lo que quieras antes de guardar (por ejemplo, baja la persuasibilidad para que sea más terco)."
  - After the save: "¿Añadirlo a la situación?".
- Herramientas: new options "Duplicar un personaje" and "Duplicar una situación".
- Start screen (`hub`): new key `d) Duplicar una situación`. Situation duplicate is outside the 5 steps, because it makes a new workspace.
- Situation flow:
  - Pick the source and ask `ask_line("Nombre de la copia")`.
  - Ask `confirm("¿Editar el brief antes de guardar la copia?")`. "Sí" opens the editor with the source brief.
  - Call `duplicate` and open the workspace of the copy.
  - Message: "Copia creada sin ejecuciones ni debates. Genera los briefings en el paso 3."

CLI:
- `cast duplicate --slug S --name N [--new-slug X]`. It saves an unreviewed persona. The user then runs `cast review`.
- `situation duplicate --from S --title T [--brief-file F]`. `--brief-file` is read through `safe_join` under the data root.

Test checklist (fake runtime only, no network):
- [ ] `duplicate_draft` keeps every field and extra field, sets the new slug, name and `cloned_from`, and sets `params_reviewed=False`. The source file is byte-identical.
- [ ] A changed persuasibility, then `ok` in `review_persona`, saves a new file with `params_reviewed: true`.
- [ ] An existing target slug gives `Conflict` and writes nothing. The names `../x`, `a/b` and `con` give `InvalidInput`.
- [ ] `persona_hash` does not change when only `cloned_from` is added.
- [ ] `situations.duplicate` copies brief, private texts, `overrides.json` and `relations.json` byte-identically, or uses the edited brief. The new `situation.json` has the new slug, `current_run_id=None`, `duplicated_from` and equal `debate_defaults`.
- [ ] The target has no `runs/`, `debates/` or `opinions.json`. All files of the source tree have the same hash before and after.
- [ ] An existing target gives `Conflict` and writes nothing. A patched `os.replace` that raises leaves no folder in `situations/` and no temp folder.
- [ ] A legacy source gives `NotFound`.
- [ ] `workspace_status` of a copy of a complete situation: Situación hecho, Elenco hecho, Briefing pendiente "Todavía no hay briefings".
- [ ] TUI: persona duplicate from the Elenco step and situation duplicate from the start screen run with scripted input. Ctrl+C before the save writes nothing.
- [ ] `cast duplicate` and `situation duplicate` exit 0, and `--help` exits 0.

Exit criteria: the section 4 phase rules pass. A copy of `raceengineersarguments` (in a temp data root) opens in its own workspace, and the source is byte-identical.

### Phase 8: Compare debates

Goal: the user selects two debates of the same situation, for example two re-runs, and sees them side by side. This is read-only.

Binding requirements:
R-CMP-1 A comparison takes exactly two different v2 debates of the same situation. A legacy debate, a debate of a different situation or the same debate twice gives `InvalidInput` with a Spanish message.
R-CMP-2 A comparison is read-only. It writes no file and starts no runtime.
R-CMP-3 The comparison shows:
  - Config differences field by field (`seed` in a separate informative line), run ids, model and demo flag.
  - Agents that are in only one debate.
  - Persona parameter differences per agent (five parameters and red lines).
  - Briefing differences (initial stance and confidence), override differences and relation differences when present.
  - Outcome label, counts, weighted tally and the vote of each agent.
  - Stance changes per agent: the trajectory, the number of stance changes and the number of capped turns.
  - Red-line flags per agent.
R-CMP-4 A comparison reads only the two records, as replay does. It works after the deletion of `cast/` and `private/`.
R-CMP-5 A debate with status `interrupted` or `failed` can be compared. Its outcome shows as "sin resultado".

Data model and storage: no persisted change. The comparison is a view model.

Services and engine:
- New `src/engine/compare.py`, next to `engine/replay.py`. It is a pure function with no I/O:
  - `FieldDiff(path, left, right)`.
  - `AgentComparison(agent, name, param_diffs, trajectory_left, trajectory_right, stance_changes, capped_turns, red_flags_left, red_flags_right)`.
  - `DebateComparison(left_id, right_id, config_diffs, seed, agents_only_left, agents_only_right, briefing_diffs, override_diffs, relation_diffs, outcome_left, outcome_right, votes, agents)`.
  - `compare_records(left: DebateRecord, right: DebateRecord) -> DebateComparison`.
- Trajectory: first the briefing (initial). Then the effective stance and confidence of the last turn of the agent in each round. Then the plenary (`kind="plenary"`) and the vote. Source: `record.briefings`, `record.turns` and `record.votes`.
- `services.debates.compare_debates(situation, ref_a, ref_b, layout=None) -> DebateComparison`: loads both records with `DebateStore.load` and checks R-CMP-1.

Engine and LLM prompt changes: none.

TUI changes:
- New `src/ui/tui/compare_screen.py`: `compare_screen(ctx, situation, ref_a, ref_b)`.
- Render (`render.py`): `comparison_tables(comparison, styles)`. Columns: `Campo · Debate A · Debate B`. Differences use the `warning` style. Agent names use the agent styles of the cast order of debate A.
- By default the screen shows only the rows that differ. The key `t) Mostrar también lo que no cambia` shows all rows.
- Step 5 Resultado (`result_screen`): after the user picks a debate, the action list gets `("compare", "c) Comparar con otro debate")`. The second list shows only v2 debates of the same situation, without the first one.
- Herramientas: new option "Comparar dos debates". It asks for a situation, then two debates.

CLI:
- `debate compare <ref-a> <ref-b> [--situation S] [--all]`. It prints the plain-text tables. `--all` also prints rows that do not differ.

Test checklist (fake runtime only, no network):
- [ ] Two fake debates of one situation differ in `max_rounds` and in one persona parameter. The diffs list exactly these two items, and `seed` shows as informative.
- [ ] An identical config gives no config diff row.
- [ ] Outcomes, counts, weighted tally and votes per agent show correctly. A failed vote shows "sin respuesta".
- [ ] A scripted stance change in round 2 gives the correct trajectory, stance change count and capped turn count.
- [ ] Red-line flags per agent show for each debate.
- [ ] An agent that is in only one debate is listed.
- [ ] A legacy ref, a debate of a different situation and the same ref twice each give `InvalidInput`.
- [ ] Read-only: all files of the data root have the same hash before and after. The `opencode.Opencode` stub is not called and no fake runtime is constructed.
- [ ] A comparison works after the deletion of `cast/` and `private/`.
- [ ] An interrupted debate shows "sin resultado".
- [ ] A golden render at width 100 with `NO_COLOR=1`.
- [ ] TUI: the compare flow from the Resultado step and from Herramientas runs with scripted input. `debate compare` exits 0, and `--help` exits 0.

Exit criteria: the section 4 phase rules pass. Two demo debates of one situation compare from the Resultado step, and no file changes.

### Phase 9: Situation templates

Goal: built-in templates (reunión, negociación, juicio) prefill a brief skeleton, suggested roles and `DebateConfig` defaults. A template is a data file, not code. Creation from a template uses the normal situation creation path.

Binding requirements:
R-TPL-1 Templates are JSON data files in the package: `src/templates/situations/<slug>.json`. No template text is in Python code.
R-TPL-2 The built-in templates are `reunion`, `negociacion` and `juicio`.
R-TPL-3 A template prefills the brief skeleton, the suggested roles (label, archetype hint, description hint) and a subset of `DebateConfig`: `min_turns_per_agent`, `max_rounds`, `plenary`, `plenary_turns_per_agent`.
R-TPL-4 Creation from a template calls `services.situations.create`. The template writes no file itself. The result is a normal situation.
R-TPL-5 A template file that fails validation is skipped with a warning. It never breaks the list.
R-TPL-6 Roles are suggestions for the persona picker only. The engine has no role mechanics, and the user stays the moderator.
R-TPL-7 A skeleton marks each gap as `[[texto]]`. Only for a situation with `template` set, the Situación step stays pendiente while the brief contains `[[`.

Data model and storage:
- New `src/domain/template.py` (`extra="allow"`):
  - `TemplateRole`: `key`, `label_es`, `archetype_hint`, `description_hint`.
  - `SituationTemplate`: `schema_version=1`, `slug`, `title_es`, `description_es`, `brief_skeleton`, `roles: list[TemplateRole]` (2 to 12), `debate_defaults: dict`. A validator checks `debate_defaults` against `DebateConfig`.
- `Situation` gets `template: str | None = None`. Old files load with `None`.
- New `src/storage/templates.py`: `TemplateStore.list_templates() -> tuple[list[SituationTemplate], list[str]]` and `get(slug)`. It reads `importlib.resources.files("src").joinpath("templates", "situations")` with `read_json_tolerant`.
- `pyproject.toml`: add `[tool.setuptools.package-data]` with `src = ["templates/situations/*.json"]`, so a non-editable install contains the files.
- Migration: none. Old situations do not change. The `[[` check does not apply to them (R-TPL-7).

Proposed default values (decision A32, accepted by the human):

| Template | Suggested roles | `min_turns_per_agent` | `max_rounds` | `plenary` | `plenary_turns_per_agent` |
| --- | --- | --- | --- | --- | --- |
| `reunion` | quien convoca, participante a favor, participante escéptico, experto técnico | 3 | 2 | true | 1 |
| `negociacion` | parte A, parte B, asesor de A, asesor de B | 5 | 3 | false | 1 |
| `juicio` | acusación, defensa, testigo, juez | 4 | 2 | true | 2 |

Services:
- `services.situations.create(..., debate_defaults: DebateConfig | None = None, template: str | None = None)`: two new optional parameters. Without them, the behavior is the same as today.
- New `src/services/templates.py`:
  - `list_templates(layout=None)`.
  - `create_from_template(template_slug, title, agents, layout=None) -> Situation`. It calls `create(title, agents, brief=template.brief_skeleton, debate_defaults=..., template=template_slug)`.
  - The role assignment is not stored (decision A31).
- `services.workspace.workspace_status`: a situation can have `template` set and a brief that contains `[[`. Then the Situación step is pendiente with "El brief aún tiene huecos de la plantilla ([[...]])." and the action `write_brief`.

Engine and LLM prompt changes: none. In the propose flow for a role, the description input starts with the `description_hint` of the role. The user edits it, and the existing `build_persona_proposal_prompt` is used.

TUI changes:
- Start screen, `n) Nueva situación`: first `choose("¿Cómo empiezas?", [("vacia", "Situación vacía"), ("plantilla", "Desde una plantilla (reunión, negociación, juicio)")])`.
- Template flow in `situation_screen.new_situation`:
  - Show `title_es` and `description_es`, then ask the situation name.
  - For each role: "Rol '<label_es>' (arquetipo sugerido: <archetype_hint>): elige un personaje existente, 'c' para crearlo desde una descripción o Enter para saltarlo".
  - `c` opens `propose_flow` with `description_hint` as the initial text.
  - At least 2 agents are necessary, as today.
  - Then the editor opens with the skeleton, then the private texts, as today.
- Step 4 Debate: the settings form already starts from `situation.debate_defaults`, so the template defaults show there.
- Herramientas: new option "Ver plantillas de situación".

CLI:
- `situation templates`: lists the templates.
- `situation init --template SLUG`: the interactive creation with the template.

Test checklist (fake runtime only, no network):
- [ ] Each built-in template validates. Its `debate_defaults` validate as `DebateConfig`, its slug passes `validate_slug`, and it has 2 to 12 roles.
- [ ] `TemplateStore.list_templates()` finds the 3 templates through `importlib.resources`. `tests/test_packaging.py` checks the `package-data` entry.
- [ ] A damaged template file in a patched templates folder is skipped with a warning. The other templates load.
- [ ] `create_from_template` writes a `situation.json` with `template` and the template `debate_defaults`, and a brief equal to the skeleton. A normal `create` with the same values gives the same files, except the `template` field.
- [ ] Workspace: a template situation with `[[` in the brief gives Situación pendiente, and after the edit it gives hecho. A situation without `template` and with `[[` in its brief keeps its state.
- [ ] An old `situation.json` without `template` loads, and an unknown field survives load and save.
- [ ] `prepare_debate` for a template situation uses the template defaults.
- [ ] A grep test: no role label of a template file is in `src/**/*.py`.
- [ ] TUI: the template flow from `n) Nueva situación` runs with scripted input. `situation templates` and `situation init --template juicio` (scripted input) exit 0, and `--help` exits 0.

Exit criteria: the section 4 phase rules pass. Each template creates a situation that reaches Debate with the demo runtime.

### Phases 10-15: order and dependencies

Phases 10-15 implement the usability audit in research.md section 11. They are planned future work. They follow the rules at the start of section 4: one phase at a time, and each phase ends green and runnable.

Binding inputs:
- The Principle at the start of research.md section 11: a fix never removes a feature. Each capability stays reachable through progressive disclosure ("Más opciones", "Opciones avanzadas" or a clearly named step). English command words stay as aliases.
- Each DECIDED item of research.md 11.4. When a finding in 11.1 and a decision in 11.4 do not agree, the decision wins. Each phase lists these differences in its "Closes" part.
- The plain terms of research.md 11.2, with the 11.4 changes: "situación" shows as "Tema de debate" (not "conversación"), and the step "Briefing" shows as "Preparación".

Order and dependencies:
- Phase 10 adds the settings location `<data_root>/settings.json`, the model `UserSettings` and the read order in `load_config`. Phase 11 stores the model setup at that location. Phase 11 also adds the setup assistant to the start path in `src/launch.py` (Phase 10), and uses `platform_support.open_folder_command` (Phase 10).
- Phase 11 adds `AppError.code`, `AppError.details` and `src/ui/friendly.py` for the model errors. Phase 12 extends the same layer to all errors.
- Phase 12 adds the text layer `src/ui/texts.py`, the numbered `Prompter.choose`, the new `Prompter.confirm` and the error translation. Phases 13, 14 and 15 use these strings and helpers. Phase 12 must therefore come before Phases 13-15.
- Phase 13 sets the Back and Ctrl+C rules for all screens. Phase 15 adds the key hints to the Ctrl+C text of the live debate. Phase 15 must therefore come after Phase 13.
- Phase 14 needs only Phase 12. Phases 14 and 15 can change places.
- Phase 11 puts `Context.require_model` at the start of each model flow. Phase 13 moves these flows into new menus. The Phase 11 test for `require_model` must still pass after Phase 13.

### Phase 10: Cross-platform install and launch

Goal: the person who installs the app does one documented setup on Windows, macOS or Linux. After that, the end user starts the app with a double-click. Python does not have to be on the computer first. All launch logic is in one Python module. The three launchers are thin.

Binding requirements:
R-INS-1 `uv` installs the correct Python, builds the environment and starts the app in the same way on Windows, macOS and Linux (research.md 11.4).
R-INS-2 All launch logic is in `src/launch.py`. A launcher only goes to its own folder, finds `uv`, calls `uv run` one time, and shows a plain Spanish message when `uv` is missing or fails.
R-INS-3 There are three launchers: `Simulador.bat` (Windows), `Simulador.command` (macOS, opens on double-click) and `simulador.sh` (Linux).
R-INS-4 The lock file `uv.lock` pins each dependency. A launcher never resolves the dependencies again on the user's computer (`uv run --frozen`). `pyproject.toml` keeps its version ranges, and `opencode-py>=0.8.0,<0.9` stays.
R-INS-5 The developer workflow stays: `.venv`, `pip install -e ".[dev]"` and `.venv\Scripts\python.exe -m pytest -q` work as today. The launchers use a different environment folder and never change `.venv`.
R-INS-6 A crash never closes the window without a message. The message is plain Spanish. The technical text goes to the log.
R-INS-7 On macOS and Linux without `ARGSIM_EDITOR`, `VISUAL` or `EDITOR`, the multiline input opens the graphical text editor of the system. The `.fin` block is only the last fallback.
R-INS-8 No user-facing message names a path or a command of only one system.
R-INS-9 `LEEME.txt` gives plain Spanish instructions to the person who installs and to the end user. `README.md` stays for developers.

Files and layout:
- New launchers at the repository root: `Simulador.bat`, `Simulador.command`, `simulador.sh`.
- New `src/launch.py`: `main(argv: list[str] | None = None) -> int`.
- New `src/platform_support.py`. Each function is pure and gets `system`, `env` and `which` as arguments, so the tests run all three systems on Windows:
  - `system_name() -> Literal["windows", "macos", "linux", "other"]`.
  - `EditorCommand`: `argv: list[str]`, `waits: bool`, `label_es: str` (for example "el Bloc de notas", "TextEdit", "el editor de textos").
  - `default_editor(system, env, which) -> EditorCommand | None`.
  - `open_folder_command(system, path, which) -> list[str] | None`.
- New `.python-version` with `3.13` (the version of the current `.venv`).
- New `uv.lock`, made with `uv lock` at development time. This is one network operation by the developer, never in a test.
- New `.gitattributes`: `*.bat text eol=crlf`, `*.sh text eol=lf`, `*.command text eol=lf`.
- New `LEEME.txt`.
- `.gitignore`: add `.venv-simulador/` and `/settings.json`.
- `pyproject.toml`: add `[project.scripts]` with `simulador = "src.launch:main"`. The dependencies and the `dev` extra do not change.
- `requirements.txt` stays `-e .`.

Launcher content. Each launcher does these steps and nothing more:
1. Go to the folder of the launcher (`cd /d "%~dp0"` or `cd "$(dirname "$0")"`).
2. Windows only: `chcp 65001 >nul`, so the console shows UTF-8 text.
3. Find `uv` on `PATH`. If it is not there, look in the default install folder of `uv` (`%USERPROFILE%\.local\bin\uv.exe`, `$HOME/.local/bin/uv`, `$HOME/.cargo/bin/uv`).
4. If `uv` is missing: show "Falta una herramienta del programa (uv). Pide ayuda a quien te lo instaló." and wait for a key.
5. Set `UV_PROJECT_ENVIRONMENT=.venv-simulador` and run `uv run --frozen simulador`. The macOS and Linux launchers pass `"$@"`. The Windows launcher passes `%*`.
6. If the exit code is not 0: show "El programa no pudo arrancar. Pide ayuda a quien te lo instaló." and wait for a key.

`src/launch.py` behavior:
- `main` calls `src.ui.cli.main(argv)`.
- An unexpected exception: `main` writes the traceback to the log (`<data_root>/logs/argsim.log`). If the logging setup did not run, it writes `<data_root>/logs/crash-<UTC stamp>.txt`. Then it shows "Algo salió mal y el programa se cerró. Lo que ya estaba guardado se conserva. Pide ayuda a quien te lo instaló." With a TTY, it waits for "Pulsa Enter para cerrar esta ventana".
- With no arguments (the launcher case), `main` returns 0 after a normal exit, after Ctrl+C (code 130) and after a crash that it showed. Thus a non-zero code means that `uv` or Python did not start, and the launcher shows its own message (decision A41). With arguments, `main` returns the CLI exit code.
- Phase 11 adds the setup assistant to this path.

Settings location (used by Phase 11):
- `config.settings_path(data_root) -> Path` gives `<data_root>/settings.json`.
- `UserSettings` (pydantic, `extra="allow"`): `schema_version=1`, `model: str | None = None`, `editor: str | None = None`.
- `load_config` order: CLI flag > environment variable > `settings.json` > default. It reads the file at call time. A missing file gives the defaults. A damaged file gives the defaults and a log warning. It never raises.
- The file never holds a key, a token or a password (decision A36).

Editor portability fix (research.md 11.4, point 1):
- `config.load_config`: the default editor on Windows stays `notepad.exe`. On other systems the default is `None`, and the UI asks `platform_support.default_editor`.
- `platform_support.default_editor`:
  - Windows: `notepad.exe`, `waits=True`.
  - macOS, when `which("open")` finds it: `open -e <file>` (TextEdit), `waits=False`.
  - Linux, when `DISPLAY` or `WAYLAND_DISPLAY` is set and `which("xdg-open")` finds it: `xdg-open <file>`, `waits=False`.
  - All other cases: `None`, which gives the `.fin` block.
- `ui/input.resolve_editor()` returns `EditorCommand | None`. A configured editor string becomes `EditorCommand(argv=shlex.split(...), waits=True)`. The value `none` still gives the `.fin` block.
- `ui/input.run_editor` takes an `EditorCommand`. The special cases for Notepad and for a `.py` script stay.
- `Prompter.ask_multiline`: the temp file gets the suffix `.txt` (today `.md`), so `xdg-open` opens a text editor and not a Markdown viewer. With `waits=False`, the prompter shows "Se abrió <label_es>. Escribe tu texto, guárdalo y vuelve a esta ventana." and then reads "Cuando hayas guardado, pulsa Enter aquí". The warning for a fast return applies only to `waits=True` (decision A42).

Error message portability fix (research.md 11.4, point 2):
- `llm/opencode_adapter.py`: the SDK import message becomes "Falta un componente del programa (opencode-py). Vuelve a hacer la instalación (mira LEEME.txt) o pide ayuda a quien te lo instaló." It names no path, no `pip` and no system.

`LEEME.txt` (plain Spanish, plain text, opens with a double-click on each system):
- Part "Para quien instala":
  - Install `uv` with the official command for the system. Install the program `opencode`. The file gives the link to the official install page of each tool. The developer checks the current official commands when he writes the file.
  - Windows: double-click `Simulador.bat`. The first start needs internet, because it downloads Python and the libraries. Do not close the window.
  - macOS: double-click `Simulador.command`. If macOS says that the file comes from an unidentified developer (Gatekeeper), right-click the file, select "Abrir" and confirm one time. A folder from a browser download has the quarantine mark. The command `xattr -dr com.apple.quarantine <carpeta>` removes it. A `git clone` does not add the mark. If a double-click opens a text editor, run `chmod +x Simulador.command` one time.
  - Linux: run `simulador.sh`, or allow "Ejecutar" in the file manager. If the file is not executable, run `chmod +x simulador.sh` one time.
  - Then complete the setup assistant of the AI (Phase 11).
  - Optional: make a desktop shortcut to the launcher by hand (decision A40).
- Part "Para quien usa el programa": five steps in plain words: abrir, crear un tema de debate, elegir personajes, preparar y debatir, ver el resultado.

Executable bit and Gatekeeper:
- Git on Windows does not take the executable bit from the file system. Run `git update-index --chmod=+x Simulador.command simulador.sh` one time, and check it with `git ls-files -s`.
- A `.command` file opens in Terminal on a double-click only when it has the executable bit.
- Gatekeeper checks a `.command` file with the quarantine mark. The app cannot remove this check. `LEEME.txt` tells the installer person what to do.

Venv workflow (decision A37): the developer `.venv` stays as it is. The launchers use `.venv-simulador` through `UV_PROJECT_ENVIRONMENT`. Thus `uv` never adds or removes packages in `.venv`.

Dependencies (decision A38): `pyproject.toml` keeps the ranges. `uv.lock` pins the exact versions. `.python-version` selects Python 3.13. `uv` downloads that Python when the computer does not have it.

TUI changes: the multiline input on macOS and Linux (above). No other screen changes in this phase.

CLI: no subcommand changes. The new script name `simulador` runs the same CLI as `python -m src`.

Test checklist (fake runtime only, no network). No test runs `uv`, a launcher or a real editor:
- [ ] `platform_support.default_editor`, table-driven: Windows gives Notepad with `waits=True`. macOS with `open` gives `open -e` with `waits=False`. Linux with `DISPLAY` and `xdg-open` gives `xdg-open` with `waits=False`. Linux without `DISPLAY` and `WAYLAND_DISPLAY` gives `None`. Linux without `xdg-open` gives `None`. "other" gives `None`.
- [ ] `open_folder_command`, table-driven: Windows `explorer <path>`, macOS `open <path>`, Linux `xdg-open <path>`, and `None` when the program is missing.
- [ ] Editor order: `ARGSIM_EDITOR` > `settings.json` `editor` > `VISUAL` > `EDITOR` > system default. `ARGSIM_EDITOR=none` gives the `.fin` block.
- [ ] `ask_multiline` with a fake `EditorCommand(waits=False)` that writes the file: the prompter asks for Enter one time and returns the text. The temp file name ends with `.txt`. The temp file is removed.
- [ ] `ask_multiline` with `waits=True` keeps the Phase 4 behavior (the Phase 4 editor tests pass).
- [ ] `settings.json`: a missing file gives the defaults. A damaged file gives the defaults and a log warning. An unknown field survives load and save. A CLI flag and an environment variable win over the file.
- [ ] `launch.main([])` with a patched `cli.main` that raises `RuntimeError`: it shows the plain message and writes the traceback to the log. It reads one scripted Enter and returns 0. Without a TTY it does not wait.
- [ ] `launch.main([])` returns 0 when `cli.main` returns 130. `launch.main(["situation", "list"])` returns the CLI code.
- [ ] The SDK message contains no `.venv`, `Scripts`, `pip` or `python.exe`, and it names `LEEME.txt`. A grep test: no string literal in `src/` contains `.venv\\Scripts`.
- [ ] `tests/test_launchers_static.py` reads the three launchers as text and checks:
  - Each file contains exactly one `uv run --frozen simulador` call.
  - Each file sets `UV_PROJECT_ENVIRONMENT=.venv-simulador`.
  - Each file goes to its own folder (`%~dp0` or `dirname "$0"`).
  - Each file contains the plain message for a missing `uv` and the message for a failed start, and waits for a key (`pause` or `read`).
  - `Simulador.bat` has CRLF line ends and contains `chcp 65001`. `simulador.sh` and `Simulador.command` have LF line ends and start with `#!/bin/sh`.
  - No launcher contains `python`, `pip` or `.venv\`.
  - `git ls-files -s` shows mode `100755` for `Simulador.command` and `simulador.sh`. The test is skipped when `git` is not available.
- [ ] `tests/test_packaging.py`: `[project.scripts]` has `simulador = "src.launch:main"`. `opencode-py` keeps `<0.9`. `uv.lock` exists and has an `opencode-py` entry with a `0.8` version. `.python-version` contains `3.13`.
- [ ] `.gitignore` contains `.venv-simulador/` and `/settings.json`. `.gitattributes` contains the three line-end rules.
- [ ] `LEEME.txt` exists, has the parts "Para quien instala" and "Para quien usa el programa", and names the three launchers.

Manual checks (in the phase report, not tests): start `Simulador.bat` with a double-click on Windows. Start `Simulador.command` on macOS and `simulador.sh` on Linux when a machine is available. Otherwise the report lists them as not verified. Open the app in the default Windows console font and look at the symbols (G55).

Exit criteria: the section 4 phase rules pass. A double-click on `Simulador.bat` on a Windows machine without the developer `.venv` opens the hub. The developer `.venv` and its test command work as before.

Closes: G01, G03, G05, G55 (4 findings).
- G01: 11.1 asks for `Instalar.bat` with `pip`. 11.4 replaces it with `uv` and three launchers.
- G03: `LEEME.txt` in plain Spanish. `README.md` stays for developers.
- G05: the launchers replace the typed command. The desktop shortcut of G05 is not part of this phase (decision A40).
- G55: the Windows launcher sets UTF-8. The words stay next to each symbol. A manual check in the default console font is in the phase report.

### Phase 11: Model setup assistant and start check

Goal: the person who installs sets up the model access one time, with a setup assistant and a "Probar conexión" action. The end user never sees this setup. At each start the app checks the model in the background, and it only warns. Each action that needs the model warns before the user types anything. Model errors tell the end user to ask the person who installed the app.

Binding requirements:
R-MOD-1 A first-run setup assistant is for the person who installs. It opens automatically only when `settings.json` has no `setup_done_at` and no `setup_skipped_at`, in an interactive TUI start that is not demo. It is also available in the tools menu and as the CLI subcommand `setup`.
R-MOD-2 The assistant has the action "Probar conexión". It makes one real model call and shows the result.
R-MOD-3 The app stores only settings that are not secret, in `<data_root>/settings.json` (the Phase 10 location). Git ignores this file. The credentials stay in the own store of the program `opencode`. The app never reads, writes or logs a key, a token or a password.
R-MOD-4 The start check runs in a background thread. It never blocks the hub and never stops a feature. When the check fails, a yellow line shows on each screen. It says that the AI does not respond, what still works, and "Pide ayuda a quien te lo instaló".
R-MOD-5 Each action that needs the model checks the health state before its first question. When the state is `failed`, it warns and asks to continue, with No as the default. When the state is `unknown`, `ok` or `demo`, it does not warn.
R-MOD-6 In the TUI, a model error says "Pide ayuda a quien te lo instaló." The technical text is behind "Detalles técnicos" and in the log. CLI subcommands and `--plain` keep the exact messages.
R-MOD-7 Demo mode is available from the hub without a flag. The demo banner is one plain line.

Data model and storage:
- `UserSettings` (Phase 10) gets `setup_done_at: str = ""`, `setup_skipped_at: str = ""` and `start_check: bool = True`.
- New `src/storage/settings.py`: `SettingsStore(layout)` with `load() -> UserSettings` and `save(settings)` (`write_json_atomic`).
- `AppError` gets two keyword arguments with defaults: `code: str = ""` and `details: str = ""`. `message_es` does not change. The `OpencodeError` raise sites set `code` to `llm_sdk_missing`, `llm_start_failed`, `llm_call_failed` or `llm_empty_reply`, and set `details` to the raw exception text.
- Migration: none. A data root without `settings.json` works as today.

Services:
- New `src/services/model_check.py`:
  - `ModelHealth`: `state: Literal["unknown", "ok", "failed", "demo", "off"]`, `reason: Literal["", "no_program", "start_failed", "call_failed", "empty_reply"]`, `details: str`, `checked_at: str`.
  - `check_model(runtime_factory, which=shutil.which) -> ModelHealth`. Step 1: `which("opencode")`. If it gives `None`, the result is `failed` with reason `no_program`, and no runtime starts. Step 2: one `runtime.one_shot(prompts.HEALTH_CHECK_PROMPT)`. A text that is not empty gives `ok`. An `LLMError` gives `failed`, with the reason from its `code`. The runtime is always closed.
  - `HealthMonitor`: a thread-safe holder. `start_background(runtime_factory)` runs `check_model` in a daemon thread. `state()` returns a copy. `record_success()` and `record_failure(exc)` set the state after each real model job, so the warning follows the last real result (decision A43).
- `llm/prompts.py`: new constant `HEALTH_CHECK_PROMPT = "Responde solo con la palabra: ok"`. No other prompt changes.
- `llm/fake.py`: `DemoScript` answers the health prompt with "ok".

TUI changes:
- `Context` gets `health: HealthMonitor | None`, `health_banner()` and `require_model(action_es: str) -> bool`.
- `ui/cli._run_tui` starts the monitor. It does not start it in demo mode, in `--plain`, without a TTY, or when `start_check` is false.
- Start path (`launch.main` and `_run_tui`): the assistant opens before the hub when R-MOD-1 applies (decision A44).
- New `src/ui/tui/setup_screen.py`: `setup_assistant(ctx, store) -> bool`. The audience is the installer person, so the screens can name `opencode` and the model id:
  - Start: "Configuración de la inteligencia artificial. Esto lo hace quien instala el programa, una sola vez." Choices: "1) Configurar ahora" and "2) Saltar (quien use el programa verá un aviso)". "Saltar" writes `setup_skipped_at`.
  - Program check: when `which("opencode")` gives `None`: "No encontré el programa opencode en este equipo. Instálalo (mira LEEME.txt, parte 'Para quien instala') y vuelve a abrir este asistente."
  - Model: "Modelo de IA: <model>". Choices: "1) Usar este" and "2) Escribir otro (formato proveedor/modelo)".
  - Sign in: "1) Iniciar sesión en el proveedor (abre 'opencode auth login' en esta ventana)" and "2) Ya está hecho". Choice 1 runs `subprocess.run(["opencode", "auth", "login"])` with the stdio of the app (decision A36).
  - Test: "1) Probar conexión", "2) Guardar sin probar", "3) Cancelar". During the test: "Probando la conexión...". On success: "La conexión funciona. La IA respondió." Then the assistant saves `model` and `setup_done_at`. On failure: one plain sentence for the reason, then "Pulsa Enter para seguir · D Detalles técnicos", then the choices again.
- Start check line (yellow, top of each screen, while the state is `failed`): "La IA no responde ahora. Puedes escribir temas, editar personajes y ver resultados. Para crear personajes, preparar o debatir, pide ayuda a quien te lo instaló." While the state is `unknown`, the hub shows the dim line "Comprobando que la IA responde...". When the state is `ok`, no line shows.
- `require_model` call sites, each one before the first question of its flow: `cast_screen.generate_flow`, `cast_screen.propose_flow` (also from the template flow), `cast_screen.interview_flow` and the command `entrevista` of `review_persona`, the action "Proponer con IA" of `relations_screen`, `briefing_review.build_flow` (build, retry and re-run), the action "Regenerar" of `_review_action`, and `debate_screen.start_debate_flow` (before `settings_form`).
- `require_model` text: "Esto necesita la inteligencia artificial, y ahora no responde. Pide ayuda a quien te lo instaló. ¿Quieres intentarlo igual?" The answer is a `confirm` with default No.
- New `src/ui/friendly.py`: `FriendlyMessage(text, next_step, details)` and `friendly(exc, names=None) -> FriendlyMessage`. Phase 11 covers the four `llm_*` codes:
  - `llm_sdk_missing`: "Falta un componente del programa." / "Pide ayuda a quien te lo instaló."
  - `llm_start_failed`, `llm_call_failed`, `llm_empty_reply`: "La inteligencia artificial no respondió. Lo que ya estaba hecho está guardado." / "Pide ayuda a quien te lo instaló."
- `Context.error(exc)` in the TUI prints `text` and `next_step`, then reads "Pulsa Enter para seguir · D Detalles técnicos". The key D prints `details`, `message_es` and the log path. In `--plain` it prints `message_es`, as today.
- Failed briefing (G30), in `briefing_review.report_build`: "No pude hacer pensar a <Nombre>. Esto casi siempre es un problema de conexión con la IA. Pulsa Enter para intentarlo otra vez." After a second failure of the same character in the same session: "Sigue sin funcionar. Pide ayuda a quien te lo instaló." The run notes "La ejecución r-002 quedó como borrador..." and "La ejecución nueva no se activó..." become "Algunos personajes no pudieron pensar su punto de partida. Lo que salió bien está guardado." and "Ningún personaje pudo pensar su punto de partida. Sigue valiendo la preparación anterior." The table cell "FALLIDO: ..." becomes "no pudo pensar".
- Settings screen (G04): `tools.show_settings` becomes the form "Ajustes":
  - "1) Inteligencia artificial: <model> · Cambiar" opens the model, sign-in and test parts of the assistant.
  - "2) Programa para escribir textos: <label_es> · Cambiar". Choices: "El editor del sistema", "Escribir aquí, en esta ventana" (stores `none`), "Otro programa (escribe su comando)". The result goes to `settings.json`.
  - "3) Dónde se guardan tus cosas: <folder> · Abrir la carpeta" (`open_folder_command`). The folder does not change here (decision A45).
  - "4) Opciones avanzadas" shows the current lines with `--model`, `OPENCODE_MODEL`, `ARGSIM_EDITOR`, `VISUAL`, `EDITOR`, `--data-root`, `ARGSIM_HOME` and the log path.
  - "5) Configurar la inteligencia artificial (asistente)".
- Demo mode (G06):
  - The TUI banner is one line: "PRUEBA: las respuestas son inventadas. No vienen de una inteligencia artificial real." It shows one time per screen. The CLI `demo_banner()` keeps its text.
  - New hub key `p) Probar sin inteligencia artificial`. It calls the new `config.enable_demo()` (it sets the demo override and keeps the other overrides), sets `ctx.demo = True` and sets `ctx.runtime_factory` to `demo_runtime`. Records get the model `demo`, as with `--fake`. Phase 13 moves the key into the numbered hub menu.

CLI:
- New subcommand `setup`: it runs the assistant.
- `setup --check`: it runs `check_model` and prints the result with the technical text. The exit code is 0 for `ok` and 1 for `failed`.
- No other CLI change. Each CLI error keeps its exact `message_es`.

Test checklist (fake runtime only, no network):
- [ ] `check_model` with a `which` that gives `None`: `failed` with `no_program`, and the runtime factory is never called.
- [ ] A fake runtime that answers: `ok`, exactly one `one_shot` call with `HEALTH_CHECK_PROMPT`, and the runtime is closed.
- [ ] A fake runtime that raises `OpencodeError(code="llm_start_failed")`: `failed` with `start_failed`, `details` holds the raw text, and the runtime is closed. An empty reply gives `empty_reply`.
- [ ] `HealthMonitor.start_background` with a fake call that a `threading.Event` blocks: the hub shows and reads input while the state is `unknown`. The scripted `q` exits before the event is set.
- [ ] `require_model` with `failed`: the first prompt of `propose_flow` is the warning. The answer N returns with no description prompt and zero runtime calls. With `unknown` and `ok` there is no warning.
- [ ] One parametrized test: each call site in the list calls `require_model` before its first prompt.
- [ ] With `failed`, the yellow line shows on the hub, the workspace and a step screen. The actions "edit the brief", "edit a persona", "view the result" and "compare" run with no warning.
- [ ] First run without `settings.json`: the assistant opens. "Saltar" writes `setup_skipped_at`, and the next start does not open it. "Probar conexión" with a fake that answers saves `model` and `setup_done_at`. A fake that fails saves no `setup_done_at`, and D shows the details.
- [ ] The assistant does not open in demo mode, in `--plain`, without a TTY, or when `setup_done_at` is set.
- [ ] The sign-in action calls a patched `subprocess.run` with `["opencode", "auth", "login"]`. No test runs the real program.
- [ ] After the assistant, `settings.json` contains only known fields, and no field name contains `key`, `token` or `secret`.
- [ ] `friendly` for each `llm_*` code: the text contains no `opencode`, `PATH`, `SDK`, `JSON`, `credenciales` or `--model`. It contains "Pide ayuda a quien te lo instaló." `details` contains the raw text.
- [ ] CLI `debate run --fake` with a patched runtime that fails prints the exact `message_es`, as before.
- [ ] A briefing that fails two times for one character shows the second message.
- [ ] Hub key `p`: the next generate uses the demo runtime, and the records have the model `demo`. The banner line shows one time per screen.
- [ ] `setup --check` gives exit 0 and 1 with a patched `check_model`. `setup --help` gives exit 0.

Exit criteria: the section 4 phase rules pass. With a fake runtime that fails, the app opens, shows the yellow line, and each action that does not need the model works. In demo mode no check runs.

Closes: G02, G04, G06, G30 (4 findings).
- G02: 11.1 proposes a box with an S/N question at start. 11.4 decides that the check only warns and never blocks. The box becomes the yellow line, and the demo choice moves to the hub key `p`.
- G04: the form "Ajustes". The data folder shows with "Abrir la carpeta", but it does not change here (decision A45).
- G06: one banner line and the hub choice "Probar sin inteligencia artificial".
- G30: the failed-briefing text and "Detalles técnicos". 11.4 replaces "pide ayuda" with "Pide ayuda a quien te lo instaló".

### Phase 12: Plain-language text layer

Goal: each default screen text uses the plain Spanish of research.md 11.2, with the 11.4 renames. No slug, id, file name, CLI command, flag, JSON, SDK, PATH or English key shows in default text. Each error gives one next step. The technical text stays behind "Detalles técnicos", in the log, in the CLI and in `--plain`. No feature, command, flag or file name changes.

Binding requirements:
R-TXT-1 On-screen names: "situación" shows as "Tema de debate" (short form "tema"). The five steps show as Tema → Personajes → Preparación → Debate → Resultado. The CLI subcommands, the flags, the file and folder names, the JSON fields, the identifiers, `services.workspace.STEP_LABELS` and the CLI output keep their names.
R-TXT-2 `src/ui/texts.py` holds the TUI text: each plain term and one-line explanation of research.md 11.2 (with the 11.4 changes), and the exact texts of this phase. Screens get their text from this module.
R-TXT-3 Error translation: each `AppError` that the TUI shows goes through `ui.friendly.friendly`. The result has one plain sentence and one next step. It contains no CLI command, flag, JSON, SDK, PATH, file name or slug. The raw `message_es` is behind "Detalles técnicos". CLI subcommands and `--plain` print the raw `message_es`, as today.
R-TXT-4 The debate settings form keeps its five questions, ranges, defaults and result keys (11.4: no presets). Each question gets plain words and one line of explanation.
R-TXT-5 Private texts: the app still asks for each character, one by one. The Tema step stays pending while one text is missing (11.4). Only the words change: the screen says what a private text is and why the app asks for it.
R-TXT-6 Progress: each model job keeps its progress line and elapsed time, and adds one calm line. No time estimate (11.4).
R-TXT-7 A saved debate shows as a readable date, the topic title and the result, never as its id. The id stays in "Ver más detalles" and in the CLI.
R-TXT-8 The user picks characters, topics, debates and options by number. A typed slug and the old letters still work as hidden shortcuts.
R-TXT-9 A yes/no question says "Escribe S para sí o N para no" and gives the Enter default in words. It asks again after any other answer.
R-TXT-10 The LLM prompts do not change. The output of each builder in `llm/prompts.py` stays byte-identical.

Data model and storage:
- `services/workspace.py`: `StepStatus` gets `reason_key: str = ""` and `reason_params: dict[str, Any]`. `Action` gets `params: dict[str, Any]`. Each existing reason path sets a key, for example `private_missing` with `{"agents": [...]}`. `label_es` and `reason_es` stay byte-identical for the CLI (decision A57).
- `AppError.code` (Phase 11) gets set at the raise sites of G52: `situation_not_found`, `legacy_situation` and `damaged_file` (`storage/situations.py`), `persona_not_found` (`storage/personas.py`), `briefings_not_ready` (`services/briefing.py`), `cast_changed` (`services/debates.py`), `invalid_slug` (`storage/paths.py`), `llm_bad_json` (`services/cast.py`). The slug and the agents go into a new exception attribute `params`. `message_es` does not change.
- `services.debates.DebateSummary` gets `counts: dict[str, int]` and `agent_count: int`, with defaults, for the text "a favor (2 de 3)".
- Migration: none. No file on disk changes.

New UI modules:
- `src/ui/texts.py`:
  - The terms and one-line explanations of 11.2.
  - `STEP_TITLES`: `situacion` → "Tema", `cast` → "Personajes", `briefing` → "Preparación", `debate` → "Debate", `resultado` → "Resultado".
  - `step_reason(step, names) -> str` and `action_label(action, names) -> str`: plain text from `reason_key`, `params` and the character names.
  - `stance_phrase(stance)`: "a favor", "en contra", "no se decide".
  - `confidence_phrase(value)`: 0-20 "con muy poca seguridad", 21-40 "con poca seguridad", 41-60 "con seguridad media", 61-80 "con bastante seguridad", 81-100 "con mucha seguridad", each with the number in brackets (decision A47).
  - `outcome_sentence(outcome) -> str` (G44).
  - `spanish_datetime(iso_utc, tz=None) -> str`, for example "13 de diciembre, 10:15". It uses a fixed table of month names, not `locale`. The time zone is a parameter for the tests.
  - `debate_choice_label(summary, topic_title) -> str` (G43).
  - `is_plain(text) -> bool`: false when the text contains a forbidden token. The forbidden tokens are a CLI subcommand word with an argument (`situation `, `cast `, `briefing `, `override `, `relation `, the `debate` subcommands, `migrate`), a flag (`--x`), `JSON`, `json`, `SDK`, `PATH`, `.json`, `opencode`, `python`, `pip`, `slug` and `identificador`.
- `src/ui/friendly.py` (from Phase 11) gets the codes of G52 (table below). An exception without a code: an `InvalidInput` or a `Conflict` shows `message_es` when `is_plain(message_es)` is true. In all other cases the text is the generic sentence (decision A53).

Prompter changes (`src/ui/input.py`):
- `confirm(question, default)`: the prompt is "<question> Escribe S para sí o N para no. Si solo pulsas Enter, se elige No." (or "Sí"). The accepted answers stay `s`, `si`, `sí`, `y`, `yes`, `n`, `no`. Any other answer gives "No entendí. Escribe S para sí o N para no." and asks again (G10).
- `choose(title, options, aliases=None, ...)`: it always shows numbers. A label of the form "g) Generar" shows as "1) Generar", and `g` stays a hidden alias. `b` and "volver" still go back.
- `ask_line`: the hint becomes "(Enter vacío para cancelar. No se guarda nada si cancelas.)" (G57).
- `_ask_block` (G19): "Escribe tu texto. Cuando termines, escribe .fin en una línea nueva y pulsa Enter." The prompt of each line shows the line number ("(línea 3) "). Ctrl+Z and Ctrl+D still end the text.
- `ask_multiline` (G18): see the text table.

TUI text, by finding. This is the exact default text. `<Nombre>` is the character name, never the slug:

| Finding | Where | New default text |
| --- | --- | --- |
| G07 | `ui/cli.build_parser` (CLI) | argparse group titles "argumentos posicionales" and "opciones", `-h` text "muestra esta ayuda y sale". |
| G09 | `tui/hub._situation_rows`, hub help | Status column: "<título> · te falta: <acción>", for example "Mi reunión · te falta: escribir lo que solo sabe Marcus". The help uses the terms of 11.2. |
| G11 | `situation_screen.pick_personas`, `render.persona_table` | "Marca quién participa. Escribe los números, por ejemplo 1, 3." Columns "Nº · Nombre · Quién es". Empty list: "Todavía no tienes personajes. ¿Quieres que la IA cree algunos?" (yes opens the generate flow). The last choice "Opciones avanzadas (escribir un nombre interno)" shows the column "Slug" and accepts slugs. |
| G12 | `situation_screen` overwrite questions | "Ya tienes un tema de debate con ese nombre ('<título>'). ¿Qué quieres hacer?" with "1) Poner otro nombre" and "2) Reemplazarlo. Se reemplazan sus personajes y sus textos. Sus debates guardados se conservan." Before the text is final, check the real effect in `services.situations.create` (G12 is partly inferred). |
| G13 | template role questions | Before the first role: "Necesitas al menos 2 personajes." For each role: "¿Quién hace de <rol>? (Tipo de persona que encaja: <archetype_hint>)" with "1) <Nombre> ... N) Crear uno nuevo · N+1) Dejarlo vacío". The template title shows without its slug. The key `c` and a typed slug stay. |
| G14 | template brief, `.fin` mode | Before the editor: "Verás un texto con partes entre [[ ]]. Cambia cada parte por tu información. Borra los corchetes." In `.fin` mode a choice "Rellenar hueco por hueco" asks one `ask_line` per `[[...]]` gap, in order. Workspace reason: "La descripción todavía tiene partes entre [[ ]] para completar." |
| G15 | template summary | "Tipo de persona que encaja: <archetype_hint>". Defaults: "Cada persona hablará 4 veces. Habrá 2 vueltas. Al final todos oirán todo lo dicho (reunión general)." |
| G16 | private texts (11.4: one by one) | Before the first question: "Ahora puedes escribir lo que solo sabe cada personaje: un secreto o un dato que los demás no conocen. El programa lo pide para cada uno, porque así cada personaje llega al debate con algo propio." For each character: "¿Escribir ahora lo que solo sabe <Nombre>?". Workspace reason: "Falta escribir lo que solo sabe: <Nombre>, <Nombre>." |
| G17 | step 1 labels | "Descripción del tema (todos la conocen)", "Lo que solo sabe <Nombre>", "Quién participa". |
| G18 | `ask_multiline` | Before Notepad: "Se abrirá el Bloc de notas. Escribe tu texto. Cuando termines, pulsa Archivo > Guardar y cierra la ventana. Después vuelve aquí." Other editors use their `label_es`. File header: "#> Escribe debajo de esta línea". Exit code not 0: "El editor se cerró sin guardar. No se cambió nada." Fast return: "¿Terminaste?" (a `confirm`). No change: "No cambiaste el texto. ¿Dejarlo como estaba?" |
| G19 | `_ask_block` | See the Prompter changes. |
| G23 | `cast_screen.generate_flow` | Before: "La IA va a inventar <n> personajes. No cierres la ventana." After: "Listo. Mira cada personaje y confirma que te gusta. Pulsa Enter para empezar." Workspace: "falta que mires a <Nombre>". |
| G24 | propose and duplicate | "La IA te propone este personaje: <Nombre>. Todavía no está guardado. Revisa y cambia lo que quieras." Copy: "Haz una copia de <Nombre> y cambia lo que quieras. Por ejemplo, haz que se deje convencer menos." Name line: "El nuevo personaje se llamará '<nombre>'." |
| G25 | `interview_screen` | "Pregúntale lo que quieras para ver cómo responde. Esto no es un debate y no se guarda." "Respuesta de 120 letras (máximo 600)". "⚑ Dijo algo que no acepta: <texto>". "¿Quieres que conozca el tema y sus secretos?". "Guardar esta conversación de prueba". "Repetir las mismas preguntas". |
| G26 | example characters | Already done in the data (11.4 DONE). No code change. |
| G29 | `briefing_review.overrides_flow` | "Decide tú lo que piensa <Nombre>. Lo que no decidas, lo decide la IA." Choices: "1) Si está a favor, en contra o no se decide", "2) Cuánta seguridad tiene (0 = ninguna, 100 = total)", "3) Qué opina, con sus palabras", "4) Quitar lo que decidí". Table title "Lo que decidiste tú". The cell "(libre)" becomes "(lo decide la IA)". Values show with `confidence_phrase`. |
| G31 | re-run | "Empezar de nuevo con los cambios. Los personajes volverán a pensar su punto de partida con lo último que cambiaste. Tus textos y tus decisiones se conservan. Los debates anteriores se conservan. Lo que editaste a mano en la Preparación se pierde. ¿Seguir?" Stale hints: "Cambiaste a <Nombre> después de la última preparación. Empieza de nuevo para que el debate lo tenga en cuenta." and "Cambiaste cómo se llevan los personajes después de la última preparación. Empieza de nuevo para que el debate lo tenga en cuenta." |
| G33 | `relations_screen` | "Si quieres, añade una nota corta (Enter para dejarla vacía. Escribe - para borrar la nota que hay)." Warning: "Para que el próximo debate use este cambio, tendrás que empezar de nuevo la Preparación. ¿Seguir?" The relation names stay. |
| G34 | `debate_screen.settings_form` | See the settings table below. |
| G35 | `ui/progress.ServiceProgress` | The progress line and elapsed time stay. One calm line per job: "Cada respuesta suele tardar menos de un minuto. No cierres la ventana." |
| G36 | `start_debate_flow` | "Todavía no miraste lo que piensan <Nombre> y <Nombre> al empezar. ¿Empezar el debate así?" |
| G42 | `engine/replay.py` event text | "[R1-P1]" becomes "Conversación 1 (<Nombre> y <Nombre>)". "Preparando a X..." becomes "<Nombre> se prepara...". "Aviso de protocolo (X): ..." becomes "<Nombre> respondió en un formato que el programa no entendió. El programa mantuvo su postura anterior." "No se pudo preparar a X: ..." becomes "<Nombre> no pudo prepararse. Esto casi siempre es un problema de conexión con la IA." "Aviso: en la ronda 2 nadie cambió de postura." becomes "En la vuelta 2 nadie cambió de idea." (decision A56) |
| G43 | `result_screen`, `tools`, `compare_screen` | "13 de diciembre, 10:15 · terminó con votación · a favor (2 de 3)". Compare: "Elige el primer debate" and "Elige el segundo debate". |
| G44 | `result_screen`, TUI outcome | "Resultado: la mayoría votó A FAVOR (2 de 3)." / "Resultado: la mayoría votó EN CONTRA (2 de 3)." / "Hubo empate." / "No votaron suficientes personas para decidir." / "El debate se cerró sin votar." / "El debate se cortó antes de votar." A failed vote: "No respondió". The weighted tally, the run, the model and the id move to "Ver más detalles". |
| G45 | export | "Guardar el debate como documento". After the save: "Guardado como '<archivo>'. ¿Quieres abrir la carpeta?" (`open_folder_command`). The format stays `.md` (11.4). The file name follows decision A54. |
| G46 | `replay_screen` | Menu: "1) Ver paso a paso", "2) Ver todo el texto", "3) Guardar como documento". Step prompt: "Pulsa Enter para ver lo siguiente. Escribe T para ver todo de golpe. Escribe S para salir." The letters `p`, `t`, `x` and `q` stay. |
| G47 | `render.comparison_tables`, `compare_screen` | Sections "Cómo se configuró", "Qué pensaba cada uno al empezar", "Opiniones que decidiste tú", "Cómo se llevaban", "Cómo votaron", "Cómo fue cambiando de idea". "Semilla" moves to "Ver más detalles". Message: "Para comparar necesitas al menos dos debates de este tema." Key text "Mostrar también lo que no cambia". |
| G48 | lists | "(formato antiguo)" becomes "(guardado con una versión anterior)". "[DEMO]" and "[MODO DEMO]" become "(de prueba)". |
| G52 | all errors in the TUI | See the error table below. |
| G53 | warnings | "No pude leer un personaje (<Nombre>). Puedes crearlo de nuevo o pedir ayuda." The name comes from the file when the app can read it. Otherwise it comes from the file stem, with spaces for dashes and a capital first letter. "FALTA: créalo o genéralo" becomes "Falta crear este personaje." A missing field: "Falta <campo en español>. Escríbelo antes de guardar." |
| G54 | long jobs | Each failure text has three parts: what happened, what is saved, what to do next. "Interrumpido. Los briefings ya generados quedaron guardados." becomes "Paraste la preparación. Lo que ya estaba hecho está guardado. Para seguir, abre el tema y pulsa Enter." "Esta terminal no admite el panel en vivo; se usa el modo texto." becomes "Esta ventana no puede mostrar el panel del debate. El debate sigue en modo texto. Todo se guarda igual." |
| G56 | all screens | "personaje" on screen. "agente", "participante" and "elenco" do not show in default text. |
| G57 | `ask_line` | See the Prompter changes. |

Debate settings form (G34, 11.4). The keys, ranges and defaults do not change:

| Key | Question | Explanation line |
| --- | --- | --- |
| `min_turns_per_agent` | "¿Cuántas veces habla como mínimo cada personaje en cada conversación de dos? (1-20)" | "Cada conversación dura por lo menos este número de intervenciones de cada uno." |
| `max_rounds` | "¿Cuántas vueltas como máximo? (1-10)" | "En cada vuelta, cada personaje habla a solas con otro. Después de la última vuelta se vota." |
| `plenary` | "¿Hacer una reunión general antes de votar?" | "Al final, todos oyen todo lo dicho antes de votar." |
| `min_turns_before_early_end` | "¿Cuántas veces debe hablar cada uno antes de poder terminar antes de tiempo? (1-20)" | "Si los dos quieren dejar de hablar, la conversación termina antes, pero nunca antes de este número." |
| `max_parallel_pairs` | "¿Cuántas conversaciones a la vez? (1-6)" | "Todavía no disponible: las conversaciones van de una en una." |

After the form: "Cada persona hablará <n> veces. Habrá hasta <m> vueltas. Al final se vota." When `plenary` is true, the text "Antes, habrá una reunión general." follows.

Error table (G52). The next step is part of the text:

| Code | Text | Next step |
| --- | --- | --- |
| `situation_not_found` | "No encontré ese tema de debate." | "Pulsa Enter para volver a la lista." |
| `legacy_situation` | "Este tema se guardó con una versión anterior del programa." | "Pulsa Enter para arreglarlo. No se borra nada." (it runs the migration) |
| `damaged_file` | "No pude leer los datos de este tema." | "Pide ayuda a quien te lo instaló." |
| `persona_not_found` | "No encontré ese personaje." | "Pulsa Enter para crearlo ahora." |
| `briefings_not_ready` | "Todavía falta preparar a algunos personajes: <Nombre>, <Nombre>." | "Pulsa Enter para ir a la Preparación." |
| `cast_changed` | "Cambiaste quién participa después de la última preparación." | "Pulsa Enter para empezar de nuevo con los cambios." |
| `invalid_slug` | "Ese nombre no sirve." | "Escribe un nombre con al menos una letra o un número." |
| `llm_bad_json` | "La IA respondió algo que el programa no entendió." | "Pulsa Enter para intentarlo otra vez." |
| `llm_*` | Phase 11 | Phase 11 |
| no code, not plain | "Algo salió mal. Lo que ya estaba guardado se conserva." | "Pulsa Enter para seguir. Si se repite, pide ayuda a quien te lo instaló." |

Engine and LLM prompt changes: no prompt changes (R-TXT-10). `engine/replay.py` changes only the text that it shows (G42). The CLI `debate replay` and `--plain` show the new text too (decision A56).

CLI: no subcommand, flag or error text changes. Two visible changes: the argparse group titles and the `-h` text in Spanish (G07), and the replay text (G42).

Work units: this phase is large. Do it in four work units. Each work unit ends green. The units are: (a) `texts.py`, `friendly.py`, the error codes and the Prompter, (b) the hub, Tema and Personajes screens, (c) Preparación, the debate settings form and the progress text, (d) Resultado, replay, compare and the lists of debates.

Test checklist (fake runtime only, no network):
- [ ] `texts.py` contains each "Plain Spanish" term of 11.2, except the rows that 11.4 changes. A test holds the list.
- [ ] `spanish_datetime`, table-driven: all 12 month names, a UTC time with a fixed time zone, midnight and noon.
- [ ] `debate_choice_label` for a debate with votes, a closed debate, an interrupted debate, a demo debate and a legacy debate. No label contains the id.
- [ ] `confirm`: "claro" asks again with the warning. `s`, `sí`, `si`, `y`, `yes` give True. `n`, `no` give False. Enter gives the default. The prompt contains "Escribe S para sí o N para no" and the default in words.
- [ ] `choose` shows numbers only. The old letters still select their action. `b` goes back.
- [ ] `pick_personas`: "1, 3" selects two characters. The typed slug `pepe` still selects. The default table has no "Slug" column. "Opciones avanzadas" shows it. An empty list offers the generate flow.
- [ ] `friendly`: each code gives a text and a next step, and both pass `is_plain`. `details` holds the raw `message_es`. An exception without a code and with a text that is not plain gives the generic sentence.
- [ ] Grep test: each `raise` of an `AppError` subclass in `src/` with a literal that fails `is_plain` has a `code=` argument.
- [ ] TUI `Context.error` shows the friendly text, and D shows the details. `--plain` prints the raw `message_es`.
- [ ] CLI output does not change: `situation status` prints the same text as before, and all CLI error tests pass with no change.
- [ ] Breadcrumb "Paso 3/5 · Preparación". The workspace shows Tema, Personajes, Preparación, Debate, Resultado. `STEP_LABELS` does not change.
- [ ] Each reason path of `workspace_status` sets `reason_key` (the Phase 2 table test gets the keys). `reason_es` stays byte-identical.
- [ ] `settings_form` asks five questions with the same ranges, defaults and result keys. Each question prints its explanation line. The summary is in words.
- [ ] Private texts: one question per character with the explanation. The Tema step stays pending while one text is missing (the Phase 2 workspace tests pass).
- [ ] Progress: the calm line shows one time per job. No TUI text matches the pattern of a time estimate (`\d+ minutos?`).
- [ ] The lists of debates in Resultado, Herramientas and compare show date labels and no id. The id shows in "Ver más detalles".
- [ ] Editor texts: the Notepad sentence shows before the editor opens. No text contains "código". The `.fin` text shows the line number.
- [ ] "Rellenar hueco por hueco" fills each `[[...]]` in order with scripted answers, and the result has no `[[`.
- [ ] Wording audit v2: a scripted journey with the demo runtime (hub, new topic, characters, preparation, result, compare) records the console. The output passes `is_plain` and contains no slug of the fixture characters.
- [ ] The prompt golden tests of Phases 3, 5 and 6 pass with no change.
- [ ] Replay: new golden text with "Conversación 1 (Elena y Marcus)". The text from `events.jsonl` and the text from the record lists are still equal.
- [ ] `--help` contains "opciones" and does not contain "show this help message".
- [ ] The Phase 4 wording test in `tests/test_cli.py` gets the new terms. No assertion is removed without a replacement.

Exit criteria: the section 4 phase rules pass. A demo journey from the hub to the result shows no slug, id, CLI command or English key in default text.

Closes: G07, G09, G10, G11, G12, G13, G14, G15, G16, G17, G18, G19, G23, G24, G25, G26, G29, G31, G33, G34, G35, G36, G42, G43, G44, G45, G46, G47, G48, G52, G53, G54, G56, G57 (34 findings).
- G16: 11.1 proposes one optional question for all characters. 11.4 keeps one question per character.
- G23 and G35: 11.1 proposes a time estimate. 11.4 decides no estimate. The calm line replaces it.
- G34: 11.1 proposes length presets. 11.4 decides no presets.
- G45: 11.1 proposes a `.txt` or `.html` copy. 11.4 keeps `.md` only.
- G26: already done in the data (11.4 DONE).
- 11.1 uses "conversación" for a situation. 11.4 decides "Tema de debate".

### Phase 13: Guided workspace

Goal: one mode, guided by default. The workspace shows the next step large, with "Pulsa Enter para continuar". The other options are behind "Más opciones". The key `m` shows the full current menu. Back and Ctrl+C act the same way on all screens.

Binding requirements:
R-GUI-1 There is one mode. There is no separate guided mode and no switch (11.4).
R-GUI-2 The workspace still shows the checklist of the five steps with their states (R-UX-1). Below it, a panel shows the next step large, with "Pulsa Enter para continuar".
R-GUI-3 The other options are behind "Más opciones" (key `m`). `m` shows the full current menu of the screen. Each old key (`1`-`5`, `r`, `t` and the step letters) still works when the menu does not show.
R-GUI-4 The hub, the Personajes step, the Preparación step, the per-character review and the tools menu use the same pattern. Each one shows a short numbered list, with the main actions first and "Más opciones" last.
R-GUI-5 Back and Ctrl+C follow the table below. Each screen shows its way back in one line.
R-GUI-6 `?` or `ayuda` opens a one-screen help on each screen. The help gives the goal of the screen in one sentence and the next key to press.
R-GUI-7 No feature is removed. The feature check of research.md 11.5 becomes a test.

Back and Ctrl+C rules:

| Where | B or "volver" | Ctrl+C | End of input |
| --- | --- | --- | --- |
| Hub | does nothing ("Salir" is a menu item) | "¿Salir del programa?" (`confirm`, default Sí) | quits |
| Workspace, step screens, tools, numbered lists, number questions | up one level | up one level, with "Volviste atrás. Lo que ya estaba guardado se conserva." | up one level |
| Free text line (`ask_line`) | "B" is text (a name can be "B"). Empty Enter cancels. | up one level, with the same sentence | up one level |
| Editor and `.fin` block | not used | cancels this text, with the same sentence | ends the block (as today) |
| Live debate, running | not used | pause (as today), with "Pausé. Tu trabajo está guardado." Phase 15 adds the key hint. | quit (as today) |
| Live debate, paused | not used | the exit question (as today) | quit (as today) |
| Exit wait after a quit | not used | a second Ctrl+C forces the exit (as today) | not used |

The effect of Ctrl+C does not change on any screen (research.md 11.5). Only the messages change. The screens do not teach Ctrl+C. The footer of each screen says "B Volver" where B works.

New module `src/ui/tui/guided.py`:
- `GuidedOption(key, label_es)`.
- `guided_choice(ctx, screen_key, main, more, aliases=None, next_label=None) -> str`:
  - With `next_label`, it shows the large panel "<next_label>" and "Pulsa Enter para continuar". Enter returns the key of the next action.
  - It shows `main` with numbers, then "Más opciones", then the footer "M Más opciones · ? Ayuda · B Volver".
  - `m` shows all options (`main`, then `more`, with the numbers that follow).
  - A number selects an option of the full list, also when `m` was not pressed. An alias selects its option. `?` and `ayuda` show `texts.HELP_BY_SCREEN[screen_key]`. `b` raises `Back`.

TUI changes:
- Hub (`tui/hub.py`, G08): "¿Qué quieres hacer?" with "1) Empezar un tema de debate nuevo", "2) Seguir con un tema que ya tengo", "3) Copiar un tema de debate", "4) Probar sin inteligencia artificial", "5) Más opciones", "6) Ayuda", "7) Salir".
  - With no topic, a first-run text shows: "Un tema de debate es la situación que quieres simular, por ejemplo una reunión de vecinos. Pulsa Enter para crear el primero." Enter selects 1.
  - With topics, the large panel says "Pulsa Enter para seguir con '<título>'". The title is the topic with the latest `updated_at`.
  - Choice 2 shows the numbered list of topics with the Phase 12 status column.
  - The keys `n`, `d`, `t`, `h`, `p`, `q` and a typed slug still work. A number at the top level selects a menu item (decision A52).
- Workspace (`tui/workspace.py`, G51): the checklist, then the large panel with `action_label(next_action)` and "Pulsa Enter para continuar", then the footer "Enter Seguir con lo que toca · M Más opciones · ? Ayuda · B Volver". `m` shows "1-5) Ir a un paso · R) Empezar de nuevo con los cambios · T) Herramientas".
- Personajes step (`cast_screen.cast_screen`, G22): main options "1) Crear personajes con ayuda de la IA" and "2) Usar personajes que ya tengo". Choice 1 asks "1) Que la IA invente varios" or "2) Descríbelo con tus palabras". "Más opciones": "Cambiar un personaje", "Mirar los personajes que faltan por revisar", "Probar un personaje con preguntas", "Hacer una copia de un personaje". The letters `g`, `c`, `e`, `v`, `s`, `i`, `d` stay as aliases.
- Preparación step (`briefing_review.briefing_screen`, G28): the explanation "Antes del debate, cada personaje se forma una idea sobre el tema. Tú puedes dejar que la IA decida o escribir tú lo que piensa." Main option "1) Hacer que la IA piense su punto de partida". "Más opciones": "Escribir yo lo que piensa alguien", "Cómo se llevan entre ellos (opcional)", "Revisar lo que pensó cada uno", "Empezar de nuevo con los cambios". The letters `o`, `l`, `g`, `r`, `n` stay as aliases.
- Per-character review (`briefing_review.review_flow` and `_review_action`, G32): the view "Lo que piensa <Nombre>:", "Opina: <texto>", "Está: <stance_phrase>, <confidence_phrase>", "Lo decidió: la IA" (or "tú", "lo cambiaste tú", "valor inicial"). Menu: "1) Está bien", "2) Cambiar lo que opina", "3) Cambiar si está a favor o en contra", "4) Cambiar cuánta seguridad tiene", "5) Que la IA lo piense otra vez", "6) Pasar al siguiente". The letters `a`, `e`, `p`, `c`, `g`, `s` stay as aliases in this menu only.
- Tools (`tui/tools.tools_menu`, G49): three groups.
  - "1) Mis personajes": ver, cambiar, hacer una copia.
  - "2) Mis temas de debate y debates": ver todos los temas, copiar un tema, ver todos los debates (también los de versiones anteriores), volver a ver un debate, comparar dos debates, ver los modelos de tema.
  - "3) Ajustes y mantenimiento": "Ajustes" (Phase 11 form), "Configurar la inteligencia artificial", "Arreglar temas de una versión anterior" (the migration).
  - All 11 old actions stay. The automatic migration offer at start (`_auto_migrate`) stays.
- Help (G50): `texts.HELP_BY_SCREEN` has one entry for the hub, the workspace, each of the five steps, the review, the tools and the settings. `?` and `ayuda` work on each of these screens.
- `require_model` (Phase 11) stays at the start of each model flow in the new menus.

CLI: no change.

Test checklist (fake runtime only, no network):
- [ ] Workspace: the render has the checklist of five steps, the large panel and the footer. The panel has the action and "Pulsa Enter para continuar". The old menu line shows only after `m`.
- [ ] Enter runs the next action. The Phase 4 test for this passes.
- [ ] `m` shows each option. Each old key (`1`-`5`, `r`, `t`, `b`) works without `m`.
- [ ] Hub: the numbered menu shows. `n`, `d`, `t`, `h`, `p`, `q` and a typed slug still work. With no topic, the first-run text shows and Enter opens the creation flow. With topics, Enter opens the latest topic.
- [ ] Personajes, Preparación, review and tools: a parametrized test maps each old letter to the same service call as before.
- [ ] Feature check: a test table from research.md 11.5 maps each feature to a path of keys. Scripted input reaches the service call of each feature with the fake runtime. No feature is missing.
- [ ] Back and Ctrl+C, parametrized over the screens of the table. B goes up one level. Ctrl+C goes up one level with the sentence. Ctrl+C in the hub asks to quit. End of input acts as in the table.
- [ ] `?` and `ayuda` on each screen of `HELP_BY_SCREEN` show a help text that passes `is_plain`.
- [ ] The wording audit v2 of Phase 12 passes on the new screens.
- [ ] The `require_model` test of Phase 11 passes.

Exit criteria: the section 4 phase rules pass. A demo journey with only Enter, numbers and "S/N" answers goes from an empty data root to a result.

Closes: G08, G22, G28, G32, G38, G49, G50, G51 (8 findings).
- G08: 11.1 uses "conversación". 11.4 decides "Tema de debate".
- G28: 11.1 proposes the step name "Qué piensa cada uno al empezar". 11.4 decides "Preparación". The sentence of G28 stays as the explanation of the step.
- G38: the effect of Ctrl+C does not change (research.md 11.5). The messages become one sentence each. Phase 15 completes the live debate text.

### Phase 14: Personality as words

Goal: the five personality parameters show as words by default. Each word maps to a fixed number range, so no precision is lost. The numbers stay behind "Ajustar con números". There, both ends show in plain words, and the matching word shows next to the number while the user changes it. The user edits a field by its number or its plain label.

Binding requirements:
R-SCL-1 By default, each of the four numeric parameters shows as one word of a 5-word scale, with the number in brackets. The style shows as a plain phrase.
R-SCL-2 Each word maps to a fixed range of numbers. The five ranges cover 0-10 with no gap and no overlap. A word selection sets the fixed value of its range. When the current value is already in the range of the selected word, the value does not change.
R-SCL-3 "Ajustar con números" shows both ends of each parameter in plain words, for example "0 = no se deja convencer nunca · 10 = cambia de opinión enseguida". It shows the matching word next to the number while the user types it.
R-SCL-4 The user edits a field by its number or its plain label. The English keys, `ok`, `q` and `entrevista` still work as hidden aliases. The column with the English keys is in "Opciones avanzadas".
R-SCL-5 A list field (values, red lines) takes one value per line. The separator `;` is still accepted.
R-SCL-6 The interview panel and the compare tables show the same words, with the number in brackets.
R-SCL-7 The stored values, `check_persona`, `PersonaIssue`, `save_reviewed`, the CLI and the LLM prompts do not change.

Word scales (decision A48). The ranges for the four numeric parameters are 0-1, 2-3, 4-6, 7-8 and 9-10. The fixed values are 0, 3, 5, 7 and 10:

| Parameter | Label | Words (in range order) | 0 end | 10 end | Line "Si lo subes" |
| --- | --- | --- | --- | --- | --- |
| `persuasibility` | "Se deja convencer" | nada · poco · normal · bastante · mucho | "0 = no se deja convencer nunca" | "10 = cambia de opinión enseguida" | "Si lo subes, cambia de idea con más facilidad." |
| `assertiveness` | "Cómo defiende su idea" | con mucha calma · con calma · normal · con firmeza · con mucha firmeza | "0 = cede y busca el acuerdo" | "10 = defiende su idea con mucha firmeza" | "Si lo subes, habla con más firmeza." |
| `verbosity` | "Cuánto habla" | muy poco · poco · normal · bastante · mucho | "0 = respuestas muy cortas" | "10 = respuestas muy largas" | "Si lo subes, da respuestas más largas." |
| `emotionality` | "Cómo razona" | solo con la cabeza · más con la cabeza · mitad y mitad · más con el corazón · solo con el corazón | "0 = solo datos y razones" | "10 = sobre todo sentimientos" | "Si lo subes, usa más los sentimientos que los datos." |

`argument_style`, label "Cómo convence": "1) con lógica" (`logical`), "2) con ejemplos de su vida" (`anecdotal`), "3) citando a quien sabe" (`authority`), "4) con valores y ética" (`ethical`).

New module `src/ui/scales.py` (pure, no I/O):
- `ParamScale`: `param`, `label_es`, `words` (5), `ranges` (5 pairs), `set_values` (5), `low_end_es`, `high_end_es`, `raise_hint_es`.
- `SCALES: dict[str, ParamScale]` and `STYLE_CHOICES: tuple[tuple[str, str], ...]`.
- `word_for(param, value) -> str`, `value_for_word(param, index, current) -> int`, `describe(param, value) -> str` (for example "poco (3)").

TUI changes:
- Review screen (`cast_screen.review_table` and `review_persona`, G21): a numbered list replaces the table with English keys. The order follows `REVIEW_FIELDS`:
  - "1) Nombre", "2) Quién es (tipo de persona)", "3) Cómo es (descripción)", "4) Lo que valora", "5) Cómo habla", "6) Lo que no acepta", "7) Su historia", "8) Se deja convencer", "9) Cómo defiende su idea", "10) Cuánto habla", "11) Cómo razona", "12) Cómo convence", each with its current value in words.
  - Then "13) Guardar", "14) Probar con preguntas", "15) Cancelar", "16) Opciones avanzadas".
  - The prompt: "Escribe el número de lo que quieres cambiar".
  - "Opciones avanzadas" shows the Phase 4 table with the English keys.
  - A value from the defaults shows "(valor inicial: confírmalo o cámbialo)".
- Parameter edit: the numbers 8-11 show the word list, for example "1) nada 2) poco 3) normal 4) bastante 5) mucho 6) Ajustar con números", the line "Si lo subes" and the current word. The number 12 shows `STYLE_CHOICES`.
- "Ajustar con números": it shows "<label>" and "<low_end_es> · <high_end_es>", then asks with the new `Prompter.ask_scaled_int(label, lo, hi, default, describe)`. In a TTY, the reader shows `describe(value)` in a bottom toolbar while the user types (for example "= bastante"). In plain mode, after a valid number, the prompter prints "7 = bastante".
- Issue text: `describe_issues` stays for the CLI. The TUI shows each `PersonaIssue` as "<label>: el valor <raw> no sirve. Elige una palabra o un número del 0 al 10." A missing field: "Falta <label>. Escríbelo antes de guardar."
- List fields (G27): "Escribe un valor por línea. Una línea vacía termina." A `;` in a line still splits it.
- `_edit_one_field` keeps its signature. The interview action `e` and the duplicate flow use the new screen.
- Interview (`interview_screen._draft_table`): "Se deja convencer · poco (3)" and the style phrase.
- Compare (`render.comparison_tables`): a parameter row shows "poco (3)" in column A and "bastante (7)" in column B.
- `Reader` protocol (`ui/input.py`): a new optional argument `toolbar: Callable[[str], str] | None`. `make_tty_reader` passes it to `session.prompt(bottom_toolbar=...)`. `input_reader` ignores it.

CLI: no change. `cast create`, `cast edit` and `cast review` keep the numbers 0-10 and the tokens `logical|anecdotal|authority|ethical` (research.md 11.5).

Test checklist (fake runtime only, no network):
- [ ] For each numeric parameter: each value 0-10 maps to exactly one word. The ranges have no gap and no overlap. Each fixed value is in its range.
- [ ] `value_for_word` keeps 6 when the word is "normal", and sets 3 for "poco" when the value is 6.
- [ ] Review screen with scripted input: "8" then "2" sets `persuasibility` 3 in the draft. The typed key `persuasibility` and a number still work. `ok`, `q` and `entrevista` still work. "13" saves through `save_reviewed`.
- [ ] "Ajustar con números" shows both ends. A value out of range asks again. The toolbar function gives the correct word for each value 0-10. Plain mode prints "7 = bastante".
- [ ] A list field: three lines give a list of three. "a; b" gives two items.
- [ ] Issue text: a plain sentence with the Spanish label and no English key.
- [ ] Interview table and compare tables: new golden text at width 100 with words and numbers.
- [ ] An edit through words that ends at the same value leaves `persona_hash`, the saved JSON and the priming prompt byte-identical.
- [ ] The CLI tests of `cast create` and `cast review` pass with no change.
- [ ] The wording audit v2 of Phase 12 passes on the review screen.

Exit criteria: the section 4 phase rules pass. The user can create, edit and save a persona with only numbers and words, and can reach each value 0-10 through "Ajustar con números".

Closes: G20, G21, G27 (3 findings).

### Phase 15: Debate key bar

Goal: the live debate has a Spanish key bar that is always visible. One key press starts an action. A key asks for each missing value with a numbered list. The typed commands stay, in Spanish and in English. The live panel uses plain words.

Binding requirements:
R-KEY-1 The bottom line of the live debate screen always shows exactly: "P Pausar · D Agregar un dato · G Preguntar a un personaje · V Votar ya · S Salir" (11.4). While the debate is paused, the first item shows "P Seguir" (decision A50).
R-KEY-2 A key acts on one press, without Enter, only when the command line is empty. The keys are not case-sensitive.
R-KEY-3 A key asks for each missing value with a numbered list or a plain question. The user never types a slug or a pair id.
R-KEY-4 The typed commands stay, in Spanish and in English. No command is removed.
R-KEY-5 `--plain` and a session without a TTY keep the typed command loop, with the Spanish aliases and no key bar.
R-KEY-6 The live panel and the status view use plain words (G40, G41). The detailed table stays behind the typed command `estado` or `status`.

Key actions:

| Key | Running | Paused | Questions |
| --- | --- | --- | --- |
| P | `Pause` | `Resume` | none |
| D | `Fact` | `Fact` | "Escribe el dato que oirán todos los personajes" (`ask_multiline`) |
| G | `Ask` | `Ask` | "¿A quién le preguntas?" with the numbered names, then "¿Qué le preguntas?" (`ask_multiline`) |
| V | `Vote` and `Resume` | `Vote` and `Resume` | "¿Pasar a votar ya?" (`confirm`) |
| S | exit choice | exit choice | "1) Salir (el debate se guarda como interrumpido)", "2) Cerrar el debate sin votar", "3) Volver al debate" |

The S choice keeps `close` reachable by key (decision A50). Choice 1 sends `Quit`. Choice 2 sends `Close` and `Resume`.

Typed command aliases. One table, `COMMAND_ALIASES` in `ui/plain.py`, that `parse_command` uses in both modes:

| English | Spanish |
| --- | --- |
| `pause` | `pausar`, `pausa` |
| `resume` | `seguir` |
| `step` | `paso` |
| `more` | `mas`, `más` |
| `fact` | `dato`, `hecho` |
| `ask` | `preguntar` |
| `status` | `estado` |
| `log` | `registro` |
| `vote` | `votar` |
| `close` | `cerrar` |
| `q` | `salir` |
| `help` | `ayuda` |

- `preguntar` or `ask` without a slug asks for the character with a numbered list, in both modes (G39). A typed slug still works.
- `mas` or `more` without arguments asks "¿Qué conversación quieres alargar?" with "1) <Nombre> y <Nombre>" and the other pairs, then "¿Cuántas intervenciones más? [2]".
- `DebateCompleter` offers the Spanish words first, then the English words.
- The help lists the Spanish word and, in a second column, "(también: pause)".
- The commands that are not on the bar (`paso`, `mas`, `estado`, `registro`, `cerrar`, `ayuda`) stay as typed words. The key `?` shows the help (decision A51).

How the keys coexist with the command line and the live panel (decision A49):
- The screen keeps the one `PromptSession` of Phase 4, with `patch_stdout(raw=True)` and the live panel in `bottom_toolbar`. The key bar is the last line of the toolbar. Thus the bar is always visible, and the output through `patch_stdout` does not change.
- A new `KeyBindings` object goes to `session.prompt(key_bindings=...)`. Each bar letter, in lower case and in upper case, has a binding with `eager=True` and the filter `Condition(lambda: get_app().current_buffer.text == "" and not screen.typing)`.
- Many typed commands start with a bar letter (`pausar`, `dato`, `votar`, `salir`, `step`, `status`). Thus Enter on an empty line, or the key `/`, sets `screen.typing`. The prompt changes to "orden> " for one command, and the filter is false. A leading `/` is removed before `parse_command`. After the command, the screen goes back to key mode.
- A key handler never reads input. It calls `event.app.exit(result=KeyAction(letter))`. The main loop of `DebateScreen.run` gets the result, asks the questions with the normal `Prompter` outside the prompt, sends the commands, and then calls `session.prompt` again. Thus only one prompt is active at a time.
- Ctrl+C keeps its path (`KeyboardInterrupt` from `session.prompt`).
- Prompt text in key mode: "Vuelta <r> de <max> · <estado> · pulsa una letra de la barra (Enter = escribir una orden): ". In typing mode: "orden> ".
- Options that this plan does not use:
  - A letter and Enter for each action: the end user must press one more key each time.
  - A full-screen `prompt_toolkit.Application`: it is a larger change with more risk on Windows consoles.
  - Function keys or Esc combinations: the end user cannot find them.
  - Bindings that act in a line with text: they break the typed commands.

Live panel and status (G40, G41), in `ui/render.py` and `debate_screen.show_status`:
- A row of the panel: "<Nombre> y <Nombre> · han hablado 2 y 3 veces de 5 · <Nombre> cambió de idea: antes a favor (70), ahora en contra (55)".
- Marks: "⚑ dijo algo que no acepta", "quiere terminar la conversación", "(se resistió a cambiar más)".
- Header: "Vuelta 2 de 3 · en marcha · espera: <Nombre>".
- `texts.DEBATE_STATE_ES` maps each record status to Spanish: `running` "en marcha", `paused` "en pausa", `voting` "votando", `completed` "terminado", `closed` "cerrado sin votar", `interrupted` "interrumpido", `failed` "no pudo seguir". `texts.DISCUSSION_STATE_ES`: `pending` "por empezar", `running` "hablando", `ended` "terminada". The engine phase values get a map of the same kind.
- `estado` and `status` print the detailed tables with the headers "Conversación · Intervenciones · Estado" and "Personaje · Postura actual", and with the Spanish states.
- Ctrl+C while running: "Pausé. Tu trabajo está guardado. Pulsa P para seguir o S para salir." This completes the Phase 13 row.
- First line of the screen: "El debate empezó. Usa las letras de la barra de abajo."

CLI: no subcommand change. `debate run` with `--plain` or `--no-input` accepts the Spanish aliases.

Test checklist (fake runtime only, no network). The screen uses the pipe-backed `session_factory` of Phase 4:
- [ ] "p" on an empty line sends `Pause` with no Enter. "P" does the same.
- [ ] While paused, "p" sends `Resume`, and the toolbar shows "P Seguir".
- [ ] "g", then the scripted "2" and a question, sends `Ask(<slug of the second character>, <text>)`. The list shows names only.
- [ ] "d" and a text send `Fact`. An empty text sends nothing and shows a message.
- [ ] "v" and "s" send `Vote` and `Resume`. "v" and "n" send nothing.
- [ ] "s" and "1" send `Quit`. "s" and "2" send `Close` and `Resume`. "s" and "3" send nothing.
- [ ] Enter on an empty line opens typing mode. "pausar" sends `Pause`, "/votar" sends `Vote`, "pause" sends `Pause`. The letters inside a typed word do not start key actions.
- [ ] Each Spanish alias gives the same `Command` as its English word (a table test on `parse_command`).
- [ ] `mas` without arguments asks for the conversation by number and sends `More(<pair>, 2)`.
- [ ] The last line of the toolbar is the exact bar text (golden at width 100). The default panel contains no `running`, no `R1-P1` and no slug.
- [ ] `estado` prints the detailed tables with Spanish states.
- [ ] `--plain`: the aliases work, `preguntar` without a slug asks by number, and no key bar text shows.
- [ ] Ctrl+C while running sends `Pause` and shows the sentence with the key hint.
- [ ] The Phase 4 debate screen tests with the English commands pass.
- [ ] The wording audit v2 of Phase 12 passes on the debate screen.

Exit criteria: the section 4 phase rules pass. A demo debate runs from the start to the vote with only the keys P, D, G, V, S, numbers and "S/N" answers.

Closes: G37, G39, G40, G41 (4 findings).
- G37: 11.1 proposes the bar "P pausar · S seguir · V pasar a votar · F decir algo a todos · N preguntar a uno · E estado · A ayuda · X salir". 11.4 decides the bar "P Pausar · D Agregar un dato · G Preguntar a un personaje · V Votar ya · S Salir". The words `seguir`, `estado` and `ayuda` stay as typed commands.

### G-finding coverage (Phases 10-15)

Each finding G01-G57 of research.md 11.1 has exactly one phase. No finding needs the web app. The items of research.md 11.3 are not findings of 11.1, and this plan does not implement them.

| ID | Severity | Phase | ID | Severity | Phase | ID | Severity | Phase |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| G01 | High | 10 | G20 | High | 14 | G39 | Medium | 15 |
| G02 | High | 11 | G21 | High | 14 | G40 | Medium | 15 |
| G03 | Medium | 10 | G22 | Medium | 13 | G41 | Medium | 15 |
| G04 | Medium | 11 | G23 | Medium | 12 | G42 | Medium | 12 |
| G05 | High | 10 | G24 | Medium | 12 | G43 | High | 12 |
| G06 | Medium | 11 | G25 | Medium | 12 | G44 | Medium | 12 |
| G07 | Low | 12 | G26 | Medium | 12 | G45 | Medium | 12 |
| G08 | High | 13 | G27 | Low | 14 | G46 | Medium | 12 |
| G09 | Medium | 12 | G28 | High | 13 | G47 | Medium | 12 |
| G10 | Medium | 12 | G29 | Medium | 12 | G48 | Low | 12 |
| G11 | High | 12 | G30 | High | 11 | G49 | Medium | 13 |
| G12 | Medium | 12 | G31 | Medium | 12 | G50 | Medium | 13 |
| G13 | Medium | 12 | G32 | Medium | 13 | G51 | Low | 13 |
| G14 | Medium | 12 | G33 | Medium | 12 | G52 | High | 12 |
| G15 | Medium | 12 | G34 | High | 12 | G53 | Medium | 12 |
| G16 | Medium | 12 | G35 | Medium | 12 | G54 | Medium | 12 |
| G17 | Medium | 12 | G36 | Medium | 12 | G55 | Low | 10 |
| G18 | High | 12 | G37 | High | 15 | G56 | Low | 12 |
| G19 | Medium | 12 | G38 | High | 13 | G57 | Low | 12 |

Totals: Phase 10: 4. Phase 11: 4. Phase 12: 34. Phase 13: 8. Phase 14: 3. Phase 15: 4. Web app (later): 0. The sum is 57. This is the same as the count in research.md 11.1 (15 High, 35 Medium, 7 Low). No finding is missing, and no finding is in two phases.

---

## 5. Cross-phase test strategy

- Unit tests per module, table-driven where the logic is rules (pairing, voting, enforcement, workspace status, check_persona).
- Engine tests use `DebateEngine` directly (no threads) for scheduling and prompts; `EngineRunner` tests use threads with `threading.Event`-controlled fake calls and `join(timeout=5)` (never `time.sleep` for synchronization).
- Every test runs against `data_root` in `tmp_path`. No test reads or writes the real `cast/`, `situations/`, `debates/`. Tests that need the real persona files copy them into `tmp_path` first (read-only access to the originals).
- The autouse `no_network` fixture makes any real SDK use fail loudly.
- Golden texts: store under `tests/golden/`, render with fixed console width 100 and `NO_COLOR=1`.
- Target: all logic modules (`domain`, `storage`, `engine`, `services`, `llm/parsing`, `llm/prompts`) at least 90% line coverage if `pytest-cov` is available; not a gate.

---

## 6. Do not

- Do not call the network or a real LLM in tests. No test may construct `opencode.Opencode`.
- Do not drop unknown persona fields (or unknown fields in any persisted file). Use `extra="allow"` and round-trip tests.
- Do not silently clamp or substitute persona parameters; report a `PersonaIssue`.
- Do not store a failed briefing, turn or vote as a real stance or as an abstention.
- Do not infer agreement, stance or red-line crossings from free text with heuristics; use the protocol fields.
- Do not add automatic summaries (no `Session.compact()`, no summarizer calls) and do not give an agent another discussion's transcript.
- Do not delete or rewrite legacy files (`opinions.json`, `debates/*.json`, `brief.md`, `private/*.md`); migration is additive and idempotent.
- Do not modify `research.md`, `.ai/`, or the real runtime data in `cast/`, `situations/`, `debates/` during development (they are git-ignored user data).
- Do not commit, push, tag or open PRs unless the human asks. Never add AI attribution to commits; use conventional commit messages if asked to commit.
- Do not rename the `src` package or change the opencode agent config injection in `build_config` (it avoids the HTTP 400 described in `opencode_client.py`).
- Do not use the SDK async client or asyncio; do not share one LLM session between threads.
- Do not print or read stdin outside `src/ui/`; engine and services report via events, return values, exceptions and callbacks.
- Do not translate user-facing Spanish text to English, and do not write code identifiers or comments in Spanish.
- Do not use `time.sleep` for test synchronization; do not leave temp files outside `tmp_path`/`<data_root>/tmp`.
- Do not add `textual` or other UI libraries beyond `rich` and `prompt_toolkit`.
- Do not start a phase before the previous one is green and runnable.
- Do not store an interview as a debate, a run, a briefing or an event. Do not save an interview log unless the user asks for it.
- Do not let an interview write a persona file. Only `services.cast.save_reviewed` saves a persona from the TUI.
- Do not give an interview the private text, the briefing or the opinion of a different agent.
- Do not send a relation to its target or to a third agent. Do not put relations in priming, ask or vote prompts.
- Do not change the prompt text of a situation without relations. Its prompts stay byte-identical.
- Do not let an LLM relation proposal replace a relation that the user set.
- Do not rewrite a run snapshot (personas or relations) after the run exists.
- Do not copy runs, debates or `opinions.json` when you duplicate a situation. Do not overwrite an existing slug when you duplicate.
- Do not write a file or start a runtime when you compare debates.
- Do not put template text in Python code. Do not add role mechanics to the engine for templates.
- Do not apply the template gap check (`[[`) to a situation without a `template` field.
- Do not remove a feature, a command, a flag, a CLI subcommand or a key shortcut when you simplify a screen. Move it behind "Más opciones" or "Opciones avanzadas", or keep it as a hidden alias.
- Do not show CLI commands, flags, environment variables or English field keys in default TUI text. Also do not show JSON, SDK, PATH, a file name, a slug or an id there. Put the technical text behind "Detalles técnicos" or "Opciones avanzadas".
- Do not block the app when the model does not respond. Only warn. Do not stop an action that does not need the model.
- Do not rename CLI subcommands, flags, files, folders, JSON fields, enum values or code identifiers for the on-screen renames. The renames are "Tema de debate", "Personajes" and "Preparación".
- Do not change the CLI output or the `--plain` error messages for the plain-language layer. Only the argparse group titles (G07) and the replay text (G42) change.
- Do not change the text of an existing LLM prompt in Phases 10-15. The only new prompt is `HEALTH_CHECK_PROMPT`.
- Do not store a key, a token or a password in a file of the app, and do not write one to the log.
- Do not put launch logic in a launcher. Do not let a launcher resolve dependencies (only `uv run --frozen`), download an installer, or change the developer `.venv`.
- Do not show a time estimate for a model job.
- Do not ask the user to type a slug or a pair id in the default path.
- Do not add a separate guided mode or a second UI for the same flow.
- Do not add length presets to the debate settings.
- Do not let a key-bar letter act when the command line has text. Do not read input inside a `prompt_toolkit` key handler.
- Do not change the effect of Ctrl+C on a screen. Change only its message.
- Do not run `uv`, `opencode`, a launcher script or a real editor in tests. Test the launchers only with static checks.

---

## 7. Decisions taken by this plan where research.md is silent or ambiguous

| ID | Topic | Decision |
| --- | --- | --- |
| A1 | Pairing by opposing stance is "Proposed, not yet confirmed" in research.md section 8 | Implemented as the only strategy, with a repeat penalty; isolated in `pairing.py` so a different weight function is a one-file change. Confirm with the user. |
| A2 | Section 8 lists "Requirement: summarize old turns ... to control context cost" next to "DECIDED: no automatic summaries" | No summaries of any kind. Cost is controlled by deltas only, protocol sent once, facts delivered once. Confirm with the user. |
| A3 | How a red-line crossing is detected | Agent self-report field `red_line` in the turn JSON, flagged to the moderator. No LLM judge call (cost) and no text heuristics. |
| A4 | How assertiveness enters pairing | Opener choice plus a small balance term in the pair weight. |
| A5 | Persuasibility cap formula | Signed score, `|Δ| ≤ 4 + 4·p` per turn; flips need crossing 0. |
| A6 | Verbosity formula | `300 + 120·v` characters; one corrective retry, then truncate at a sentence end and flag. |
| A7 | Plenary default | Off. |
| A8 | `ask` visibility | Private to the asked agent and the moderator; does not count as a turn; no stance change. |
| A9 | Quorum at exactly half | Quorum met (rule is "fewer than half" -> `sin quorum`). |
| A10 | Outcome for `q`/crash | Status `interrupted`, outcome `None` ("sin resultado"); not one of the five labels. |
| A11 | Briefing review | Not blocking: the workspace suggests it; starting a debate with unreviewed briefings asks for confirmation. |
| A12 | Resume after process exit | Not supported (sessions die with the opencode server); re-run instead. |
| A13 | Snapshot granularity | One persona snapshot per run; debates embed full copies for replay. |
| A14 | Fallback multiline terminator | `.fin` line (plus Ctrl+Z/Ctrl+D), so a pasted `EOF` line no longer truncates. |
| A15 | Interview transcript | DECIDED (accepted by the human, 2026-12-13). Not saved by default. On `g) Guardar registro` the app writes a short log to `<data_root>/interviews/<persona-slug>/<interview-id>.json`. The log is outside `cast/` (only persona files) and outside `situations/` (an interview counts toward nothing). |
| A16 | How the interview shows whether the params and red lines show | DECIDED (accepted by the human, 2026-12-13). No LLM judge and no text heuristics. The UI shows the answer length against the verbosity limit, the self-reported `red_line`, and the params and red lines next to the answer. The user judges. |
| A17 | Persona source of an interview | DECIDED (accepted by the human, 2026-12-13). The current draft, with unsaved edits, not a run snapshot. |
| A18 | Interview context | DECIDED (accepted by the human, 2026-12-13). Off by default. When on: brief, own private text, own briefing of the current run (only `status="ok"`) and, from Phase 6, own relations. |
| A19 | Interview limits | DECIDED (accepted by the human, 2026-12-13). With context: the situation `debate_defaults`. Without context: `DebateConfig()`. |
| A20 | Relation shape | DECIDED (accepted by the human, 2026-12-13). Directed only. A fixed kind list (`trusts`, `distrusts`, `boss_of`, `reports_to`, `ally`, `rival`, `other`) plus a free note of at most 300 characters. For `ally` and `rival` the UI offers to create the inverse relation. |
| A21 | Place of relations in the workspace | DECIDED (accepted by the human, 2026-12-13). Step 3 Briefing, next to `o) Fijar opiniones`, because both are set before the run. |
| A22 | When a relation reaches the holder | DECIDED (accepted by the human, 2026-12-13). In the first-turn prompt of each discussion with that partner, again if they meet in a later round. In the plenary, once, the first time that partner speaks. |
| A23 | Relation edit after a run | DECIDED (accepted by the human, 2026-12-13). The run becomes stale (`Run.relations_hash` differs), and the workspace suggests a re-run. The snapshot never changes in place. This plan does not change overrides: they stay outside the run and do not make it stale (section 0.0). |
| A24 | Input of the LLM relation proposal | DECIDED (accepted by the human, 2026-12-13). The brief plus name, archetype and values of each agent. No private text. |
| A25 | `params_reviewed` of a persona clone | DECIDED (accepted by the human, 2026-12-13). False on the draft. The TUI review save sets it to True. The CLI `cast duplicate` saves it unreviewed, as `cast generate` does. |
| A26 | Content of a situation clone | DECIDED (accepted by the human, 2026-12-13). All `private/*.md`, `overrides.json` and `relations.json` as they are, with inactive entries. The copy is built in `<data_root>/tmp/` and moved with one `os.replace`. |
| A27 | LLM in a duplicate | DECIDED (accepted by the human, 2026-12-13). No LLM call. The user changes values field by field in the review flow ("más terco" means a lower persuasibility, set by the user). |
| A28 | Compare scope | DECIDED (accepted by the human, 2026-12-13). Exactly two v2 debates of one situation. Legacy debates are refused. By default only the rows that differ show. |
| A29 | Place of the compare logic | DECIDED (accepted by the human, 2026-12-13). A pure function in `engine/compare.py`, next to `engine/replay.py`. The service only loads the records. |
| A30 | Template source | DECIDED (accepted by the human, 2026-12-13). Built-in package data only. User templates in the data root are not part of Phase 9. |
| A31 | Template roles | DECIDED (accepted by the human, 2026-12-13). The app does not store the role assignment and does not send it to any prompt. Roles only guide the picker and the propose flow. |
| A32 | Template default values | DECIDED (accepted by the human, 2026-12-13). The values in the Phase 9 table. |
| A33 | Template gap marker | DECIDED (accepted by the human, 2026-12-13). `[[texto]]`. The Situación step checks it only for situations with `template` set. |
| A34 | Owner decisions of research.md 11.4 | DECIDED by the owner (2026-12-13). This plan applies them as written and does not propose them again. The installer person sets up the model access one time, with a setup assistant and "Probar conexión". On a failure the text says "Pide ayuda a quien te lo instaló". The app works on Windows, macOS and Linux with `uv` and three thin launchers. The two Windows-only points (editor, error text) get a fix. The parameters show as word scales, with "Ajustar con números". The screen shows "Tema de debate" and Tema → Personajes → Preparación → Debate → Resultado, and the CLI, files and code keep their names. The live debate has the Spanish key bar. The debate settings have no length presets. The app asks for the private texts one by one. The example characters are in Spanish (DONE). Export stays `.md` only. The start check only warns. There is one guided mode with `m`. No time estimate shows. |
| A35 | Location of the user settings | DECIDED (accepted by the human, 2026-12-13). `<data_root>/settings.json`, git-ignored with `/settings.json`. Read order: CLI flag > environment variable > file > default. The file holds no secret. Rejected: a per-user folder (`%APPDATA%`, `~/Library/Application Support`, `$XDG_CONFIG_HOME`), because the tests and a portable copy need one data root. |
| A36 | Model credentials | DECIDED (accepted by the human, 2026-12-13). The assistant runs `opencode auth login`, and `opencode` keeps the credentials in its own store. The app stores only the model id. Rejected: an API key in `settings.json` sent through the injected config, because the app would then hold a secret. |
| A37 | Environment of the launchers | DECIDED (accepted by the human, 2026-12-13). `UV_PROJECT_ENVIRONMENT=.venv-simulador`. The developer `.venv` and its `pip install -e ".[dev]"` workflow stay. Rejected: one shared `.venv`, because a `uv` sync can remove the packages of the `dev` extra. |
| A38 | Dependency pins | DECIDED (accepted by the human, 2026-12-13). Commit `uv.lock` and `.python-version` (3.13). Launchers use `uv run --frozen`. `pyproject.toml` keeps its ranges (`opencode-py>=0.8.0,<0.9`). New `[project.scripts] simulador = "src.launch:main"`. |
| A39 | Installation of `uv` and `opencode` | DECIDED (accepted by the human, 2026-12-13). The installer person installs both tools one time, with `LEEME.txt`. A launcher never downloads or runs an installer. When `uv` is missing, the launcher shows a plain message. Rejected: a launcher that runs the remote `uv` install script, because it runs remote code that the installer person does not see. |
| A40 | Desktop shortcut (G05) | DECIDED (accepted by the human, 2026-12-13). Phase 10 does not make a shortcut. `LEEME.txt` tells the installer person how to make one by hand. |
| A41 | Exit code of `launch.main` | DECIDED (accepted by the human, 2026-12-13). With no arguments it returns 0 after a normal exit, after Ctrl+C and after a crash that it showed. A non-zero code from `uv run` then means that `uv` or Python did not start. With arguments it returns the CLI code. |
| A42 | System editor on macOS and Linux | DECIDED (accepted by the human, 2026-12-13). macOS `open -e` (TextEdit) and Linux `xdg-open`, with a `.txt` temp file. Both return at once, so the app asks for Enter after the user saves. Rejected: a list of desktop editors with their own wait flags, because there is no common flag. |
| A43 | Start check | DECIDED (accepted by the human, 2026-12-13). One real `one_shot` call per TUI start, in a background thread. No check in demo mode, in `--plain`, without a TTY, in CLI subcommands, or when `start_check` is false. After the check, the state follows the last real model result. |
| A44 | Automatic start of the setup assistant | DECIDED (accepted by the human, 2026-12-13). It opens by itself only until it is done or skipped. "Saltar" writes `setup_skipped_at`, so the end user does not see it again. It stays available in Ajustes and as `setup`. |
| A45 | Data folder in Ajustes | DECIDED (accepted by the human, 2026-12-13). The form shows the folder and "Abrir la carpeta", but it does not change it, because `settings.json` is in that folder. `--data-root` and `ARGSIM_HOME` stay in "Opciones avanzadas". |
| A46 | Form of address in the screen text | DECIDED (accepted by the human, 2026-12-13). All screen text uses tú, the form the app already uses ("¿Cómo empiezas?"). The owner strings in research.md 11.4 were changed from voseo to tú ("Pide ayuda a quien te lo instaló", "¿A quién le preguntas?"). No voseo in any user-facing text. |
| A47 | Confidence words | DECIDED (accepted by the human, 2026-12-13). Gender-neutral phrases: "con bastante seguridad (70)" in place of "bastante segura (70)", because the app does not know the gender of a character. Five bands of 20 points. |
| A48 | Word scale ranges | DECIDED (accepted by the human, 2026-12-13). Ranges 0-1, 2-3, 4-6, 7-8, 9-10. Fixed values 0, 3, 5, 7, 10. The words and the end texts of the Phase 14 table. |
| A49 | Keys and the command line | DECIDED (accepted by the human, 2026-12-13). A key acts at once only on an empty line. Enter on an empty line, or `/`, opens the typed command line for one command. A key handler exits the prompt with a token, and the main loop asks the questions. |
| A50 | P and S keys | DECIDED (accepted by the human, 2026-12-13). While paused, the bar item reads "P Seguir", and P resumes. S opens a choice with three items: leave, "Cerrar el debate sin votar", go back. |
| A51 | Commands not on the bar | DECIDED (accepted by the human, 2026-12-13). `paso`, `mas`, `estado`, `registro`, `cerrar` and `ayuda` stay as typed words. The key `?` shows the help. |
| A52 | Numbers in the hub | DECIDED (accepted by the human, 2026-12-13). At the top level of the hub a number selects a menu item. A topic opens by number inside "Seguir con un tema que ya tengo". A typed slug still opens a topic directly. |
| A53 | Error translation | DECIDED (accepted by the human, 2026-12-13). `AppError` gets `code`, `details` and `params`. `message_es` does not change, and the CLI prints it. An `InvalidInput` or `Conflict` without a code shows its message only when it passes `is_plain`. Otherwise the TUI shows the generic sentence. |
| A54 | Export file name in the TUI | DECIDED (accepted by the human, 2026-12-13). The TUI writes a readable name, for example `debate-mi-reunion-2026-12-13-1015.md` (slug of the title, local date and time, a suffix on a collision). The CLI `--export md` keeps `<debate-id>.md`. |
| A55 | Long wait line | DECIDED (accepted by the human, 2026-12-13). Not in Phases 10-15. A line such as "Está tardando más de lo normal" after a fixed time is not a time estimate, but it needs a limit. The human can add it later. |
| A56 | Replay text change (G42) | DECIDED (accepted by the human, 2026-12-13). `engine/replay.py` is shared, so the new event text also shows in the CLI `debate replay` and in `--plain`. The golden texts change. |
| A57 | Workspace text for the TUI | DECIDED (accepted by the human, 2026-12-13). Services keep `label_es` and `reason_es` for the CLI, and add `reason_key`, `reason_params` and `Action.params`. The TUI makes the plain text with the character names. |
