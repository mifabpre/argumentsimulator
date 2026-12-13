# Research: argumentsimulator

Status: analysis only. No code was changed.
Source: two read-only audits by sub-agents. Line references were not re-checked by hand. Items marked [inferred] are reasoning, not observed behavior.

## 1. What the project is

A Spanish-language CLI that runs a multi-agent LLM debate through the opencode SDK. A human acts as moderator.

Pipeline:

1. Situation: `brief.md` plus one `private/<slug>.md` per agent.
2. Cast: persona JSON files in `cast/`.
3. Briefing: one LLM call per agent produces `opinions.json`.
4. Debate table: interactive loop (`n`, `ask`, `fact`, `vote`, `close`, `q`).
5. Saved record in `debates/`.

Modules:

| File | Role |
| --- | --- |
| `main.py` | Shim that calls `src.main.main` |
| `src/main.py` | argparse CLI and `cmd_*` handlers |
| `src/hub.py` | Numbered menu that calls the handlers |
| `src/models.py` | Pydantic models, lenient normalization of LLM output |
| `src/opencode_client.py` | `DebateRuntime` (one server) and `AgentSession` (one persistent session per agent) |
| `src/cast_generator.py` | One LLM call that creates the personas |
| `src/briefing.py` | One LLM call per agent that creates its opinion |
| `src/debate.py` | `DebateState`, transcript renderer, persistence |
| `src/table.py` | Interactive loop |
| `src/ui.py` | ANSI colors |

## 2. How a debate is actually built and run

1. Situation: the user types the agent slugs by hand. They are not checked against `cast/` (`main.py:88-125`).
2. Cast: one LLM call returns N personas. They are saved to `cast/<slug>.json`. The cast is global across situations (`cast_generator.py:449-469`).
3. Briefing: agents are processed in sorted slug order. Each call gets persona, brief and that agent's private text. The output is opinion, initial stance and initial confidence. If the call fails, the fallback is `abstencion` / 50 (`briefing.py:288-356`).
4. Start: `load_state` reads `opinions.json`. If it lists more or fewer agents than `private/`, the debate silently uses `opinions.json`. One persistent session is opened per agent. A single start prompt holds persona, opinion, private text, brief and `TURN_PROTOCOL` (`table.py:111-148`, `opencode_client.py:330-362`).
5. Loop commands (`table.py:150-208`):
   - `n`: `next_speaker()` picks the agent, then `_turn_instruction` builds the prompt.
   - `ask <slug> <text>`: that agent answers the human.
   - `fact <text>`: appended to `injected_facts` only.
   - `vote`, `close`, `q`: end the debate.
6. Prompt per turn (`table.py:38-68`): the full list of facts so far, only the previous speaker's `argument`, the initial stance, and `TURN_PROTOCOL` again (`opencode_client.py:297`).
7. Parse (`opencode_client.py:295-313`): extract JSON. On failure, send one corrective message. If that also fails, store `abstencion` / confidence 0 with the raw text as the argument.
8. `record_turn`: `round = (turn_counter - 1) // N + 1`. A failed turn does not increment the counter (`debate.py:84-93`).
9. Vote: each session is asked for a vote. `aggregate_outcome` is a simple majority of "a favor" vs "en contra" (`table.py:90-108`, `debate.py:209-218`).
10. Persistence: the file name is `<situation>_<UTC second>.json` (`debate.py:112-132`).
11. Replay only prints the stored `transcript_md` (`table.py:113-117`).

## 3. Debate logic flaws (ranked)

Your suspicion is justified. The core problem is that agents do not share a transcript.

### High

**H1. Agents only see the previous speaker** (`table.py:38-46, 59`).
Sessions are separate and there is no shared transcript. With more than 2 agents, an agent never sees earlier points from the others unless that agent spoke just before. The previous speaker's `reaction` is not forwarded either.
Scenario: in a 4-agent debate, agent 1 never hears agent 3's rebuttal of agent 1's own claim. Agent 1 only answers agent 4.
Result: a chain of pairwise replies, not a group debate [inferred].

**H2. `ask` is not recorded** (`table.py:49-63`, `debate.py:181-195`).
The question is framed as "El orquestador te pregunta". The stored `Turn` has no question and no asker. The transcript never shows it, so replay lacks the cause of that turn. After an `ask`, the next agent sees only the answer, not the question.

**H3. Rounds and fairness drift** (`debate.py:84-105`).
- `ask` turns count toward `_turn_counter` and toward the "spoken" counts used by `next_speaker`.
- Round is derived from the total turn count, not per agent. One agent can be in round 1 while another is in round 2.
- The corrective retry adds two extra messages to the session history (`opencode_client.py:302`), even though the failed turn was not counted.

**H4. Vote aggregation is weak** (`debate.py:209-218`, `table.py:98`).
- A tie, all abstentions, and `close` all give the same label "sin consenso".
- No quorum: 1 "a favor", 0 "en contra", 5 abstentions gives "a favor".
- Confidence and persuasibility are ignored.
- A failed API call becomes an abstention, so an error counts as a legitimate vote.

### Medium

**M5. Persuasibility is only prompt text** (`table.py:60-66`, `opencode_client.py:345,357`).
Nothing in code enforces it. Red lines are not checked. The prompt repeats the initial stance every turn, not the current one, so it pulls the agent back.

**M6. Context grows without limit** (`opencode_client.py:297,302`).
`TURN_PROTOCOL` and the full facts block are re-sent every turn and kept in each persistent history. There is no pruning or summary. Cost is O(turns x agents x history).

**M7. Facts reach agents unevenly** (`table.py:28-35,181-186`, `opencode_client.py:317`).
A fact is injected only into the next prompt of an agent that speaks. The label "visibles para todos" is false for agents not prompted. The vote prompt omits facts. Injection time is not stored.

**M8. Speaker order is biased** (`debate.py:95-105`, `briefing.py:314`).
The least-spoken agent goes first. Ties resolve by slug order, which is alphabetical. The first slug always opens each round. After an `ask`, the same agent can speak twice in a row [inferred].

**M9. No termination logic.**
Only the human ends the debate. There is no max rounds, no convergence check and no deadlock detection. The stance table is printed but never used.

### Low

**L10. Private knowledge handling** (`briefing.py:279-285,317`, `opencode_client.py:349`).
Private text goes only to its owner's prompts. But it is stored in plaintext next to the other agents' text in `opinions.json`, and `briefing show` prints it (`briefing.py:381`). An agent's `argument` goes to the next speaker and may disclose private facts. Nothing marks that knowledge as public afterward.

**L11. Replay is print-only** (`table.py:113-117`, `debate.py:249`, `models.py:594-604`).
`DebateRecord` has no `injected_facts` and no briefings. `opinions.json` can change after the debate, so the original briefing is lost.

**L12. A failed turn looks like a real one** (`opencode_client.py:308-313`, `models.py:438`).
It is stored with confidence 0 and `abstencion`. It overwrites the agent's current stance and counts as "spoken". Any unknown stance text silently becomes `abstencion`.

**L13. Persona and opinion can contradict** (`cast_generator.py:405`).
The briefing LLM may choose a stance or confidence that does not fit the persona's persuasibility. Slug typos are only caught at `briefing build`.

## 4. Recommended redesign of the debate flow

1. **Shared public transcript** in `DebateState`. Each turn prompt carries only the new public messages since that agent last spoke (delta): speaker, argument, reaction, human questions, facts. This fixes H1, H2 and M7 without duplicating history.
2. **Moderator events as first-class data**: ask question, answer and fact injection time stored as events. Add `injected_facts`, briefings (or a hash) and the event log to `DebateRecord` so replay is exact.
3. **Explicit round definition**: every agent speaks once. `ask` turns are "extra" and excluded from round and fairness counters. Rotate or randomize the start order per round.
4. **Current state in the prompt**: send the current stance and confidence, not the initial ones. Enforce persuasibility in code (for example, cap the confidence delta per turn at persuasibility x k). Flag red-line violations to the moderator.
5. **Termination**: a max-rounds setting, plus a vote proposal when no stance changes for a full round.
6. **Voting**:
   - include facts and the transcript delta in the vote prompt;
   - separate "failed vote" from "abstention";
   - use an explicit "empate" label and a quorum rule;
   - report a confidence-weighted tally next to the majority;
   - use a different outcome label for `close`.
7. **Cost control**: send `TURN_PROTOCOL` once (it is already in the start prompt), stop repeating the full facts block, and summarize history after N rounds.
8. **Preflight check**: cast, `private/` and `opinions.json` must list the same agents before the debate starts.

## 5. Code-level problems

### Security
- Path traversal: `--name`, `--agent`, `--slug` and `--agents` go into paths unsanitized (`src/__init__.py:22-35`, `main.py:90,305,335`, `briefing.py:85`, `cast_generator.py:274`, `debate.py:~351`). Only `cmd_cast_create` and `situation init` slugify, and the latter does not slugify the situation name.
- Prompt injection: `fact` and `ask` text and private files go raw into prompts (`table.py:507-533`). Model output is stored as-is and rendered unescaped in the markdown table (`debate.py:~427`), so `|` or a newline in `note` breaks it.

### Bugs
- `briefing.py:63-64` reads `private_knowledge` from the model payload, then `:124` overwrites it (dead code).
- `debate.py:~469` `find_latest_record` globs `{situation}_*.json`, so situation `a` matches `a_b_...`.
- `debate.py:~354` filenames have second resolution, so two saves in one second overwrite.
- `debate.py:~382` `render_transcript` raises `KeyError` if a vote slug is missing from personas.
- `briefing.py:141-148` and `cast_generator.py:283`: one corrupt JSON file breaks the whole load.
- `main.py:166` and `hub.py:158`: `count` has no upper bound.
- `main.py:208-211`: `persuasibility` silently becomes 5.
- `main.py:422-426`: a missing `brief.md` is reported as a replay error.
- `table.py:592`: replay path unvalidated, no handler for a missing situation.
- `table.py:688`: Ctrl+C during session setup leaves state unsaved. A failed `start()` returns 1 and saves nothing.
- `hub.py:112-120`: `KeyboardInterrupt` is treated like EOF and quits the app.
- `opencode_client.py:24-27`: swallows every exception when importing the SDK, not only `ImportError`.

### Blocking and performance
- Everything is synchronous. Timeouts are 600 s per call (`opencode_client.py:217,242`).
- Session startup (`table.py:617-626`) and briefings (`briefing.py:96-112`) run sequentially and could run in parallel.

### Duplication and coupling
- "Pick by number or name" is repeated 3-4 times in `hub.py` (`:137,187,209,338`).
- Two near-identical JSON extractors (`opencode_client.py:131-170`).
- Three copies of the EOF-block reader (`main.py:37-80`).
- `_slugify` (`main.py`) and `_safe_slug` (`cast_generator.py`) do the same.
- `open_session` and `one_shot` duplicate session creation (`opencode_client.py:260-278`).
- `briefing.py:10` imports the private `_extract_json_object`.
- `hub.py` builds `argparse` namespaces by hand via `SimpleNamespace` instead of calling service functions.

