# Plan: argumentsimulator

Feature: `FEAT-0001-initial` — "start the project following the research.md".
Branch: `feat/initial` (branch from the current `HEAD` at `ee8f446`).
Delivery: work-unit commits, one per step, tests and docs alongside the behaviour. Chained PRs if the branch passes ~400 authored changed lines. No push, no PR, no merge without the human.
Test runner: `pytest` inside `.venv` (`python -m pytest -q`). Contingency: if `pytest` cannot be installed in the environment, every test step falls back to `unittest.TestCase` run with `python -m unittest discover -s tests -v`; the step records which runner it used.

## Objective

Make the project startable, testable and coherent: a repeatable local tool that takes a situation from brief to a saved, replayable debate, driven by a five-step pipeline instead of a flat menu, with the debate model the research closed in §8 and §9 (private pair discussions, automatic pairing, current stance in the prompt, code-enforced personality parameters, explicit voting, exact replay).

Done means: a fresh clone can install, run `python -m src`, walk Situation → Cast → Briefing → Debate → Result, run a debate against the real opencode runtime or a fake one, and get a saved record that replays without the LLM.

## Requirements

`research.md` defines **no numbered requirement identifiers**. It is an audit ("Status: analysis only") whose requirements live as prose decisions in §8 and §9 and as findings in §3, §5 and §6. This plan therefore introduces **no invented requirement identifiers** from that numbering scheme; the stage rule that the plan must not carry identifiers `research.md` does not define is respected by carrying none at all.

Instead every requirement below has its own `RQ-nn` identifier, derived from `research.md` and frozen here. Each one is phrased as an observable assertion, and each cites the `research.md` anchor it comes from, so a reader can walk back to the source. Steps (see `## Steps`) cite `RQ-nn` only.

Harness and hygiene (from §6, §7.1)

- `RQ-01` — `python -m pytest -q` runs the suite from `.venv` and reports results without network access or a live LLM.
- `RQ-02` — The current behaviour of the pure logic (model normalization, JSON extraction, speaker selection, outcome aggregation, persistence round-trip, record lookup) is pinned by tests before any refactor touches it.
- `RQ-03` — `python -m src --help` runs the CLI and exits 0.
- `RQ-04` — Engine and runtime diagnostics go through `logging` (levels, file sink), and no engine module prints to stdout for diagnostics.
- `RQ-05` — `README.md` states install, first run, the five pipeline steps, the `OPENCODE_MODEL` variable and where records are saved.

Security and robustness (from §5)

- `RQ-06` — Every user-supplied name or slug that becomes a path component is slugified and resolved inside its root; a traversal attempt (`..`, absolute path, drive letter) is rejected with a clear error and writes nothing.
- `RQ-07` — Model and human text rendered into the markdown transcript is escaped, so `|`, newlines and backticks cannot break the tables.
- `RQ-08` — `find_latest_record` matches the exact situation prefix, so situation `a` never resolves to `a_b_….json`.
- `RQ-09` — Two saves in the same second produce two files; neither overwrites the other.
- `RQ-10` — `render_transcript` tolerates a vote whose slug is absent from the persona map and still returns a document.
- `RQ-11` — One corrupt JSON file in `cast/`, `opinions.json` or a saved record is skipped with a warning and does not abort the command.
- `RQ-12` — The `count` argument is bounded, and an out-of-range persona parameter produces a visible warning instead of a silent substitution.
- `RQ-13` — A missing `brief.md` reports itself (not a replay error), and a replay path outside the records root is rejected before reading.
- `RQ-14` — Ctrl+C during situation setup and in the hub preserves what the user already typed and returns to the previous level; `KeyboardInterrupt` is never treated as EOF-and-quit.
- `RQ-15` — The SDK import guard catches `ImportError` only, other import failures surface, and the dead `private_knowledge` read in the briefing path is gone.

Personality (from §9 "Personality parameters")

