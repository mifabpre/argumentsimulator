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