### Hardcoded values
- `DEFAULT_MODEL` is a preview-style id (`opencode_client.py:30`).
- Timeouts 600/60, slug column width 22.
- Prompts and CLI text are Spanish only.
- A Windows `.venv\Scripts` path is in an error message (`opencode_client.py:211`).

### Windows
- `_stdout_utf8` (`main.py:30`) only reconfigures stdout. Accented input via `input()` can fail on cp1252.
- Multiline input ends only with Ctrl+Z / EOF.
- `ui.py` uses ctypes with no `colorama` fallback.

## 6. Project hygiene gaps

- No tests. The pure logic (`next_speaker`, `aggregate_outcome`, parsing, persistence) is easy to test with a fake runtime.
- No `pyproject.toml`. Dependencies are `opencode-py>=0.8.0` and `pydantic>=2.0`, with no upper bound and no lockfile.
- No ruff or mypy config, although the code is heavily typed.
- No `logging`. Only `print`.
- No README. The only docs are the HELP string.
- No `__main__.py`, so `python -m src` does not work.
- Config is only the `OPENCODE_MODEL` env var.

## 7. Suggested order of work

1. Add tests for the pure logic (models, JSON extraction, `next_speaker`, `aggregate_outcome`, persistence round-trip). This is the safety net for everything else.
2. Small fixes: slug sanitization with an `is_relative_to` check, `find_latest_record` glob, filename collision, markdown escaping, corrupt-file handling.
3. Debate redesign (section 4): shared transcript with deltas, events, round definition, current stance, voting.
4. Termination and persuasibility enforcement.
5. Parallel startup and briefings, `logging`, `pyproject.toml`, README, de-duplication.

## 8. Open questions

- DECIDED (by Claude, user delegated the call): the debate runs automatically and the moderator is optional. A `max_rounds` setting (default 3) ends it if nobody stops it, then the vote runs. The moderator can still pause, step, grant turns and inject facts at any time.
- DECIDED: each discussion is private. Agents do not share one public transcript. An exchange is visible only to the agents taking part in it (and to the human moderator). This changes redesign point 1 in section 4: the shared-transcript delta becomes a per-discussion transcript. Details still open: see below.
- DECIDED: discussions are formed automatically by code. The moderator can (a) pause/stop, (b) step turn by turn, (c) contribute to the debate (fact or question) at any time.
- DECIDED: no automatic summaries. An agent only knows what it lived in its own discussions. Information spreads only when an agent repeats it in another discussion, in its own words (it may be partial or distorted). The only public channel is the moderator's `fact`. Persistent sessions carry each agent's memory across discussions.
- DECIDED (default, can be changed): an optional plenary round, where everyone speaks together, before the vote. It is a setting, off or on per debate.
- DECIDED: each discussion lasts at least 5 turns per agent (default; configurable). The moderator can grant extra turns to a running discussion.
- Proposed, not yet confirmed: pairs are formed by opposing stance, so there is something to argue about.
- DECIDED: with an odd number of agents, one agent waits and joins the next round. Discussions are always pairs.
- Requirement: summarize old turns of each discussion in an agent's session to control context cost (5+ turns per discussion).
- DECIDED: when the count is odd, the waiting agent rotates so nobody waits two rounds in a row.
- DECIDED: a discussion can end early if both agents agree. This overrides the 5-turn minimum. The moderator can still stop it or grant extra turns.
- DECIDED (2026-12-12): early end needs a floor. `wants_to_end` only ends a discussion after each agent has had at least 2 turns in it (`min_turns_before_early_end`, default 2, configurable). Before that, the flag is recorded but ignored.
- DECIDED: agreement is explicit. Each agent reports a `wants_to_end` flag in its turn JSON. The discussion ends only when both set it in consecutive turns. Code must not infer agreement from the text.
- All design questions are closed. Next step: an implementation plan (tests first, then small fixes, then the redesign).
- DECIDED (by Claude, user delegated the call): the official outcome is a plain majority of valid votes, with explicit labels `a favor`, `en contra`, `empate`, `sin quorum` (fewer than half of the agents cast a non-abstention vote) and `cerrado` (moderator closed without voting). A failed vote is `sin respuesta`, never an abstention. A confidence-weighted tally is shown next to it for information only.
- DECIDED (by Claude): persona files without the new parameters load with defaults (5, `logical`) and are marked "not reviewed".
- NOTE: sections 3-7 describe the audit and the first redesign idea (shared transcript). Where they conflict with this section, this section wins.

## 9. TUI / UX audit

Source: a read-only sub-agent audit. Line references were not re-checked by hand. Items marked [inferred] are reasoning.

### Real journey today

1. `python main.py` with no args opens the hub: a flat 13-item menu, reprinted in full after every action (`hub.py:250-252`). The prompt is a bare `input()` on its own line (`hub.py:112`).
2. New situation (opt 1): name, multiline brief ending with `EOF` or Ctrl+Z, agent slugs, then one `EOF` block per agent. Nothing is saved until the end, so aborting loses all pasted text. Re-using a name overwrites files with no confirmation (`main.py:306-334`).
3. Cast (opt 4) and briefings (opt 6): long silent waits (up to 600 s per call, `opencode_client.py:217,242`) with no spinner, no elapsed time and no "n/N". A failed briefing is saved as a fake one (stance `abstencion`) and the warning is easy to miss (`briefing.py:112-123`).
4. Debate (opt 8): prints the full brief, waits for Enter, starts each session silently, then loops on a 6-line command menu reprinted before every `> ` prompt (`table.py:133,151`). `ask` needs the exact slug, and slugs are not shown. `close` and `q` exit with no confirmation.
5. Replay: no hub option. Opt 9 only prints the latest transcript. `debate --replay` exists only in the CLI (`hub.py:346`).
6. Edit tools (opts 10-13): whole-JSON paste for personas, no cancel, a bad `persuasibilidad` silently becomes 5 (`main.py:425`).

### Problems, by severity

1. Silent long waits: the app looks hung.
2. Ctrl+C means different things in different places. An interrupt during an LLM call may leave the server in an unclear state [inferred].
3. Multiline input: `EOF` marker or Ctrl+Z (Windows only). A pasted line "EOF" truncates the text. No editor option. No cancel.
4. No confirmation before overwrites, and no diff on edits.
5. Dead ends: no state view, no "next step" hint, no pause or resume, no replay in the hub.
6. Weak debate display: no "who speaks next", the menu pushes output away, the stance table is reprinted every turn, long unwrapped lines, `table.py` bypasses `ui.py`. No `help`, `status` or `who`.
7. Inconsistent wording: mixed English and Spanish tags (`[ready]`, `[saved]`, `[replay]`), "orquestador" vs "moderador", "reparto" vs "cast".
8. Windows: only stdout is set to UTF-8, so accented input can fail on cp1252 [inferred]. Fixed-width tables can misalign with accents.
9. Output volume: opts 3 and 7 dump whole files with no paging.

### Top priority (from the user)

The biggest pain is not understanding the flow. The user cannot tell what the steps are, in what order, or what to do next. This outranks spinners and input comfort.

Proposed flow (to confirm): the app always shows where the user is in a fixed pipeline, with one suggested next action.

1. Situation: write the brief and the private text per agent.
2. Cast: generate or pick the personas.
3. Briefing: each agent forms its opinion.
4. Debate: automatic private pair discussions with moderator control.
5. Result: vote, save, replay.

Each step shows done / pending / blocked (and why). The tools (edit, list, replay) live in a separate submenu, outside the pipeline.

### Characters and predefined opinions (from the user)

The user confirmed the 5-step flow and added two gaps:

1. How to create characters is not clear in the flow.
   - Today there are three unrelated paths: LLM generation of N personas (menu opt 4), a manual creator with 8 fields (opt 13), and a whole-JSON paste edit (opt 12). The cast is global, not tied to a situation.
2. A character should be able to have a predefined opinion about each specific situation.
   - Today the opinion is always produced by an LLM call in the briefing step, from persona + brief + private text. There is no supported way to set it by hand [per the audits; not re-checked].

Needs to be designed:
- One clear "Cast" step with three entry points under the same screen: generate, create by hand, edit.
- A per-situation override: for a given situation and character, the user can set stance, confidence and opinion text before the briefing. The briefing then respects it.
- DECIDED: overrides are partial. The user fixes what they want (stance, confidence, opinion text). The LLM fills only what is left empty and must respect what is fixed.
- DECIDED: the user can edit the LLM-generated opinion after the briefing, before the debate (a review step per agent).
- DECIDED: when creating a situation, the user can pick personas already used in other situations (the cast is global, so this needs a picker, not new storage). The per-situation opinion and private text are not carried over; they belong to each situation.
- DECIDED: each situation keeps a snapshot of the personas it used. Editing a persona later does not change old situations or replays. The only way to pick up the edit is an explicit re-run of the situation (new debate, with the updated personas).
- DECIDED: a re-run keeps the brief, private text and per-situation overrides, takes the current personas, rebuilds briefings, and saves a new debate without deleting the old one.
- All design questions are closed again (flow, characters, overrides, reuse, snapshots, re-run).

### Personality parameters (from the user)

Today a persona has one number, `persuasibility` (0-10, `models.py:96-136`). The rest is free text (archetype, values, speaking style, red lines, background). Persuasibility is only prompt text; code does not enforce it.

- DECIDED: five parameters, each with a concrete effect:
  - `persuasibility` 0-10: code caps the confidence change per turn.
  - `assertiveness` 0-10: direct attack vs conciliation, used in the prompt and in pairing.
  - `verbosity` 0-10: maximum argument length, validated in code.
  - `emotionality` 0-10: weight of emotional vs logical arguments.
  - `argument_style`: logical, anecdotal, authority or ethical.
- Red lines stay as text. If a turn crosses one, it is flagged for the moderator.
- DECIDED: the user writes a free description of the character. The LLM proposes all fields and parameters from it. The user reviews and edits any value before saving. Out-of-range or invalid values must show a warning, not be silently changed (today `persuasibilidad` silently becomes 5, `main.py:425`).
- Optional: named templates (for example "stubborn", "conciliatory") that fix several parameters at once.
- DONE and approved by the user: the 4 existing personas in `cast/` (elena-marchetti, marcus-vale, alvaro, pepe) now have the 4 new parameters set by hand. The code does not read them yet (pydantic ignores unknown fields), and saving a persona with today's code would drop them.
- DECIDED: any other persona file without the new parameters loads defaults (5, `logical`) and is marked "not reviewed".

### Recommendations