- `RQ-16` — `Persona` carries `persuasibility`, `assertiveness`, `verbosity`, `emotionality` (0–10) and `argument_style` (logical, anecdotal, authority, ethical), all validated.
- `RQ-17` — The four personas already in `cast/` keep their hand-set values through load, validation and re-save.
- `RQ-18` — A persona file lacking the new parameters loads with defaults 5 and `logical` and is marked as defaulted/unreviewed, visibly, until it is saved after review.
- `RQ-19` — A free description of a character produces an LLM proposal for every field and parameter, which the user reviews field by field; invalid values warn and are not silently replaced.
- `RQ-20` — Code enforces the parameters: `persuasibility` caps the confidence delta per turn, `verbosity` caps argument length, and a turn that crosses a red line is flagged for the moderator.
- `RQ-21` — `assertiveness`, `emotionality` and `argument_style` appear in the turn prompt and take part in pairing.

Cast and situation workspace (from §9 "Characters and predefined opinions")

- `RQ-22` — One Cast screen exposes generate, create by hand and edit.
- `RQ-23` — Creating a situation can pick personas that already exist in the global cast; private text and per-situation opinion are not carried over.
- `RQ-24` — Each situation stores a snapshot of the personas it used; a later persona edit changes neither an old situation nor its replay.
- `RQ-25` — A situation can fix, per character, any subset of stance, confidence and opinion text before the briefing; the LLM fills only the empty parts and respects the fixed ones.
- `RQ-26` — After the briefing and before the debate, each agent's opinion can be reviewed and edited.
- `RQ-27` — A re-run keeps brief, private text and overrides, takes the current personas, rebuilds the briefings and saves a new debate without deleting the old one.

Debate model (from §8)

- `RQ-28` — A debate consists of private pair discussions with their own transcript; an exchange is visible only to its two participants and to the moderator.
- `RQ-29` — Code forms the discussions automatically, pairing by opposing stance, with a setting to fall back to sequential pairing.
- `RQ-30` — Discussions are always pairs; with an odd count one agent waits, and the waiting agent rotates so nobody waits twice in a row.
- `RQ-31` — Each discussion lasts at least 5 turns per agent by default (configurable), and the moderator can grant extra turns to a running discussion.
- `RQ-32` — A discussion ends early only when both agents set `wants_to_end` in consecutive turns; code never infers agreement from text.
- `RQ-33` — An optional plenary round, where all agents speak together, can run before the vote; it is a per-debate setting and is off by default.
- `RQ-34` — The moderator can pause or stop the debate, step turn by turn, and contribute a fact or a question at any time.
- `RQ-35` — Old turns of a discussion are compacted in the agent's session context, so five-plus turns per discussion do not grow history without bound.
- `RQ-36` — The turn prompt carries the current stance and confidence (not the initial ones), the unseen part of that discussion, and the facts and questions raised; it does not re-send the protocol block every turn.
- `RQ-37` — Engine events (turn started, turn finished, stance changed, error, fact, question) are stored and can be rendered as a log and replayed.

Voting and termination (from §8, §4)

- `RQ-38` — The vote reports an explicit label: `a favor`, `en contra`, `empate`, `sin quorum` or `cerrado`; a failed call is recorded as a failure, never as an abstention.
- `RQ-39` — A confidence-weighted tally is reported beside the plain majority, and the vote prompt includes the facts and the discussion content.
- `RQ-40` — A debate has a maximum-rounds setting and proposes the vote when no stance changed during a whole round.

Persistence and replay (from §3 L11, §4.2)

- `RQ-41` — The saved record carries facts, briefings, events, discussions and settings, so a replay shows exactly what happened without the LLM.
- `RQ-42` — A record saved by the current code still loads with sensible defaults.

Experience (from §9)

- `RQ-43` — The app always shows the five pipeline steps with done/pending/blocked (and why) and exactly one suggested next action.
- `RQ-44` — Edit, list and replay live in a tools submenu outside the pipeline.
- `RQ-45` — Multiline input opens the user's editor with the `EOF` block as fallback; every prompt supports back and cancel; overwrites are confirmed; Ctrl+C goes up one level and loses nothing.
- `RQ-46` — Every LLM call shows a status line with elapsed time and `n/N`.
- `RQ-47` — The debate screen shows one row per discussion (names, turn count, state, last stance movement), an event log and the prompt state; commands are `pause`, `resume`, `step`, `more <pair> [n]`, `fact`, `ask`, `status`, `help`, `vote`, `close`, `q`.
- `RQ-48` — Wording is unified (`moderador`, `cast`, Spanish tags), tables align with accents, and accented stdin works on Windows.

## Steps

One implement run per step. "Failing test first" is mandatory in every step that changes behaviour; the step that intentionally changes a pinned behaviour owns the update of its characterization test. `.venv\Scripts\python.exe` is the interpreter; `python` below means it.

### T01 — Harness
- Requirements: `RQ-01`, `RQ-03`.
- Files: `pyproject.toml` (new; package metadata, `opencode-py>=0.8.0,<1`, `pydantic>=2.0,<3`, dev extra `pytest`, `requires-python = ">=3.10"`), `.gitignore` (extend: `.pytest_cache`, `*.egg-info`, `runs/`, `tmp/`), `src/__main__.py` (new; delegates to `src.main.main`), `tests/__init__.py` (new), `tests/test_harness.py` (new), `README.md` (new, install section only).
- Done when: `python -m pytest -q` collects and passes `tests/test_harness.py`, whose cases assert `python -m src --help` exits 0 and `import src.main` exposes `main`. Install `pytest` into `.venv` as part of the step and paste the real output.

### T02 — Pin the model layer
- Requirements: `RQ-02`.
- Files: `tests/test_models.py` (new), `tests/conftest.py` (new; shared fixtures only).
- Done when: the suite pins lenient normalization of LLM payloads (stance aliases, confidence clamping, missing keys), `Persona` validation as it behaves today (including the silent `persuasibility` substitution, marked as known-broken with the step that fixes it) and `Stance` defaults; `python -m pytest -q` passes with the pinned assertions.

### T03 — Pin the engine and persistence seams
- Requirements: `RQ-02`.
- Files: `tests/test_opencode_client.py` (new), `tests/test_debate.py` (new), `tests/conftest.py` (edit; fake runtime protocol and a temp-directory fixture).
- Done when: tests pin JSON extraction from fenced/prose-wrapped model output, `next_speaker` order, `aggregate_outcome` labels, transcript rendering and a save/load round-trip; current defects (`find_latest_record` prefix match, second-resolution collisions, `KeyError` on a missing vote slug) are pinned as `xfail(strict=True)` with the step that fixes each; suite passes.

### T04 — Path safety
- Requirements: `RQ-06`.
- Files: `src/paths.py` (new; `slugify`, `safe_component`, `safe_join` with `is_relative_to`), `src/main.py`, `src/cast_generator.py`, `src/briefing.py`, `src/debate.py`, `tests/test_paths.py` (new).
- Done when: `pytest` cases show `..`, `a/../../b`, `C:\x` and absolute inputs are rejected with a typed error and no file written, and that every current path-building call site routes through `src/paths.py` (assert by import and by a traversal attempt per command).

### T05 — Markdown escaping
- Requirements: `RQ-07`.
- Files: `src/markdown.py` (new; `escape_cell`, `escape_block`), `src/debate.py` (renderer uses it), `tests/test_markdown.py` (new).
- Done when: a rendered transcript built from text containing `|`, `\n`, backticks and a leading `#` still parses as a table with the expected column count; test asserts row count and cell content.

### T06 — Record lookup and save names
- Requirements: `RQ-08`, `RQ-09`.
- Files: `src/debate.py`, `tests/test_debate.py` (edit; drop the two `xfail` markers this step fixes).
- Done when: `a_2026….json` and `a_b_2026….json` coexist and `find_latest_record("a")` returns the `a_…` file; two saves inside the same second yield two distinct paths that both load.

### T07 — Tolerant loading and transcript robustness
- Requirements: `RQ-10`, `RQ-11`.
- Files: `src/debate.py`, `src/briefing.py`, `src/cast_generator.py`, `tests/test_debate.py` (edit), `tests/test_briefing.py` (new; uses the fake runtime).
- Done when: a corrupt `cast/*.json`, a corrupt `opinions.json` and a corrupt record each produce a warning and skip, commands still complete, and `render_transcript` returns a document when a vote slug is missing (the `xfail` from T03 is removed).