- One "situation workspace" screen with a status checklist (brief, private N/M, cast, briefing, debates) and one suggested next action. Replace the flat 13-item menu with a pipeline plus a "tools" submenu.
- Every prompt supports back or cancel. Confirm overwrites. Ctrl+C always means "go up one level" and never loses data (save as you go).
- Multiline input opens the user's editor (Notepad on Windows, `$EDITOR` elsewhere). `EOF` mode stays as a fallback.
- Every LLM call shows a status line with elapsed time, for example `[2/4] Mara is thinking... 00:42`.
- Debate screen for the new design: a live panel with one row per pair discussion (names, turn count, state, last stance movement), an event log below, and a command line. Commands: `pause`, `resume`, `step`, `more <pair> [n]`, `fact`, `ask`, `status`, `help`, `vote`, `close`, `q`. Slug completion. The prompt shows round and paused/running state.
- Pausing must be cooperative between LLM calls. The UI should say it is waiting for in-flight turns to finish [inferred].
- The debate engine emits events (turn started, finished, stance changed, error) to a queue. Rendering is separate, so the same engine can feed plain-print mode and a rich UI.

### Library tradeoff

| Option | Fit | Cost |
| --- | --- | --- |
| Plain `input()` + ANSI (today) | Cannot read a command while a background worker prints, so pause, step and live progress do not work | None |
| `rich` | Live panels, spinner, tables, wrapped text. Works on Windows. No concurrent input by itself | Small dependency |
| `rich` + `prompt_toolkit` | Solves concurrent input (`patch_stdout`, async prompt, completion, history, real multiline editing) | Two dependencies |
| `textual` | Full multi-pane dashboard | Heaviest. Harder to test and to keep next to the scripting CLI |

Recommendation: `rich` + `prompt_toolkit`. Reconsider `textual` later. Keep `argparse` subcommands for scripting. The hub becomes a thin front end over service functions, and `ui.py` becomes the single output layer.

## 10. Next improvements: creating debates and characters

Status on 2026-12-12: the redesign (PLAN.md Phases 1-4) is implemented on the branch `feat/debate-redesign`. The TUI also has navigation colors:
- Each agent has a stable color, the same in the live panel, the result and the replay.
- The moderator has a separate style.
- Menu keys are highlighted.
- Each workspace step shows a breadcrumb (`Paso 3/5 · Briefing`).

The code already has these functions: the LLM proposes a character and the user edits it; the user can reuse characters from other situations; each character can have opinions per situation (overrides); the user reviews briefings, re-runs a situation, sets the debate configuration (turns, rounds, plenary, early end) and acts as moderator.

Gaps found in the code. ACCEPTED by the user for the plan. PLAN.md Phases 5-9 give the details. The order is the priority:

1. **Test interview of a character (Phase 5).** Today the user sees how a character behaves only after a full debate. The user asks a character 1-3 questions before the debate, optionally with the situation context. The user checks that the parameters and red lines show, then adjusts them in the same place and asks again. The session is temporary and does not count as a debate. This closes the loop "create, test, adjust". Without it, the relations and duplicates are calibrated blind.
2. **Relations between characters, per situation (Phase 6).** In a real discussion it is important whether the other person is your boss, your rival or your ally. Relations are optional and directed (for example "A distrusts B"). They are stored per situation (`relations.json`) and copied into each run snapshot. A relation edit makes the run stale, so the user must re-run to apply it. Only the agent that holds the relation gets it, and only about a partner it meets in a discussion. This keeps the private-discussion rule. Optional: the LLM proposes relations from the brief and the user edits them.
3. **Duplicate a character or a situation (Phase 7).** With numeric parameters, the natural way to experiment is to clone and change one value ("Pepe, but more stubborn"). A cloned situation copies the brief, private texts, agents, overrides and relations, but not runs or debates.
4. **Compare two debates (Phase 8).** Read-only, side by side, for two debates of the same situation (for example two re-runs). It shows the configuration and parameter differences, the outcome, the votes, the stance changes and the red-line flags. Use it to see if a parameter change moved the result.
5. **Situation templates (Phase 9).** Meeting, negotiation, trial. Each template fills a brief skeleton, suggested roles and debate configuration defaults. Templates are data files, not code.

Rules that stay the same: old situations do not change unless they are re-run; snapshots are immutable; agents do not see other discussions; there are no automatic summaries.

DECIDED (2026-12-13): the user accepted the detail decisions A15-A33 in PLAN.md section 7. For example: an interview is not saved unless the user selects `g) Guardar registro`, and a cloned character is "not reviewed" until the user reviews it.

## 11. Usability audit: "my grandmother must understand it"

Source: a read of the UI code in `src/ui/` and `src/ui/tui/*`. It also covers the Spanish strings in `src/domain`, `src/services`, `src/storage`, `src/engine` and `src/llm`, and `README.md`. Real output came from `--help`, `situation templates` and a scripted `--plain` session with `--fake`. Line numbers come from the branch `feat/debate-redesign`. Items marked [inferred] are reasoning, not tested.

The bar: an older person who reads Spanish, never used a terminal, knows no programming words and no English. She double-clicks things and reads the screen. If she does not understand a step, the step fails.

Scope: part (a) lists what to fix now in the terminal app. Part (b) lists what needs the later web app.

### Principle: simplify without removing anything

A fix never removes a feature. Each fix uses progressive disclosure:
- The default path is short and uses plain Spanish.
- Every existing capability stays reachable. It moves behind "Opciones avanzadas", "Más opciones" or a clearly named step.
- The numeric parameters, overrides ("opiniones fijadas"), relations, debate configuration, moderator commands, compare, export, re-run, the CLI subcommands and `--plain` all stay.
- Each fix below says where a hidden or regrouped capability lives. The check at the end lists every feature with its new place. No feature is listed as removed.
- English command words stay as aliases. A Spanish word is added next to each one.

### 11.1 Blockers by journey stage

Severity: High means the grandmother cannot continue. Medium means she continues but misunderstands or guesses. Low means a small stumble.

#### Stage 1. Install and model access

**G01 [High] Install needs a programmer's tools.**
- Where: `README.md:8-17`, `pyproject.toml`.
- Today: "Requires Python 3.11 or newer", `python -m venv .venv`, `.venv\Scripts\python.exe -m pip install -e ".[dev]"`.
- Why she fails: she does not know Python, a venv, pip or PowerShell. She cannot type these lines.
- Fix now: add one file `Instalar.bat` that checks for Python, makes the venv, installs the app and prints "Listo. Ahora abre Simulador.bat." in plain Spanish. If Python is missing, it prints "Falta instalar Python. Pide ayuda a quien te instaló el programa." and the download link.
- Stays: the manual commands stay in the README section "Para programadores".

**G02 [High] The model is the hidden prerequisite.**
- Where: `src/llm/opencode_adapter.py:130-147` and `:186-198`, `src/ui/cli.py:132-140`, `README.md` (no text about it).
- Today: the app needs the `opencode` program on PATH and model credentials. The README does not say so. The app starts the model only at the first model call, after she types her brief and private texts.
- Messages: "No se pudo iniciar el servidor de opencode: ... Comprueba que el binario 'opencode' está en PATH y reintenta." and "Falló la llamada al modelo: ... Comprueba el nombre del modelo ('opencode/deepseek-v4-flash') y tus credenciales de opencode, y reintenta."
- Why she fails: PATH, binary, credentials and model name mean nothing to her. She loses work time before she sees the problem.
- Fix now: check the model once at start, before the hub. Show "Comprobando que la IA responde..." and then either nothing or a box: "La IA no está lista. Sin ella no se pueden crear personajes ni debates. Puedes probar el programa con respuestas inventadas (modo prueba). ¿Quieres hacerlo? [S/N]". The box has no program names. The technical text goes to the log and to "Ajustes > Detalles técnicos".
- Open decision: how a non-technical user gets model access (see 11.4).

**G03 [Medium] The README is in English and written for developers.**
- Where: `README.md:1-110`.
- Why: the first line is "Spanish-language terminal app that runs a multi-agent LLM debate". The app is Spanish and so is the user.
- Fix now: add `LEEME.txt` in plain Spanish with 5 steps: instalar, abrir, crear una situación, crear personajes, ver el resultado. Keep `README.md` for developers.

**G04 [Medium] The settings screen only shows values and names environment variables.**
- Where: `src/ui/tui/tools.py:84-90`.
- Today: "Modelo: opencode/deepseek-v4-flash  (cambia con --model u OPENCODE_MODEL)", "Editor: ... (ARGSIM_EDITOR, VISUAL o EDITOR)", "Carpeta de datos: ... (--data-root o ARGSIM_HOME)".
- Why: she cannot change anything here. The hints name flags and variables.
- Fix now: show "Ajustes" as a form: "Inteligencia artificial: [nombre]", "Programa para escribir textos: Bloc de notas", "Dónde se guardan tus cosas: [carpeta]", each with "Cambiar". Move the flag and variable names into "Opciones avanzadas".
- Stays: `--model`, `--data-root`, `OPENCODE_MODEL`, `ARGSIM_HOME`, `ARGSIM_EDITOR` keep working and appear in "Opciones avanzadas".

#### Stage 2. Start the app

**G05 [High] She must type a command in a terminal to start.**
- Where: `README.md:21-24`, `main.py`.
- Today: `.venv\Scripts\python.exe main.py`.
- Why she fails: she has no terminal and does not know the path.
- Fix now: `Simulador.bat` (and a desktop shortcut made by `Instalar.bat`). It opens the app and, on a crash, prints "Algo salió mal. Cierra esta ventana y pide ayuda." and waits for a key before it closes.
- Stays: `python main.py` and every flag.

**G06 [Medium] Demo mode is reachable only with a flag, and its banner is technical.**
- Where: `src/ui/tui/context.py:236-241`, `src/llm/fake.py:143`, `demo_banner()` in `src/ui/cli.py`.
- Today: "MODO DEMO · MODO DEMO: respuestas simuladas sin modelo real; nada de lo que ves es una opinión de un modelo." The words "MODO DEMO" appear twice. The CLI banner adds "con model=demo; los personajes empiezan por 'demo-' y los debates llevan 'demo' en el id."
- Why: "modelo", "demo" and "id" are jargon. The double prefix looks like a bug.
- Fix now: one line on every screen: "PRUEBA: las respuestas son inventadas. No vienen de una inteligencia artificial real." Add a hub choice "Probar sin inteligencia artificial" that starts this mode.
- Stays: `--fake`, `model=demo` in saved data, the `demo-` prefix.

**G07 [Low] `--help` mixes English and Spanish.**
- Where: output of `main.py --help`.
- Today: "positional arguments", "options", "show this help message and exit" next to Spanish text.
- Fix: set the argparse group titles and the `-h` text in Spanish. Only scripters see this screen.

#### Stage 3. The hub

**G08 [High] The hub menu is hidden single letters, and the word "situación" is not explained.**
- Where: `src/ui/tui/hub.py:49-50`, `:93`.
- Today: "Todavía no hay situaciones. Crea una con 'n'." and "Número) abrir · n) nueva situación · d) duplicar una situación · t) herramientas · h) ayuda · q) salir", then a bare `> `.
- Why she fails: she does not know what a "situación" is, which key to press, or that the prompt waits for a letter.
- Fix now: a numbered list with full sentences: "¿Qué quieres hacer? 1) Empezar una conversación nueva 2) Seguir con una que ya tengo 3) Copiar una conversación 4) Más opciones 5) Ayuda 6) Salir". First-run text: "Una situación es la conversación que quieres simular, por ejemplo una reunión de vecinos. Pulsa 1 para crear la primera."
- Stays: the letters `n`, `d`, `t`, `h`, `q` and slug input still work as shortcuts.

**G09 [Medium] The hub status column and the help text use internal words.**
- Where: `src/ui/tui/hub.py:18-26`, `:34`.
- Today: "1/5 pasos · siguiente: Escribir el conocimiento privado de marcus-vale". The help lists "brief", "Elenco", "Briefing", "(con sus 5 parámetros)", "Ctrl+C sube un nivel".
- Fix now: "Mi reunión · te falta: escribir lo que solo Marcus sabe". Rewrite the help with the plain terms from 11.2. Print names, never slugs.

**G10 [Medium] Yes/no questions accept only exact answers and silently use the default.**
- Where: `src/ui/input.py:148-158`.
- Today: "¿Sobrescribirla? [s/N]". Any answer that is not s, si, sí, y, yes, n or no (for example "claro", "si, por favor") counts as the default. The capital letter shows the default, which she cannot know.
- Why: she types "claro" for yes, gets "no", and sees no message.
- Fix now: write "Escribe S para sí o N para no", and ask again on any other answer. Mark the default in words ("Si solo pulsas Enter, se elige No").

#### Stage 4. Creating a situation (empty and from a template)

**G11 [High] She must type character identifiers (slugs), and an empty cast is a dead end.**
- Where: `src/ui/tui/situation_screen.py:20-47`, `src/ui/render.py:127-136`.
- Today: the prompt "Elige personajes: números o slugs separados por comas (Enter vacío = cancelar)". The table has the column "Slug". With an empty cast: "No hay personajes disponibles en el elenco (puedes escribir un slug nuevo y crearlo en el paso Elenco)."
- Why she fails: "slug" is a programmer's word. She cannot invent an identifier for a character that does not exist yet. The comma list is easy to get wrong.
- Fix now: a checklist: "Marca quién participa. Escribe los números, por ejemplo 1, 3." Columns: Nº, Nombre, Quién es. If the cast is empty: "Todavía no tienes personajes. ¿Quieres que la IA cree algunos? [S/N]" and go straight to the creation flow.
- Stays: typed slugs and the "Slug" column appear under "Opciones avanzadas".

**G12 [Medium] The overwrite question shows the identifier and does not say what is lost.**
- Where: `src/ui/tui/situation_screen.py:140-144`, `:263-267`.
- Today: "La situación 'mi-reunion' ya existe. ¿Sobrescribirla? (se conservan sus debates)".
- Why: the name she typed was "Mi reunion". "Sobrescribirla" does not say what changes. The code keeps runs and debate defaults (`services/situations.py:53-55`), so the real effect is not obvious [inferred for the brief and private texts].
- Fix now: "Ya tienes una conversación con ese nombre ('Mi reunion'). ¿Quieres reemplazarla? Se reemplazan sus personajes y sus textos. Sus debates guardados se conservan. [S/N]". Offer "Poner otro nombre" as the first choice.

**G13 [Medium] The template role question is one long line with a hidden key.**
- Where: `src/ui/tui/situation_screen.py:216-221`, `:282-284`.
- Today: "Rol 'Acusación' (arquetipo sugerido: fiscal tenaz): elige un personaje existente, 'c' para crearlo desde una descripción o Enter para saltarlo". The app then rejects the situation if fewer than 2 roles got a character: "Hacen falta al menos 2 agentes para crear la situación." The template title shows as "Juicio (juicio)".
- Why: "arquetipo", the key `c`, typed slugs and the late error.
- Fix now: one question per role with a numbered list: "¿Quién hace de Acusación? (una persona con carácter de fiscal tenaz) 1) Elena 2) Marcus 3) Crear uno nuevo 4) Dejarlo vacío". Say before the first role: "Necesitas al menos 2 personajes." Do not print the slug in titles.
- Stays: the `c` key and typed slugs remain as shortcuts.

**G14 [Medium] The template gaps `[[...]]` are not explained, and the fallback editor asks her to retype the whole template.**
- Where: `src/ui/tui/situation_screen.py:296-298`, `src/ui/input.py:274-291`.
- Today: "Aviso: el brief aún tiene huecos [[...]]; el paso Situación seguirá pendiente hasta rellenarlos." In `.fin` mode the template text is printed and "se reemplaza con lo que escribas".
- Why: she does not know what `[[` means. In `.fin` mode she must copy the template by hand.
- Fix now: print before the editor opens: "Verás un texto con partes entre [[ ]]. Cambia cada parte por tu información. Borra los corchetes." In `.fin` mode, offer "Rellenar hueco por hueco": the app asks one question per gap.

**G15 [Medium] Template and debate defaults use jargon.**
- Where: `src/ui/tui/situation_screen.py:187-194`, `src/ui/cli.py:197-200`.
- Today: "(arquetipo sugerido: fiscal tenaz)" and "Debate: 4 turnos por agente, 2 rondas, plenario sí".
- Fix now: "Tipo de persona que encaja: fiscal tenaz" and "Cada persona hablará 4 veces. Habrá 2 rondas. Al final todos oirán todo lo dicho (reunión general)."

**G16 [Medium] Private text looks like a required to-do, and the prompts name slugs.**
- Where: `src/services/workspace.py:107-118`, `src/ui/tui/situation_screen.py:67`, `:160`, `:300`.
- Today: "Sin conocimiento privado: elena-marchetti, marcus-vale, alvaro, pepe" and step 1 stays "pendiente". The app asks "¿Escribir ahora el conocimiento privado de 'elena-marchetti'? [S/n]" for each agent. The default is yes, so Notepad opens four times in a row.
- Why: she does not know what private knowledge is, or that it is optional [inferred from the code path: the briefing step is not blocked by it].
- Fix now: "Si quieres, escribe algo que solo Elena sabe y los demás no (por ejemplo, un secreto). Es opcional." Show it as "(opcional)" in the checklist, and ask once for all: "¿Quieres escribir secretos para alguien? [S/N]".

**G17 [Medium] The labels "brief" and "conocimiento privado" are not plain.**
- Where: `src/ui/tui/situation_screen.py:53`, `:67`, `:118-120`.
- Today: "Brief de la situación 'x' (contexto compartido por todos)", "Conocimiento privado de 'x' (solo este agente lo verá)", "Gestionar agentes".
- Fix now: use the terms in 11.2: "Descripción de la situación (todos la conocen)", "Lo que solo sabe Elena", "Quién participa".

#### Stage 5. The brief, private texts and the multiline editor

**G18 [High] The text editor step surprises her.**
- Where: `src/ui/input.py:218-272`.
- Today: the app opens Notepad with a file that starts with three lines "#> ..." and says "Abriendo el editor (notepad.exe)... guarda y ciérralo para continuar." The file header says "Las líneas que empiezan con '#>' se ignoran" and "un texto vacío cancela". If Notepad returns at once: "El editor devolvió el control enseguida (quizá abrió el archivo en otra ventana)...". If she closes without a change: "No hubo cambios en el texto. ¿Conservar el valor anterior? [S/n]". On a bad exit: "El editor terminó con el código 1; se cancela la edición."
- Why she fails: a new window opens over the console with strange symbols. She must save, close, and go back to a window she may not see. Notepad may ask "¿Desea guardar los cambios?" and the order is unclear [inferred for the window order].
- Fix now: tell her before: "Se abrirá el Bloc de notas. Escribe tu texto. Cuando termines, pulsa Archivo > Guardar y cierra la ventana. Después vuelve aquí." Use the header "Escribe debajo de esta línea" without `#>` jargon. Ask "¿Terminaste? [S/N]" in place of the exit-code text. Replace the "código 1" message with "El Bloc de notas se cerró sin guardar. No se cambió nada."
- Stays: `ARGSIM_EDITOR`, `VISUAL`, `EDITOR`, `none`, the `#>` comment rule.

**G19 [Medium] The `.fin` fallback is a hidden rule.**
- Where: `src/ui/input.py:274-291`.
- Today: "Escribe el texto y termina con una línea que solo diga .fin (Ctrl+C cancela)."
- When she meets it: no editor (Linux, macOS), `ARGSIM_EDITOR=none`, `--plain`, or no terminal.
- Why: she does not know how to end the text. A pasted line `.fin` ends it early. Ctrl+Z and Ctrl+D also end it, with no hint.
- Fix now: "Escribe tu texto. Cuando termines, escribe .fin en una línea nueva y pulsa Enter." Show a live count of lines.
- Stays: `.fin` stays as the default for `--plain` and for scripts.

#### Stage 6. Characters

**G20 [High] The five parameters are bare numbers with no meaning.**
- Where: `src/domain/persona.py:26-30`, `:154-207`, `src/ui/tui/cast_screen.py:41-58`, `src/ui/tui/interview_screen.py:60-72`.
- Today: "persuasibilidad", "asertividad", "verbosidad", "emocionalidad", "estilo argumental", each 0-10 except the style. The edit prompt is "Nuevo valor para persuasibility (persuasibilidad)". Errors: "persuasibilidad: '12' está fuera del rango 0-10; se usaría 10. Corrígelo antes de guardar." The style error lists English tokens: "(opciones: logical, anecdotal, authority, ethical)".
- Why she fails: no text says what 0 or 10 means, or what the number changes in the debate. "Verbosidad" and "emocionalidad" are rare words.
- Fix now: show each parameter as a sentence with a 5-step word scale and the number in brackets:
  - persuasibilidad: "Se deja convencer: nada · poco · normal · bastante · mucho (5)"
  - asertividad: "Cómo defiende su idea: con mucha calma · ... · con mucha firmeza"
  - verbosidad: "Cuánto habla: muy poco · ... · mucho"
  - emocionalidad: "Razona con la cabeza · ... · habla con el corazón"
  - estilo argumental: a numbered pick: "1) con lógica 2) con ejemplos de su vida 3) citando a quien sabe 4) con valores y ética"
  Add one line per parameter: "Si lo subes, ...".
- Stays: the numbers 0-10 and the `logical|anecdotal|authority|ethical` tokens stay in "Ajustar con números (avanzado)" and in the CLI.