### T08 — CLI validation and honest errors
- Requirements: `RQ-12`, `RQ-13`.
- Files: `src/main.py`, `src/hub.py`, `src/ui.py` (warning helper), `tests/test_main_cli.py` (new; `capsys` over `main()`).
- Done when: `count` above/below bounds exits non-zero with a message and writes nothing; a persona payload with `persuasibility: 99` prints a warning and is not silently changed; a missing `brief.md` message names the file; `--replay ..\..\etc\passwd` is refused before any read.

### T09 — Interrupts preserve state
- Requirements: `RQ-14`.
- Files: `src/main.py`, `src/hub.py`, `src/table.py`, `tests/test_main_cli.py` (edit).
- Done when: a simulated `KeyboardInterrupt` during situation setup writes the draft under `situations/<slug>/` and reports where it stopped; a `KeyboardInterrupt` in the hub returns to the menu (loop continues) and only an explicit quit exits; both asserted by tests that raise the exception from a patched input.

### T10 — Runtime import and dead code
- Requirements: `RQ-15`.
- Files: `src/opencode_client.py`, `src/briefing.py`, `tests/test_opencode_client.py` (edit).
- Done when: a test injects a non-`ImportError` import failure and sees it propagate, an `ImportError` still yields the friendly message, and the briefing path no longer reads `private_knowledge` from the model payload (assert the parsed payload keys the code reads).

### T11 — Persona parameters
- Requirements: `RQ-16`, `RQ-12`.
- Files: `src/models.py`, `src/ui.py`, `tests/test_models.py` (edit; replace the known-broken pin), `tests/test_personas_validation.py` (new).
- Done when: valid values load; `assertiveness: 11`, `argument_style: "poetic"` and `verbosity: -1` each produce a warning and are clamped/ignored explicitly (documented choice asserted by the test), never silently replaced; defaults are 5 and `logical`.

### T12 — Persona store
- Requirements: `RQ-17`, `RQ-18`.
- Files: `src/personas.py` (new; load-all, save, defaults detection, corrupt skip), `src/main.py`, `src/cast_generator.py`, `src/hub.py` (calls moved), `tests/test_personas.py` (new).
- Done when: the four files in `cast/` load, dump and re-load with identical values (test reads the real files read-only); a file without the new keys loads 5/`logical` with a `parameters_defaulted` flag that the review/save path clears.

### T13 — Character description to proposal
- Requirements: `RQ-19`.
- Files: `src/cast_generator.py`, `src/hub.py`, `src/ui.py`, `tests/test_cast_generator.py` (new; fake runtime).
- Done when: given a free description, the generator returns a fully populated proposal; the review loop accepts per-field edits via a patched input sequence and saves the edited values; an invalid edited value warns and re-asks instead of substituting.

### T14 — Pipeline state
- Requirements: `RQ-43`.
- Files: `src/pipeline.py` (new; step status, blocked reasons, next action), `tests/test_pipeline.py` (new).
- Done when: for a situation directory in each partial state (no brief, brief only, brief plus 2 private files, cast snapshot, briefings, a saved debate) the model reports the expected per-step status and exactly one next action, asserted table-driven.

### T15 — Cast snapshot and picker
- Requirements: `RQ-23`, `RQ-24`.
- Files: `src/pipeline.py`, `src/main.py`, `src/personas.py`, `tests/test_pipeline.py` (edit), `tests/test_main_cli.py` (edit).
- Done when: creating a situation with existing slugs copies those persona files into `situations/<slug>/cast/`; editing `cast/alvaro.json` afterwards leaves both the snapshot and a rendered replay unchanged (asserted byte-for-byte on the snapshot and on the replay text).

### T16 — Per-situation overrides
- Requirements: `RQ-25`.
- Files: `src/models.py` (override model), `src/briefing.py`, `src/pipeline.py`, `tests/test_briefing.py` (edit).
- Done when: with `stance` fixed and confidence empty, the briefing keeps the fixed stance and takes the model's confidence; with all three fixed, the fake runtime records zero calls for that agent; an override for an unknown slug is refused.