**G21 [High] The review table and its prompt use English field names and hidden words.**
- Where: `src/ui/tui/cast_screen.py:44-58`, `:96-102`, `:20-33`.
- Today: the table "Personaje 'x'" has the columns "Campo | Qué es | Valor". The "Campo" cell shows the English key (`name`, `archetype`, `values`, `speaking_style`, `red_lines`, `persuasibility`, ...). The prompt is "Campo a editar (su nombre), 'entrevista' para probarlo, 'ok' para guardar, 'q' para cancelar". She must type the English key. List values use ";" ("valores (separa con ;)").
- Why she fails: she cannot know that "persuasibility" is the thing to type. `ok`, `q` and `entrevista` are hidden words.
- Fix now: a numbered list of Spanish names ("1) Nombre 2) Quién es 3) Cómo es ... 12) Guardar 13) Probar con preguntas 14) Cancelar"). The English key column moves to "Opciones avanzadas". For lists, ask "Escribe un valor por línea" in place of the semicolon rule.
- Stays: typing the English key, `ok`, `q`, `entrevista` still work.

**G22 [Medium] The cast step offers 7 choices with mixed letters and no recommendation.**
- Where: `src/ui/tui/cast_screen.py:279-292`, `src/ui/input.py:167-178`.
- Today: "g) Generar con IA", "c) Crear desde una descripción (la IA propone, tú revisas)", "e) Editar campo a campo", "v) Revisar parámetros pendientes", "s) Elegir personajes existentes ...", "i) Entrevistar ...", "d) Duplicar ...". The letters shown differ from the numbers that also work.
- Fix now: first screen with three choices: "Crear personajes con ayuda de la IA", "Usar personajes que ya tengo", "Más opciones". "Más opciones" holds editar, revisar, entrevistar, duplicar.
- Stays: all seven actions and their letters.

**G23 [Medium] "Generar" and "sin revisar" are unclear, and the wait is long.**
- Where: `src/ui/tui/cast_screen.py:170-181`, `:164`, `src/ui/progress.py:38`.
- Today: "¿Cuántos personajes generar? (1-12) [4]", then a spinner "[1/1] ... está generando el elenco... 00:12", then "Se generaron 4 personajes (sin revisar):". The workspace shows "parámetros sin revisar".
- Why: the spinner shows elapsed time but no expected time. "Sin revisar" does not say what she should do.
- Fix now: "La IA va a inventar 4 personajes. Puede tardar 1 o 2 minutos [inferred]. No cierres la ventana." After: "Listo. Mira cada personaje y confirma que te gusta. Pulsa Enter para empezar."

**G24 [Medium] Proposal and duplicate texts show identifiers and use the parameter words.**
- Where: `src/ui/tui/cast_screen.py:194`, `:271-277`.
- Today: "Propuesta lista: 'demo-propuesta' (aún NO guardada). Revisa cada valor." and "El nuevo personaje se llamará 'x' (identificador: x-2)." and "baja la persuasibilidad para que sea más terco".
- Fix now: "La IA te propone este personaje: Elena. Todavía no está guardado. Revisa y cambia lo que quieras." For a copy: "Haz una copia de Pepe y cambia lo que quieras. Por ejemplo, haz que se deje convencer menos."

**G25 [Medium] The interview screen uses internal words.**
- Where: `src/ui/tui/interview_screen.py:27`, `:34`, `:98-110`, `:165-168`.
- Today: "Entrevista de prueba: no cuenta como debate y no se guarda salvo que lo pidas." "Longitud: 120 / 600 caracteres", "⚑ línea roja 1: ...", "¿Darle el contexto de la situación (brief, su texto privado y su briefing)?", "g) Guardar registro", "r) Repetir las mismas preguntas".
- Fix now: "Pregúntale lo que quieras para ver cómo responde. Esto no es un debate y no se guarda." "Respuesta de 120 letras (máximo 600)". "⚑ Dijo algo que no acepta: ...". "¿Quieres que conozca la situación y sus secretos? [S/N]". "Guardar esta conversación de prueba".

**G26 [Medium] The shipped example characters are partly in English.**
- Where: `cast/elena-marchetti.json`, `cast/marcus-vale.json`. Shown in `pick_personas` (real output: "union organizer and environmentalist", "libertarian venture capitalist").
- Why: she reads the "Quién es" column and cannot read English.
- Fix now: translate the example files to Spanish. Names stay.

**G27 [Low] List fields use a typed separator.**
- Where: `src/ui/tui/cast_screen.py:29-31`.
- Today: "valores (separa con ;)", "líneas rojas (separa con ;)".
- Fix: ask for one value per line (see G21). Keep ";" as accepted input.

#### Stage 7. Briefing, overrides and relations

**G28 [High] The step name "Briefing" and its menu are jargon.**
- Where: `src/services/workspace.py:29-35`, `src/ui/tui/briefing_review.py:243-252`, `src/ui/tui/hub.py:18-26`.
- Today: "Paso 3 · Briefing", "Briefing: pendiente. Todavía no hay briefings.", and the menu "o) Fijar opiniones (postura, confianza u opinión) antes de generar", "l) Relaciones entre personajes (opcional)", "g) Generar briefings", "r) Revisar briefings", "n) Re-ejecutar con el elenco actual (ejecución nueva)".
- Why she fails: she does not know what a briefing is or why she must "generate" and "review" it.
- Fix now: rename the step on screen "Qué piensa cada uno al empezar". Show a short explanation: "Antes del debate, cada personaje se forma una idea sobre el tema. Tú puedes dejar que la IA decida o escribir tú lo que piensa." Primary action: "Hacer que la IA piense su punto de partida". Secondary: "Escribir yo lo que piensa alguien" (overrides), "Cómo se llevan entre ellos" (relations), "Revisar lo que pensó cada uno", "Empezar de nuevo con los cambios".
- Stays: overrides, relations, review and re-run are all kept as the named choices above.

**G29 [Medium] Overrides: "fijar", "postura", and an unlabeled 0-100 number.**
- Where: `src/ui/tui/briefing_review.py:64-113`, `src/domain/stance.py`.
- Today: the table "Opiniones fijadas" with "(libre)", the question "¿Qué fijas para X?" with "postura / confianza / opinión (editor) / quitar todo lo fijado", the prompt "Confianza (0-100):", the tokens "a favor / en contra / abstención". "Lo que dejes libre lo decide la IA; lo que fijes se respeta."
- Why: "fijar" and "confianza 0-100" are unclear. "Abstención" is not obvious.
- Fix now: "Decide tú lo que piensa Elena. Lo que no decidas, lo decide la IA." Choices: "Si está a favor, en contra o no se decide", "Qué tan segura está (de 0 = nada a 100 = totalmente)", "Qué opina, con sus palabras". Use words with the number: "muy segura (90)".
- Stays: stance, confidence and opinion overrides, and `override set|show|clear` in the CLI.

**G30 [High] A failed briefing shows a raw error and technical state words.**
- Where: `src/ui/tui/briefing_review.py:119-128`, `:51`, `src/llm/opencode_adapter.py:186-198`.
- Today: "Falló el briefing de 'elena-marchetti': Falló la llamada al modelo: ... Comprueba el nombre del modelo ('...') y tus credenciales de opencode, y reintenta.", "La ejecución r-002 quedó como borrador porque fallaron algunos briefings.", "La ejecución nueva no se activó: ningún briefing salió bien; sigue la anterior.", and in the table "estado | FALLIDO: ...".
- Why she fails: the cause and the next step are not for her. "Ejecución" and "borrador" are not defined.
- Fix now: "No pude hacer pensar a Elena. Esto casi siempre es un problema de conexión con la IA. Pulsa Enter para intentarlo otra vez." After two failures: "Revisa tu conexión a internet. Si sigue igual, pide ayuda y muestra el archivo de registro (Ajustes > Ayuda técnica)." The raw error goes to the log.

**G31 [Medium] Re-run wording.**
- Where: `src/ui/tui/briefing_review.py:149-153`, `src/ui/tui/workspace.py:70`, `src/services/workspace.py:24-25`, `:203-232`, `:299-305`.
- Today: "Re-ejecutar crea una ejecución NUEVA con los personajes actuales y rehace todos los briefings. El brief, el texto privado y lo fijado se conservan; los debates anteriores no se tocan. ¿Continuar?" The workspace key "r) re-ejecutar". Hint: "Las relaciones cambiaron desde la instantánea de la ejecución; re-ejecuta para aplicarlas."
- Why: "ejecución", "instantánea" and "re-ejecutar" are unclear. The consequence (the AI thinks again, 1-2 minutes, she loses her edits) is buried in one long sentence.
- Fix now: "Empezar de nuevo con los cambios. Los personajes volverán a pensar su punto de partida usando lo último que cambiaste. Tus textos y tus decisiones se conservan. Los debates anteriores se conservan. Lo que editaste a mano en 'qué piensa cada uno' se pierde. ¿Seguir? [S/N]". Hint: "Cambiaste a Elena después de la última vez. Empieza de nuevo para que el debate lo tenga en cuenta."
- Stays: `r`, `briefing build --new-run`, `debate rerun`.

**G32 [Medium] The per-person review loop uses mixed letters and unclear table columns.**
- Where: `src/ui/tui/briefing_review.py:45-58`, `:184-194`.
- Today: the table "Briefing de X" has "opinión / postura / confianza / revisado" and a column "Origen" with "fijado / IA / editado / por defecto". The menu is "a) Aceptar tal cual e) Editar la opinión p) Cambiar la postura c) Cambiar la confianza g) Regenerar este agente s) Siguiente". The letter `s` means "Siguiente" here and "sí" elsewhere.
- Fix now: "Lo que piensa Elena: Opina: ... Está: a favor, bastante segura (70). Lo decidió: la IA." Menu: "1) Está bien 2) Cambiar lo que opina 3) Cambiar si está a favor o en contra 4) Cambiar qué tan segura está 5) Que la IA lo piense otra vez 6) Pasar al siguiente".

**G33 [Medium] Relations: a hidden key and an unclear warning.**
- Where: `src/ui/tui/relations_screen.py:21`, `:36`, `:83-89`.
- Today: "Nota (opcional, máximo N caracteres; Enter = sin nota)" with `-` to clear the note (hidden). "Cambiar relaciones obliga a re-ejecutar para que el debate las use. ¿Continuar?"
- Fix now: "Si quieres, añade una nota corta (Enter para dejarla vacía. Escribe - para borrar la nota que hay)." Warning: "Para que el próximo debate use este cambio, tendrás que empezar de nuevo el paso 3. ¿Seguir? [S/N]".
- Note: the relation names are already plain ("confía en", "desconfía de", "es jefe de", "rival de"). Keep them.

#### Stage 8. Debate configuration

**G34 [High] Five unexplained numeric questions come before the debate, and one option does not work.**
- Where: `src/ui/tui/debate_screen.py:394-408`, `:441-442`.
- Today, in order: "Turnos mínimos por agente en cada discusión (1-20) [5]", "Rondas máximas (luego se vota) (1-10) [3]", "¿Pleno antes de la votación? [s/N]", "Turnos por agente antes de poder terminar antes de tiempo (1-20) [2]", "Parejas en paralelo (experimental) (1-6) [1]". If she picks more than 1: "Las parejas en paralelo aún no están implementadas: se ejecutan en serie."
- Why she fails: every term needs a model of how the debate works. She cannot pick a good number. The last option is offered and then refused.
- Fix now: one question: "¿Cuánto quieres que dure el debate? 1) Corto (unos 10 minutos) 2) Normal (unos 30 minutos) 3) Largo (más de una hora) 4) Ajustar con números". The time values come from turns x pairs x measured call time [inferred]. Show the chosen values in words: "Cada persona hablará 5 veces. Habrá hasta 3 rondas. Al final se vota."
- Stays: all five settings, in "Ajustar con números (avanzado)" with a plain sentence under each. "Parejas en paralelo" shows "todavía no disponible" and stays inactive. The CLI flags `--min-turns --max-rounds --early-end-after --plenary --parallel` stay.

**G35 [Medium] The app never says how long a job will take.**
- Where: `src/ui/progress.py:38-67`, `src/config.py:11` (300 s per call), `src/ui/tui/briefing_review.py:158`, `src/ui/tui/cast_screen.py:164`.
- Today: a spinner and "mm:ss" elapsed. Nothing says how long to wait or whether it is stuck. A model call may last up to 300 seconds.
- Fix now: before each job, "Esto puede tardar unos X minutos." During a job, "Sigue trabajando. No cierres la ventana." After 2 minutes with no progress: "Está tardando más de lo normal. Puedes esperar o pulsar Ctrl+C para parar sin perder nada." [inferred for the exact limit]

**G36 [Medium] The unreviewed-briefing question lists identifiers.**
- Where: `src/ui/tui/debate_screen.py:436-440`.
- Today: "Los briefings de elena-marchetti, pepe no están revisados. ¿Iniciar el debate igualmente?"
- Fix now: "Todavía no miraste lo que piensan Elena y Pepe al empezar. ¿Empezar el debate así? [S/N]".

#### Stage 9. The live debate

**G37 [High] The moderator commands are typed English words.**
- Where: `src/ui/tui/debate_screen.py:38-53`, `:314`, `src/ui/plain.py:25-33`, `:36-77`, `src/ui/render.py:507`.
- Today: the prompt `ronda 2 · en marcha>` and "Debate en marcha. Escribe 'help' para ver los comandos." The commands are `pause`, `resume`, `step`, `more <n> [k]`, `fact [texto]`, `ask <slug> [texto]`, `status`, `log`, `vote`, `close`, `q`, `help`. The help text is Spanish and the command words are English.
- Why she fails: she does not know English. She cannot see how to stop, how to vote, or how to end the debate.
- Fix now:
  - Show a fixed key bar under the panel: "P pausar · S seguir · V pasar a votar · F decir algo a todos · N preguntar a uno · E estado · A ayuda · X salir".
  - Accept Spanish words next to the English ones: `pausa`, `seguir`, `paso`, `mas`, `hecho`, `preguntar`, `estado`, `registro`, `votar`, `cerrar`, `salir`, `ayuda`.
  - Show the prompt as "Ronda 2 · el debate sigue. Escribe una orden (A = ayuda): ".
- Stays: `pause`, `resume`, `step`, `more`, `fact`, `ask`, `status`, `log`, `vote`, `close`, `q`, `help` stay as aliases. `--plain` and `--no-input` keep working.

**G38 [High] Ctrl+C means a different thing in each place.**
- Where: `src/ui/tui/debate_screen.py:53`, `:286-293`, `:351-373`, `src/ui/tui/context.py:112-119`, `src/ui/tui/hub.py:66-72`, `main()` in `src/ui/cli.py`.
- Today: in the hub it asks "¿Salir de la aplicación?". In a menu it goes up one level with "Cancelado. Lo que ya estaba guardado se conserva." During a debate it pauses ("Pausa solicitada ... Ctrl+C otra vez para salir"). While paused it asks "¿Salir del debate? Se guardará como interrumpido". During the exit wait, a second Ctrl+C forces it ("Salida forzada: el debate se guardó como interrumpido."). At the top level of the CLI it prints "Interrumpido." and exits with code 130.
- Why she fails: older users press Ctrl+C or the window X to "make it stop". She cannot predict the result. For the window X, the record stays "running" on disk and counts as interrupted (`services/workspace.py:22-24`) [inferred that the X leaves it so].
- Fix now: do not teach Ctrl+C. Print on each screen: "Para volver, escribe B. Para parar el debate, escribe pausa." Make every Ctrl+C answer one sentence: "Pausé. Tu trabajo está guardado. Escribe seguir para continuar o salir para irte." Keep forced exit only behind the word `salir` typed twice.
- Stays: the Ctrl+C behavior stays as it is for people who use it.

**G39 [Medium] `ask` and `more` need an identifier and a pair number.**
- Where: `src/ui/tui/debate_screen.py:207-228`.
- Today: "Uso: ask <slug> [texto]", "No conozco al agente 'x'. Agentes: elena-marchetti, marcus-vale." and `more 2 3`.
- Fix now: ask "¿A quién le preguntas?" with the list of names and numbers, then "¿Qué le preguntas?" and open the editor. For `more`: "¿Qué conversación quieres alargar? 1) Elena y Marcus ...", then "¿Cuántas intervenciones más? [2]".
- Stays: the typed form `ask <slug> text` and `more <n> [k]`.

**G40 [Medium] The live panel uses technical words and arrows.**
- Where: `src/ui/render.py:360-413`, `:430-480`, `src/engine/replay.py:305-312`.
- Today: columns "# | Agentes | Turnos | Estado | Último movimiento | Marcas". Cells such as "2/3 de 5", "Elena: a favor 70→en contra 55 (limitado)", "⚑ línea roja", "↯ quiere terminar", "terminada: ambos quisieron terminar". The log says "movimiento limitado por su persuasibilidad (pidió ..., se aplica ...)".
- Why: she cannot decode "2/3 de 5" or "70→55 (limitado)".
- Fix now: "Elena y Marcus · han hablado 2 y 3 veces de 5 · Elena cambió de idea: antes a favor (70), ahora en contra (55)". Marks: "⚑ dijo algo que no acepta", "quiere terminar la conversación", "(le costó cambiar: se resistió)".
- Stays: the table with the same data stays under "Ver detalle" (`status`).

**G41 [Medium] The `status` command prints engine words.**
- Where: `src/ui/tui/debate_screen.py:232-260`, `src/engine/engine.py:194-204`.
- Today: "Ronda 1/3 · estado: running · fase: ..." The values come from the record and engine fields [inferred: they are code tokens, not Spanish].
- Fix now: map every state to a Spanish phrase ("en marcha", "en pausa", "votando", "terminado").

**G42 [Medium] The event log has internal ids and system words.**
- Where: `src/engine/replay.py:258-345`.
- Today: "[R1-P1] Empieza la discusión privada ...", "Preparando a X...", "Aviso de protocolo (X): ...", "No se pudo preparar a X: ...", "Aviso: en la ronda 2 nadie cambió de postura."
- Fix now: replace "[R1-P1]" with "Conversación 1 (Elena y Marcus)". Replace "protocolo" with a sentence that says what went wrong and what the app did.

#### Stage 10. Result, replay, compare and export

**G43 [High] Saved debates are listed by a timestamp identifier.**
- Where: `src/ui/tui/result_screen.py:49-52`, `src/ui/tui/tools.py:51-58`, `:70-73`, `src/ui/tui/compare_screen.py:51-55`, `src/storage/debates.py:36-42`.
- Today: the choice line is like "20261213T101530123456Z-ab12  completado · a favor [DEMO]". Compare asks "Debate A" and "Debate B" with the same lines.
- Why she fails: she cannot tell which debate is which.
- Fix now: "13 de diciembre, 10:15 · terminó con votación · a favor (2 de 3)". For compare: "Elige el primer debate" and "Elige el segundo debate".
- Stays: the id shows in "Detalles" and in every CLI command.

**G44 [Medium] The result block uses internal labels.**
- Where: `src/ui/tui/result_screen.py:33`, `:35`, `src/ui/render.py:170-199`, `src/engine/voting.py`.
- Today: "Debate 2026...-ab12 · ejecución r-002 · modelo opencode/deepseek-v4-flash", a table "Votos / Confianza / Nota", "Resultado oficial: a favor (a favor: 2, en contra: 1)", "Recuento ponderado por confianza (solo informativo): ...", and the labels "sin quorum", "empate", "cerrado", "sin respuesta".
- Fix now: "Resultado: la mayoría votó A FAVOR (2 de 3)." For the other labels: "Hubo empate.", "No votaron suficientes personas para decidir.", "El debate se cerró sin votar.", "No respondió". Move "ponderado", "ejecución" and "modelo" to "Ver más detalles".
- Stays: the weighted tally, run, model and the vote table in "Ver más detalles".

**G45 [Medium] Export says "markdown", shows a full path and cannot open the file.**
- Where: `src/ui/tui/result_screen.py:71`, `src/ui/tui/replay_screen.py:14-28`.
- Today: "x) Exportar markdown", then "Exportado a C:\...\exports\<id>.md". Overwrite: "El archivo X.md ya existe. ¿Sobrescribirlo?"
- Why: she does not know "markdown", the `.md` file shows odd symbols in Notepad [inferred], and she must find the folder alone.
- Fix now: "Guardar el debate como documento". After saving: "Guardado como 'Debate Mi reunion 13-dic.md'. ¿Quieres abrir la carpeta? [S/N]". Offer a `.txt` or `.html` copy (decision for the owner).
- Stays: markdown export and `debate replay --export md`.

**G46 [Medium] Replay uses hidden letters and the word "evento".**
- Where: `src/ui/tui/replay_screen.py:49-52`, `:70`.
- Today: "p) Paso a paso (Enter = siguiente evento)", "t) Todo el texto", and the prompt "[Enter = siguiente, t = el resto, q = salir]".
- Fix now: "Pulsa Enter para ver lo siguiente. Escribe T para ver todo de golpe. Escribe S para salir." Replace "evento" with "lo siguiente".

**G47 [Medium] The compare screen has English and internal words.**
- Where: `src/ui/render.py:285-330`, `src/ui/tui/compare_screen.py:13-31`, `:62`.
- Today: section titles "Configuración", "Briefing", "Overrides" (English), "Relaciones", "Votos"; "Semilla (solo informativo): A n · B n"; rows "trayectoria", "cambios de postura", "turnos limitados"; "Hacen falta al menos dos debates del formato nuevo en la misma situación para comparar."; "t) Mostrar también lo que no cambia".
- Fix now: "Cómo se configuró", "Qué pensaba cada uno al empezar", "Opiniones que fijaste", "Cómo se llevaban", "Cómo votaron", "Cómo fue cambiando de idea". Hide "Semilla" in "Ver más detalles". Message: "Para comparar necesitas al menos dos debates de esta conversación."