### T17 — Briefing review and re-run
- Requirements: `RQ-26`, `RQ-27`.
- Files: `src/main.py`, `src/pipeline.py`, `src/briefing.py`, `tests/test_main_cli.py` (edit), `tests/test_pipeline.py` (edit).
- Done when: after a briefing, an edit is persisted and the debate reads the edited opinion; a re-run on a situation with one saved debate produces a second record, both listed, with brief/private/overrides unchanged and personas taken from the current global cast.

### T18 — Record v2 models
- Requirements: `RQ-41`, `RQ-42`.
- Files: `src/models.py`, `src/debate.py` (legacy loader), `tests/test_models.py` (edit), `tests/test_debate.py` (edit; add a fixture of a v1 record produced by today's code).
- Done when: a `schema_version: 2` record round-trips with facts, briefings, events, discussions and settings; the captured v1 fixture loads with defaults and renders; a v2 record missing an optional block loads.

### T19 — Pairing
- Requirements: `RQ-29`, `RQ-30`.
- Files: `src/engine.py` (new; pairing only in this step), `tests/test_engine_pairing.py` (new).
- Done when: four agents with stances `a favor`, `en contra`, `a favor`, `en contra` pair opposites; ties resolve deterministically by slug; five agents leave exactly one waiting and a second round leaves a different one; `pairing="sequential"` pairs by slug order.

### T20 — Turn schedule and moderator control
- Requirements: `RQ-31`, `RQ-32`, `RQ-34`.
- Files: `src/engine.py`, `src/models.py` (settings), `tests/test_engine_schedule.py` (new).
- Done when: a discussion stops at `min_turns_per_agent`, continues after `more`, ends early only after two consecutive `wants_to_end` turns (one flag alone does not end it), `step` advances exactly one turn, and `pause` stops advancing until `resume` — all asserted against the fake runtime call log.

### T21 — Discussion transcript and prompt builder
- Requirements: `RQ-35`, `RQ-36`.
- Files: `src/transcript.py` (new; per-discussion delta and compaction), `src/opencode_client.py`, `src/table.py`, `tests/test_transcript.py` (new), `tests/test_opencode_client.py` (edit).
- Done when: the second turn of an agent contains only what it has not seen plus an unchanged digest of its own earlier positions; the prompt carries the current stance, not the initial one; the protocol block appears once per session, not per turn; a 12-turn discussion keeps the prompt under a bounded length asserted against a constant.

### T22 — Events
- Requirements: `RQ-37`.
- Files: `src/engine.py`, `src/models.py`, `src/ui.py`, `tests/test_engine_events.py` (new).
- Done when: a scripted discussion emits ordered events (`turn_started`, `turn_finished`, `stance_changed`, `error`, `fact`, `question`); the rendered log matches a golden string; an injected runtime failure emits `error` and no `turn_finished`.

### T23 — Enforced personality
- Requirements: `RQ-20`, `RQ-21`.
- Files: `src/engine.py`, `src/table.py`, `tests/test_engine_personality.py` (new).
- Done when: with `persuasibility: 2` a model answer claiming a 40-point confidence jump is capped and the stored stance reflects the cap; `verbosity: 3` truncates or rejects an over-long argument with a warning; a turn containing a red-line phrase is flagged in the moderator output; the prompt text contains assertiveness, emotionality and argument style, asserted on the built prompt.

### T24 — Voting
- Requirements: `RQ-38`, `RQ-39`.
- Files: `src/voting.py` (new), `src/table.py`, `tests/test_voting.py` (new).
- Done when: table-driven cases produce `a favor`, `en contra`, `empate`, `sin quorum`, `cerrado`; a failed call is a failure and not an abstention; below quorum yields `sin quorum`; the weighted tally is reported beside the majority; the vote prompt contains the facts block and the discussion content, asserted on the built prompt.

### T25 — Termination and plenary
- Requirements: `RQ-40`, `RQ-33`.
- Files: `src/engine.py`, `src/models.py`, `src/table.py`, `tests/test_engine_schedule.py` (edit).
- Done when: reaching `max_rounds` stops the debate and proposes the vote; a round with no stance change proposes the vote once (not repeatedly); `plenary=True` runs one all-agents round before voting and `plenary=False` (default) does not, asserted on the fake runtime call log.

### T26 — Record v2 persistence and exact replay
- Requirements: `RQ-41`.
- Files: `src/debate.py` (retire `DebateState`, keep renderers), `src/persistence.py` (new; atomic save, collision-free names, exact lookup, tolerant load), `src/table.py`, `tests/test_persistence.py` (new).
- Done when: a debate with facts, a question, a red-line flag and five discussions saves and replays to the same rendered document twice in a row, with no runtime calls during replay (assert the fake runtime sees zero calls); the transcript names the question and its answer.

### T27 — Debate controller commands
- Requirements: `RQ-34`, `RQ-47`.
- Files: `src/table.py`, `tests/test_table.py` (new).
- Done when: a scripted command sequence (`step`, `step`, `more 1 2`, `pause`, `status`, `fact …`, `ask …`, `vote`, `close`) drives the engine through the fake runtime with the expected turn counts, and `q` exits without saving, asserted on the engine event log.

### T28 — Debate screen rendering
- Requirements: `RQ-47`, `RQ-48`.
- Files: `src/ui.py`, `src/table.py`, `tests/test_ui_render.py` (new).
- Done when: golden-string tests cover the discussion panel (names, turns, state, last movement), the wrapped event log and the prompt showing round and paused/running; accented text keeps column alignment; no English tag (`[ready]`, `[saved]`, `[replay]`) remains.

### T29 — Progress lines
- Requirements: `RQ-46`.
- Files: `src/ui.py`, `src/briefing.py`, `src/table.py`, `src/opencode_client.py`, `tests/test_ui_progress.py` (new).
- Done when: a patched clock makes a status line render `[2/4] … 00:42` and clear itself afterwards; the briefing loop emits one line per agent with the right index; asserted on captured output.

### T30 — Multiline editor input
- Requirements: `RQ-45`.
- Files: `src/input.py` (new; editor via temp file, `EOF` fallback, back/cancel sentinels, overwrite confirmation), `src/main.py`, `src/hub.py`, `tests/test_input.py` (new).
- Done when: with `EDITOR`/`VISUAL` pointing at a scripted fake editor the returned text matches the file; with no editor the `EOF` block path is used; `back`/`cancel` and an overwrite refusal are each asserted to leave the target untouched.

### T31 — Hub restructure
- Requirements: `RQ-44`, `RQ-43`.
- Files: `src/hub.py`, `src/main.py`, `tests/test_hub.py` (new).
- Done when: the top level shows the five pipeline steps plus a tools submenu; each menu entry maps to the expected service call (asserted by patched services); a blocked step shows its reason; tools are not reachable from the pipeline entries.

### T32 — Windows input and output
- Requirements: `RQ-48`.
- Files: `src/main.py`, `src/ui.py`, `src/input.py`, `tests/test_ui_render.py` (edit).
- Done when: stdin and stdout are both reconfigured to UTF-8 when the stream allows it (asserted with fake streams that expose `reconfigure` and with ones that do not, without raising), and a table with accented names has stable padded widths.

### T33 — Logging and docs
- Requirements: `RQ-04`, `RQ-05`.
- Files: `src/logging_setup.py` (new), `src/main.py`, `src/engine.py`, `README.md`, `CHANGELOG.md` (new), `tests/test_logging.py` (new).
- Done when: a run writes the expected level-tagged lines to `logs/argumentsimulator.log` and nothing diagnostic to stdout (asserted with `capsys`); `README.md` sections exist and match the observed commands (the step runs each documented command once); `CHANGELOG.md` lists the phases.

## Decisions

1. **No invented identifiers.** `research.md` carries no numbered requirements, so the plan carries none; it freezes its own `RQ-nn` set instead, each mapped to a `research.md` anchor. Rationale: the stage forbids identifiers `research.md` does not define, and an empty requirement set would leave every step untraceable. The cost is explicit: the test stage cannot produce per-requirement verdicts and must verify `RQ-nn` and each step's "done when" instead — recorded in Risks.
2. **Vote.** The verdict label comes from a plain majority of valid votes, and a confidence-weighted tally is printed beside it (`RQ-38`, `RQ-39`), which closes the open question in §8 without waiting: the human sees both numbers and neither is hidden. Quorum: more valid votes than half the cast; failed calls are not votes.
3. **Pairing.** Opposing stance is the default, with deterministic tie-breaks by slug and a `pairing: "opposing" | "sequential"` setting, so the "proposed, not confirmed" item in §8 becomes reversible instead of load-bearing.
4. **Compaction without a second LLM call.** Old turns are compacted deterministically: the last `K = 6` turns verbatim plus a bounded digest of the agent's own earlier positions. Rationale: an extra summarization call per discussion multiplies cost and can distort what an agent "remembers", which §8 forbids ("Information spreads only when an agent repeats it, in its own words").
5. **No concurrency in the engine.** The engine advances one turn per call; `step` runs one turn, `more` runs N, `pause` simply stops issuing turns. This delivers the moderator controls of `RQ-34` without threads, keeps the engine pure and testable, and removes the `prompt_toolkit` need that §9 only recommended. Tradeoff: no live progress while a single 600 s call is in flight — accepted, and mitigated by the status line of `RQ-46`.
6. **No new runtime dependencies.** Rendering stays in `src/ui.py` with ANSI; `rich`, `prompt_toolkit` and `textual` stay deferred until a step needs them. `pytest` is the only new dependency and it is a dev extra.
7. **Persona defaults are visible, not silent.** Missing parameters load as 5/`logical` with a `parameters_defaulted` flag and a warning, cleared when the persona is saved after review (`RQ-18`). This closes the §9 open item in the direction the research already leaned.
8. **Snapshots are copies.** `situations/<slug>/cast/` holds a copy of each persona file. Copying beats a pointer plus hash because replay must survive any later edit, and it is trivially testable byte-for-byte.
9. **Record schema.** `schema_version: 2` with a legacy loader that fills defaults for v1 files; new blocks are optional so partial records still load (`RQ-41`, `RQ-42`).
10. **Characterization tests are transitional.** They exist to make the refactor safe, not to freeze defects. The step that intentionally changes a pinned behaviour updates its own test in the same commit, so no `xfail` outlives its fixing step.
11. **Module split.** New single-purpose modules (`paths`, `markdown`, `personas`, `pipeline`, `engine`, `transcript`, `voting`, `persistence`, `input`, `logging_setup`) replace the current god-modules; `src/debate.py` keeps only rendering and legacy compatibility.
12. **Step size.** One step is one reviewable commit with its tests; the ~400 authored-line heuristic is planning guidance only and never a reason to split a coherent behaviour or to drop a test.

## Constraints and non-goals

- Do not add `rich`, `prompt_toolkit` or `textual` in this plan.
- Do not push, open a PR, merge, tag or publish. Work lands as commits on `feat/initial`.
- Do not change the opencode SDK contract: one server, one persistent session per agent, existing model default.
- Do not rewrite `research.md`. Its content is input, not a file to edit.
- Do not delete the existing situations, personas or (absent) records in the repository; migration only adds files.
- No live-LLM calls in tests. Every test that touches the runtime uses the fake runtime protocol of `tests/conftest.py`.
- Not in scope: the Windows `colorama` fallback beyond the UTF-8 stream reconfigure, parallel briefings and parallel session startup (optional in §5), named parameter templates (§9 "Optional"), a web UI, multi-machine sync, and any change to which model the runtime defaults to beyond moving the constant into settings.
- Spanish stays the user-facing CLI language; code, identifiers, comments, docs and test names are English.

## Impacted surface

| Path | Change |
| --- | --- |
| `pyproject.toml`, `README.md`, `CHANGELOG.md`, `.gitignore` | new |
| `src/__main__.py`, `src/paths.py`, `src/markdown.py`, `src/personas.py`, `src/pipeline.py`, `src/engine.py`, `src/transcript.py`, `src/voting.py`, `src/persistence.py`, `src/input.py`, `src/logging_setup.py` | new modules |
| `src/models.py` | persona parameters, override model, discussion/turn/event/settings, record v2, legacy defaults |
| `src/debate.py` | loses `DebateState` and persistence; keeps rendering and v1 compatibility |
| `src/briefing.py` | overrides, review, tolerant loading, dead-code removal, progress |
| `src/cast_generator.py` | proposal schema, path safety, persona store |
| `src/opencode_client.py` | single JSON extractor, narrow import, prompt builder by discussion delta, compaction hook |
| `src/table.py` | controller over `engine`, moderator commands, rendering calls |
| `src/hub.py` | pipeline-first navigation plus tools submenu |
| `src/main.py` | CLI validation, interrupt safety, editor input, logging setup |
| `src/ui.py` | single output layer: warnings, progress, panels, padding, UTF-8 |
| `tests/` | new suite (harness, models, personas, paths, markdown, engine, transcript, voting, persistence, pipeline, input, hub, ui, logging, cli) |
| `situations/<slug>/` | adds `cast/` snapshot and `overrides.json`; nothing existing is rewritten |
| `debates/`, `cast/`, `logs/` | writes only; `logs/` is new and git-ignored |

## Risks and open questions

- **`research.md` line references are stale.** The files are shorter than the cited lines (`src/table.py` has 219 lines, `research.md` cites `table.py:507-533`; `src/debate.py` has 255 lines, cited at `~469`). Every step therefore locates its target by symbol name, and a step that cannot find the cited symbol returns `blocked` with `cause: plan` rather than guessing.
- **No per-requirement verdicts downstream.** Because `research.md` defines no requirement numbers, the test stage has nothing to enumerate. Mitigation: every step carries an executable "done when", and `RQ-nn` exist exactly so the tester has a checklist; the tester must report a verdict per `RQ-nn` it can run and mark the rest blocked, never pass.
- **`pytest` is not installed** (`ModuleNotFoundError` in `.venv`) and Python is 3.13.3. T01 needs one network install; if the environment is offline the documented `unittest` fallback keeps every test step runnable.
- **Persona files already carry the new fields** (`cast/alvaro.json` has `assertiveness`, `verbosity`, `emotionality`, `argument_style`), and today's `Persona` ignores them, so any save drops them. T11 and T12 must land before any other step writes personas; T12's round-trip test protects this.
- **The debate redesign is a rewrite of `src/debate.py` and `src/table.py`.** The characterization suite (T02, T03) is the only guard; if it is thin, T18–T26 will churn. Accepted: writing it first is the cheapest insurance available.
- **Prompt quality is unverifiable offline.** `RQ-21`, `RQ-36` and `RQ-39` are asserted on the built prompt string, not on model behaviour. A real-model sanity run is a manual follow-up, not a test.
- **`wants_to_end` semantics.** Two consecutive flags can mean speaker A then B, or A twice across turns. Decision taken here: the two flags must come from the two different participants of the discussion, in either order, with no intervening turn by anyone else; T20 asserts exactly that and the plan records it so the tester does not guess.
- **`sin quorum` and `empate` are Spanish labels** chosen to match the existing CLI register; if the human prefers English labels, `src/voting.py` holds them in one table and the change is one line.
- **Open, deliberately deferred:** `rich`-based rendering, parallel briefings/session startup, named parameter templates, and whether the plenary round should default on for small casts.

## Version and changelog

- Versioning starts here; the project has no `pyproject.toml` today, so v0 also has no declared version.
- `0.1.0` at T01: package metadata, `python -m src`, test harness. Changelog: "first packaged version; behaviour unchanged".
- `0.2.0` at T08/T10: path safety, tolerant loading, honest CLI errors, interrupt safety, narrow SDK import. Changelog lists each fixed defect with the `RQ-nn` that pinned it.
- `0.3.0` at T12/T13/T17: persona parameters, persona store, description-to-proposal, snapshots, overrides, review and re-run.
- `0.4.0` at T26: record schema v2, private pair discussions, pairing, compaction, events, enforced personality, voting, termination, exact replay. Changelog flags this as the behaviour-breaking release: v1 records still load and render, but new debates use discussions, not a single table.
- `0.5.0` at T32: pipeline navigation, tools submenu, editor input, progress lines, debate screen, Windows input/output.
- `0.6.0` at T33: logging and documentation.
- `CHANGELOG.md` is created in T33 and backfilled with the phase entries above; each later step appends its line when it lands. No release is published, tagged or pushed from this plan.