**G48 [Low] Technical tags appear in lists.**
- Where: `src/ui/tui/result_screen.py:50-51`, `src/ui/tui/tools.py:56`.
- Today: "(formato antiguo)", "[DEMO]", "[MODO DEMO]".
- Fix: "(guardado con una versión anterior)" and "(de prueba)".

#### Stage 11. Re-run, the tools menu and help

**G49 [Medium] The tools menu is a flat list of 11 items with technical names.**
- Where: `src/ui/tui/tools.py:92-111`.
- Today: "Ver los personajes del elenco", "Editar un personaje", "Duplicar un personaje", "Ver todas las situaciones", "Duplicar una situación", "Ver todos los debates (incluidos los antiguos)", "Repetir un debate guardado", "Comparar dos debates", "Ver plantillas de situación", "Migrar situaciones antiguas", "Ajustes (modelo, editor, carpeta de datos)".
- Fix now: three groups with titles: "Mis personajes", "Mis conversaciones y debates", "Ajustes y mantenimiento". "Migrar" becomes "Arreglar conversaciones de una versión anterior" and the app offers it by itself when needed.
- Stays: all 11 actions, in the groups.

**G50 [Medium] Help exists only in the hub and in the debate.**
- Where: `src/ui/tui/hub.py:18-26`, `src/ui/tui/debate_screen.py:157-159`, `src/ui/tui/workspace.py:70`.
- Today: the workspace and step screens have no help key.
- Fix now: the same key (`A` or `?`) opens a one-screen help in every screen. Each help names the step goal in one sentence and says what to press next.

**G51 [Low] The workspace menu shows "r) re-ejecutar" and "t) herramientas" at every step.**
- Where: `src/ui/tui/workspace.py:70`.
- Today: "Enter) siguiente paso sugerido · 1-5) abrir un paso · r) re-ejecutar · t) herramientas · b) volver".
- Fix: "Enter) seguir con lo que toca · 1-5) ir a un paso · M) más opciones · B) volver". `r` and `t` stay inside "Más opciones" and as shortcuts.

#### Stage 12. Errors, warnings, the demo banner and Ctrl+C

**G52 [High] Error messages tell her to type command-line commands and name files.**
- Where, with the exact text:
  - `src/storage/situations.py:61`: "La situación 'x' no existe. Créala con 'situation init'."
  - `src/storage/personas.py:36-37`: "El personaje 'x' no existe en <carpeta>. Genéralo con 'cast generate' o créalo con 'cast create'."
  - `src/services/briefing.py:409-411`: "No se puede iniciar el debate de 'x' (...). Ejecuta 'briefing build --situation x' para esos agentes."
  - `src/services/debates.py:96-97`: "El cast cambió desde la ejecución actual (retirados: ...). Re-ejecuta con 'briefing build --situation x --new-run'."
  - `src/storage/situations.py:59-64`: "tiene el formato antiguo. Ejecuta 'migrate' para actualizarla." and "situation.json de 'x' está dañado: ...".
  - `src/storage/paths.py:44-48`: "Identificador no válido: 'x'. Usa solo minúsculas, números y guiones (entre 1 y N caracteres, sin barras ni '..')."
  - `src/llm/opencode_adapter.py:130-132`: "El SDK de opencode no se puede importar. Instálalo con '.venv\Scripts\python.exe -m pip install opencode-py'."
  - `src/services/cast.py:112`: "El modelo no devolvió un array JSON de personajes. Reintenta el comando."
  - The display wrapper is `src/ui/console.py:430-431` ("Error: ...").
- Why she fails: inside the screens there is no place to type those commands. The text names JSON, SDK, PATH and files.
- Fix now: one translation layer in the UI. Each error gets a plain sentence and one next step with a key: "No encontré ese personaje. Pulsa Enter para crearlo ahora." The technical text goes to the log and shows under "Detalles técnicos" when she presses `D`.
- Stays: the exact messages stay for the CLI subcommands and `--plain`.

**G53 [Medium] Warnings print file names and parser words.**
- Where: `src/storage/personas.py:57-61`, `src/ui/tui/tools.py:19-21`, `src/ui/tui/cast_screen.py:151-152`, `src/services/cast.py:160-165`.
- Today: "se omite pepe.json: archivo de personaje no válido (...)", "FALTA: créalo o genéralo", "nombre: falta el valor; indícalo antes de guardar."
- Fix now: "No pude leer un personaje (Pepe). Puedes crearlo de nuevo o pedir ayuda." Use names, not file names.

**G54 [Medium] Failures during a long job do not say what happens to her work.**
- Where: `src/ui/tui/context.py:112-119`, `src/ui/tui/briefing_review.py:163-165`, `src/ui/tui/debate_screen.py:421`.
- Today: "Interrumpido. Los briefings ya generados quedaron guardados." and "Esta terminal no admite el panel en vivo; se usa el modo texto."
- Fix now: always say three things: what happened, what is saved, what to do next. Example: "Se cortó la conexión. Lo que ya estaba hecho está guardado. Cuando vuelva internet, abre la conversación y pulsa Enter."

**G55 [Low] Symbols may not render in an old Windows console.**
- Where: `src/ui/render.py:33` (✔ … ✖), `:371` (⚑), `:379` (↯).
- [inferred] Some fonts show boxes. The words "hecho / pendiente / bloqueado" already sit next to the symbols, so the loss is small.
- Fix: keep the words, and test in the default Windows console font.

**G56 [Low] The words "agente", "personaje", "participante" and "elenco" all appear for the same thing.**
- Where: `src/ui/tui/situation_screen.py:91-107`, `src/ui/tui/briefing_review.py:84`, `src/ui/tui/hub.py:21`.
- Fix: use "personaje" on screen. See 11.2.

**G57 [Low] Free-text prompts do not say that cancel keeps her work safe.**
- Where: `src/ui/input.py:128-146`.
- Today: "(Enter vacío = cancelar)" appears, but it does not say what happens to her data.
- Fix: "(Enter vacío para cancelar. No se guarda nada si cancelas.)"

#### Count of findings

| Severity | IDs | Count |
| --- | --- | --- |
| High | G01 G02 G05 G08 G11 G18 G20 G21 G28 G30 G34 G37 G38 G43 G52 | 15 |
| Medium | G03 G04 G06 G09 G10 G12 G13 G14 G15 G16 G17 G19 G22 G23 G24 G25 G26 G29 G31 G32 G33 G35 G36 G39 G40 G41 G42 G44 G45 G46 G47 G49 G50 G53 G54 | 35 |
| Low | G07 G27 G48 G51 G55 G56 G57 | 7 |
| Total | | 57 |

Suggested order of work (each step needs no web app):
1. G01, G02, G05, G52: install, launch, model check and plain errors. Without these she never reaches a screen.
2. G08, G11, G10, G37, G38: the menus and the commands she must type.
3. G20, G21, G28, G34: the words and numbers that decide a debate.
4. G43, G44: the result she came for.
5. The rest, by stage.

### 11.2 Plain-language glossary

Rules for the screen text: use the plain term, add the one-line explanation on first use, and never show a slug, a file name, "JSON" or an English word. The current term stays in the CLI and in the saved files.

| Current term | Plain Spanish | One line to show on screen |
| --- | --- | --- |
| situación | conversación (o "situación" con explicación) | "Es la conversación que quieres simular, por ejemplo una reunión de vecinos." |
| slug / identificador | (no se muestra) | "El programa le pone un nombre interno. Tú solo ves el nombre que escribiste." |
| brief | descripción de la situación | "Aquí cuentas qué pasa. Todos los personajes lo saben." |
| conocimiento privado | lo que solo sabe esta persona | "Un secreto o un dato que los demás no conocen. Es opcional." |
| agente | personaje | "Cada personaje es alguien que participa en la conversación." |
| elenco / cast | tus personajes | "Todas las personas que has creado. Puedes usarlas en varias conversaciones." |
| arquetipo | tipo de persona | "Una frase corta que dice cómo es, por ejemplo 'jefa cansada'." |
| parámetros | cómo es su carácter | "Cinco rasgos que cambian cómo discute." |
| persuasibilidad (0-10) | cuánto se deja convencer | "Si es alto, cambia de idea con facilidad." |
| asertividad (0-10) | cómo defiende su idea | "Si es alto, habla con firmeza. Si es bajo, es más conciliadora." |
| verbosidad (0-10) | cuánto habla | "Si es alto, da respuestas largas." |
| emocionalidad (0-10) | razón o sentimiento | "Si es alto, usa más los sentimientos que los datos." |
| estilo argumental | cómo convence | "Con lógica, con ejemplos de su vida, citando a quien sabe, o con valores." |
| línea roja | lo que no acepta | "Si alguien lo cruza, el programa te avisa." |
| briefing | lo que piensa al empezar | "Antes del debate, cada personaje se forma una idea sobre el tema." |
| generar briefings | hacer que la IA piense su punto de partida | "La IA escribe qué piensa cada uno. Tarda unos minutos." |
| override / fijar opiniones | decidir yo lo que piensa | "Lo que tú decidas se respeta. Lo demás lo decide la IA." |
| postura (a favor / en contra / abstención) | si está a favor, en contra o no se decide | "Su posición ante el tema." |
| confianza (0-100) | qué tan segura está | "0 es nada segura. 100 es totalmente segura." |
| revisado / sin revisar | ya lo miré / falta que lo mire | "Mira el resultado de la IA y confirma que te gusta." |
| origen: fijado / IA / editado / por defecto | lo decidiste tú / lo pensó la IA / lo cambiaste tú / valor inicial | "Quién puso este dato." |
| relación (confía en, rival de) | cómo se llevan | "Opcional. Por ejemplo, 'Ana desconfía de Luis'." |
| ejecución / run | intento | "Cada vez que preparas a los personajes empieza un intento nuevo. Los anteriores se guardan." |
| re-ejecutar | empezar de nuevo con los cambios | "Los personajes vuelven a pensar con lo último que cambiaste. Tu trabajo anterior se guarda." |
| instantánea | copia de cuando empezó | "Una foto de los personajes en ese momento." |
| debate | debate | "Los personajes hablan de dos en dos, en privado. Tú diriges." |
| moderador | tú, que diriges | "Tú decides cuándo parar, preguntar o votar." |
| ronda | vuelta | "Una vuelta en la que todos hablan con alguien." |
| turno | intervención | "Cada vez que un personaje habla." |
| pareja / discusión | conversación de dos | "Dos personajes hablan a solas." |
| pleno / plenario | reunión general | "Al final, todos oyen todo lo dicho antes de votar." |
| quiere terminar | quiere dejar de hablar | "Un personaje cree que ya dijo todo." |
| limitado (por persuasibilidad) | se resistió a cambiar más | "Quería cambiar mucho, pero su carácter no se lo permitió." |
| votación / quorum / sin quorum | votación / no votaron suficientes | "Hacen falta votos de al menos la mitad para decidir." |
| recuento ponderado | recuento según seguridad | "Cuenta más a quien está más seguro. Solo es informativo." |
| comandos (pause, vote, close, q) | órdenes (pausa, votar, cerrar, salir) | "Escribe una palabra y pulsa Enter." |
| fact | dato para todos | "Algo que todos los personajes oyen." |
| ask | pregunta privada | "Solo la oye un personaje." |
| replay / repetición | volver a ver el debate | "Mira lo que pasó, sin gastar tiempo de la IA." |
| exportar markdown | guardar como documento | "Crea un archivo que puedes abrir y mandar." |
| plantilla | modelo de situación | "Un punto de partida: reunión, negociación o juicio." |
| duplicar | hacer una copia | "Copia para probar cambios sin tocar la original." |
| migrar | arreglar datos de una versión anterior | "Lo hace el programa. No se borra nada." |
| modelo / opencode | la inteligencia artificial (IA) | "El programa que escribe las respuestas." |
| MODO DEMO / --fake | prueba con respuestas inventadas | "No usa una IA real. Sirve para aprender." |
| Ctrl+C | (no se enseña) | "Escribe B para volver. Escribe pausa para parar." |
| `.fin` | "Terminé" | "Escribe .fin solo, en una línea, cuando termines." |
| JSON / SDK / PATH | (no se muestran) | "Los detalles técnicos están en 'Ayuda técnica'." |

### 11.3 What needs the later web app

Short list. The terminal app cannot reach the grandma bar on these points, even after every fix in 11.1.
- No terminal at all. A terminal window, the console font, Ctrl+C and the black screen stay as long as the app runs in one.
- Install and launch with one click, with no `.bat` file, no Python and no PATH. Updates also need to be automatic.
- Buttons, forms and lists that she clicks. The terminal always asks her to type a number or a letter.
- Sliders and word scales for the five character parameters. In the terminal she picks from a typed list.
- A real text box for the brief and secrets, with no separate Notepad window, no `#>` header and no `.fin`.
- A live debate with large "Pausar", "Votar" and "Preguntar" buttons and clear speech bubbles. The terminal shows a table, arrows and a typed prompt.
- A model sign-in screen ("Entrar con tu cuenta") in place of credentials in a program she cannot configure.
- Documents she can open with a double-click: a "Descargar PDF" button in place of `.md` files in a folder.
- Undo and "¿Seguro?" dialogs with a clear picture of what changes, in place of typed S/N answers.

### 11.4 Open decisions for the owner

- DECIDED (2026-12-13): model access is set up once by the person who installs the app. A first-run setup assistant asks for the connection and has a "Probar conexión" button. The end user never sees this setup. If the model fails later, the app tells her in plain Spanish to ask the person who installed it ("Pedile ayuda a quien te lo instaló"), and keeps the technical text in "Detalles técnicos". Rejected: a key hidden in the app (anyone can extract it, and the installer pays), her own account (sign-up fails the bar), a local model (heavy, slow, weaker debates).
- DECIDED (2026-12-13): the app must work on Windows, macOS and Linux. Install and launch use `uv`, which installs the correct Python, builds the environment and starts the app in the same way on the three systems. All launch logic stays in one place. Three thin launchers call `uv`: `Simulador.bat` (Windows), `Simulador.command` (macOS, opens on double-click) and `simulador.sh` (Linux). The installer does not need Python installed first. A packaged executable per system is postponed to the web-app stage.
- DECIDED (2026-12-13): fix the two Windows-only points found in the code. (1) The text editor (`src/config.py:69`): on macOS and Linux without `$EDITOR` the app falls back to typing in the terminal and ending with `.fin`. Open the system graphical editor instead (TextEdit on macOS, the desktop text editor on Linux), and keep `.fin` only as the last fallback. (2) The error text in `src/llm/opencode_adapter.py:132` names the Windows-only path `.venv\Scripts\python.exe`. Make it plain Spanish and not specific to one system.
- DECIDED (2026-12-13): the personality parameters show as word scales by default (for example "Se deja convencer: muy poco"). Each word maps to a fixed number range, so no precision is lost. The numbers stay available behind "Ajustar con números". In that view each parameter must make clear what low and high mean: show both ends in plain words (for example "0 = no se deja convencer nunca · 10 = cambia de opinión enseguida"), and show the matching word next to the number as the user changes it.
- DECIDED (2026-12-13): on screen, "situación" becomes "Tema de debate" and the step "Briefing" becomes "Preparación". The five steps read: Tema → Personajes → Preparación → Debate → Resultado. Only the screen text changes. The CLI subcommands, the file names and the code keep the current names.
- DECIDED (2026-12-13): the live debate uses a Spanish key bar by default, always visible at the bottom: "P Pausar · D Agregar un dato · G Preguntar a un personaje · V Votar ya · S Salir". A key asks for the missing value with a numbered list (for example "¿A quién le preguntás?" lists the characters), so no slug is typed. Typed commands stay for advanced use, in Spanish ("pausar", "dato", "preguntar") and in English ("pause", "fact", "ask"). No command is removed.
- DECIDED (2026-12-13): no length presets. The debate configuration keeps its current questions. Only the plain-language wording and a one-line explanation per question (finding G34) apply.
- DECIDED (2026-12-13), for now: the app keeps asking for the private text of each character, one by one, and the Tema step stays pending while one is missing. Only the plain-language wording applies: explain what a private text is and why it is asked. A single optional prompt can be reconsidered later.
- DONE (2026-12-13): the English text fields of the example characters `elena-marchetti` and `marcus-vale` (archetype, values, speaking_style, red_lines, background) are translated to Spanish. The owner approved each field. Slugs, names and parameters did not change. Old situations keep their own persona snapshots.
- DECIDED (2026-12-13), for now: export stays `.md` only. An `.html` export can be reconsidered later.
- DECIDED (2026-12-13): the app checks the model connection at start and only warns; it never blocks. On failure a yellow line at the top says, in plain Spanish, that the AI is not reachable, what still works, and to ask the person who installed it. Everything that does not use the model keeps working (write topics, edit characters, see results, compare). Each action that needs the model warns before the user types anything.
- DECIDED (2026-12-13): no separate "modo guiado". There is one mode. The workspace is guided by default: it shows the next suggested step large, with "Pulsa Enter para continuar", and puts the other options behind "Más opciones". The key `m` shows the full current menu. Reason: two interfaces for the same flow double the bugs, and the later web app replaces this layer.
- DECIDED (2026-12-13): no time estimate for now. Each model job shows its progress and elapsed time (for example "Pepe está pensando (2 de 4) · 0:42", which exists) plus a calm plain line such as "Cada respuesta suele tardar menos de un minuto. No cierres la ventana." An estimate from measured times of real saved debates can come later.

### 11.5 Check: every current feature and where it lives

No feature is removed. The "New place" column is where the feature is reachable after the fixes.

| Feature | New place |
| --- | --- |
| Hub list of situations, open by number or slug | Hub numbered menu. Slug stays as a typed shortcut |
| New situation (empty) | Hub "Empezar una conversación nueva" |
| New situation from a template | Same entry, choice "Desde un modelo". CLI `situation init --template` stays |
| Duplicate a situation | Hub "Copiar una conversación" and tools "Mis conversaciones y debates" |
| Tools menu (11 items) | Hub "Más opciones", in three groups. The 11 actions stay |
| Hub help | Hub "Ayuda", and the same key on every screen |
| Five-step pipeline, state, one suggested action | Workspace. Step names are renamed on screen (see G28) |
| Open a step by number 1-5 | Workspace "ir a un paso" |
| Re-run (`r`, `n`, `--new-run`, `debate rerun`) | "Empezar de nuevo con los cambios", in workspace "Más opciones" and step 3. Letter `r` stays |
| Brief editor and private texts | Step 1, same editor. `.fin` fallback stays for `--plain` and no editor |
| Manage agents (add and remove) | Step 1 "Quién participa". Slug input in "Opciones avanzadas" |
| Pick existing characters (reuse) | Step 1 checklist, and cast step "Usar personajes que ya tengo" |
| Generate characters with the AI | Cast step, "Crear personajes con ayuda de la IA" |
| Propose from a description | Same entry, "Descríbelo con tus palabras" |
| Edit field by field | Cast "Más opciones", and by number in the review list. English keys in "Opciones avanzadas" |
| Review pending parameters | Cast "Más opciones", and an automatic prompt after generate |
| Five parameters as numbers 0-10 and the four style tokens | "Ajustar con números (avanzado)", CLI `cast create/review`, saved JSON |
| Test interview of a character | Cast "Más opciones" and inside the review list ("Probar con preguntas") |
| Duplicate a character | Cast "Más opciones" and tools "Mis personajes" |
| Overrides (stance, confidence, opinion, clear) | Step 3 "Escribir yo lo que piensa alguien". CLI `override` stays |
| Build briefings, retry failed, regenerate one agent | Step 3 primary action and the review loop |
| Review and accept briefings, edit opinion, stance, confidence | Step 3 "Revisar lo que pensó cada uno" |
| Relations (add, edit, remove, propose with the AI) | Step 3 "Cómo se llevan entre ellos". CLI `relation` stays |
| Debate configuration (five settings) | Debate start "Ajustar con números (avanzado)". CLI flags stay. "Parejas en paralelo" stays marked as not available |
| Live debate panel and log | Debate screen. The table moves to "Ver detalle" and the key bar is added |
| Moderator commands (`pause resume step more fact ask status log vote close q help`) | Typed English words stay as aliases. Spanish words and a key bar are added |
| Ctrl+C pause and exit behavior | Unchanged, and now explained on screen |
| Result (official outcome, votes table, weighted tally, red-line flags, relations) | Step 5. Weighted tally, run and model move to "Ver más detalles" |
| Replay (step, full) | Step 5 "Volver a ver el debate". Letters stay |
| Export markdown | Step 5 "Guardar como documento". `--export md` stays |
| Compare two debates, toggle unchanged rows | Step 5 and tools "Mis conversaciones y debates" |
| List all debates (including old format) | Tools "Mis conversaciones y debates" |
| Migrate legacy situations | Offered automatically. Also tools "Ajustes y mantenimiento" and `migrate --dry-run` |
| Settings (model, editor, data folder) | Tools "Ajustes y mantenimiento". Flags and variables in "Opciones avanzadas" |
| Demo mode `--fake` | Hub "Probar sin inteligencia artificial". `--fake` stays |
| `--plain` and no-TTY mode | Unchanged |
| Every CLI subcommand (`situation cast override relation briefing debate transcript migrate`) | Unchanged. Exact technical messages stay in the CLI |
| `--data-root`, `--model`, `--log-level`, environment variables | Unchanged. Shown in "Opciones avanzadas" |
| Template data files | Unchanged |
| Legacy-format debate replay | Unchanged, tagged "guardado con una versión anterior" |

Removed features: none.
