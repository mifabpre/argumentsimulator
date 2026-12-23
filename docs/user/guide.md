# User manual

This manual explains how to install `argumentsimulator`, how to use the five steps of a debate topic and how to solve common problems. The screen text is in Spanish. This manual quotes the Spanish labels between backticks.

## Install the program

Two tools are necessary for the program. You install them one time on each computer. The program can download Python itself, but not these two tools.

1. Install `uv`. It prepares the program environment and starts the program. Use the official page `https://docs.astral.sh/uv/getting-started/installation/`.
2. Install `opencode`. It talks to the artificial intelligence. Use the official page `https://opencode.ai/docs/`.

After the installation, close the terminal window and open a new one. `LEEME.txt` gives the full installation text in Spanish, including the copy-and-paste commands for Windows, macOS and Linux.

Start the program with the launcher for your system:

| System | Launcher |
| --- | --- |
| Windows | Double-click `Simulador.bat` |
| macOS | Double-click `Simulador.command` |
| Linux | Start `simulador.sh` from the file manager or a terminal |

The first start needs internet access. The launcher finds `uv` and downloads Python and the program libraries. Do not close the window while it works. Later starts are fast.

Notes for macOS:

- If macOS says that the file comes from an unidentified developer, right-click the file, select `Abrir` and accept. You do this one time.
- If a browser downloaded the folder, remove the quarantine mark with `xattr -dr com.apple.quarantine <folder>`.
- If a double-click opens the file in a text editor, run `chmod +x Simulador.command` one time in a terminal inside the folder.

Notes for Linux: if the file has no execute permission, run `chmod +x simulador.sh` one time.

The program makes no desktop shortcut. You can make one by hand that points to the launcher of your system.

## First start and model access

The first TUI start opens the setup assistant (`Configuración de la inteligencia artificial`). The person who installs the program does this one time.

1. The assistant looks for `opencode`.
2. Select the model id in `provider/model` form, for example `opencode-go/deepseek-v4.1-flash`.
3. Select the sign-in entry. The assistant runs `opencode auth login` in the window. The provider keeps your credentials in the `opencode` store.
4. Select `Probar conexión`. The assistant makes one real request and reports the result.

The assistant stores the model id and the setup state in `<data_root>/settings.json`. The program never stores a key, a token or a password. If you select `Saltar`, the assistant does not open again by itself. You can open it later from `Herramientas` or with `python -m src setup`.

At each TUI start, when `start_check` is true in the settings file, the program runs one real request in the background. This is the start check. When the model does not answer, the screens show a notice. The program never stops you. Actions that need the model ask before they continue, and `No` is the default answer. Actions that need no model still work.

Demo mode is available with no model, no network and no sign-in. Select `Probar sin inteligencia artificial` on the start screen or start the program with `--fake`. The program invents the replies. It marks each record with `model=demo`, each persona with the prefix `demo-` and each debate id with `demo`.

## The start screen

The start screen lists your debate topics with a status line. A topic with `todo listo` needs nothing. A topic with `te falta: ...` shows its next action.

The menu has these entries:

- `Empezar un tema de debate nuevo`: create a topic.
- `Seguir con un tema que ya tengo`: select an existing topic by number.
- `Copiar un tema de debate`: make a copy of a topic.
- `Probar sin inteligencia artificial`: switch this session to demo mode.
- `Más opciones`: open the tools menu, the help and the exit entry.
- `Ayuda`: show the short help.
- `Salir`: close the program.

Push Enter to continue with the most recent topic. Type a number to select a menu entry. `b` goes back in a menu. `?` or `ayuda` shows the help of the current screen.

## The five steps

Each topic follows the same five steps:

1. `Tema`: the shared description and what each character knows in private.
2. `Personajes`: the characters that take part and their parameters.
3. `Preparación`: what each character thinks at the start.
4. `Debate`: the private conversations and the optional general meeting.
5. `Resultado`: the vote and the saved debate.

The workspace shows each step as `hecho`, `pendiente` or `bloqueado` and gives the reason. A panel titled `Lo siguiente` shows the one action that fits now. Push Enter to run that action. Type `1` to `5` to open a step. `M` shows more entries, including `R) Empezar de nuevo con los cambios` and `T) Herramientas`.

The program writes each change to disk as you go. Ctrl+C goes up one level and keeps your data. The program asks before it replaces existing text.

### Step 1: Tema

A topic has three parts:

- `Descripción del tema (todos la conocen)`: the shared text that every character knows. The developer documents call this text the brief.
- `Quién participa`: the characters in the debate. A debate needs at least 2 characters.
- `Lo que solo sabe un personaje`: optional private text for one character. Only that character reads it.

When you create a topic, select `Un tema vacío` or `Desde un modelo (reunión, negociación, juicio)`. A template fills the description skeleton and the debate settings. The template roles guide your character choices. The program does not store the role assignment.

A template description can contain parts inside `[[...]]`. Replace each part with your information and remove the brackets. The topic stays pending until you fill every gap.

You can change the description and the private text later from step 1. To change one character's private text, select `Lo que solo sabe un personaje` and then the character. If you remove a character from the topic, its private text stays on disk. Add the character again to restore the text.

### Step 2: Personajes

This step manages the global character cast. Each character has a name, an archetype, a description, values in priority order, a speaking style, red lines, background and five parameters:

| Parameter | Meaning |
| --- | --- |
| `persuasibility` | How easily the character changes its mind, from 0 to 10 |
| `assertiveness` | How directly the character attacks weak points, from 0 to 10 |
| `verbosity` | The maximum length of an argument, from 0 to 10 |
| `emotionality` | How much the character uses feelings, from 0 to 10 |
| `argument_style` | One of `logical`, `anecdotal`, `authority` or `ethical` |

The review screen shows each numeric parameter as a word and a number. Type the number of a field to change it. The program offers the five scale words for that parameter, plus `Ajustar con números` for a direct number. A word sets a fixed value unless the current number is already inside the word range.

The menu entries are:

- `Crear personajes con ayuda de la IA`: let the model invent several characters (`Que la IA invente varios`) or describe one character in your words (`Descríbelo con tus palabras`).
- `Usar personajes que ya tengo`: add existing characters to the topic.
- `Cambiar un personaje`: edit a saved character.
- `Mirar los personajes que faltan por revisar`: review a character with the `falta que lo mires` mark.
- `Probar un personaje con preguntas`: run a test interview.
- `Hacer una copia de un personaje`: make a copy under a new name.

The review screen lists every field with its current value. Type the number of a field to change it. Type the number of `Guardar` to keep the character. Type the number of `Probar con preguntas` to interview the draft. Type the number of `Cancelar` or `q` to leave without changes. `Opciones avanzadas` shows the internal field names in a table.

The program always reads an invalid value and shows a warning. It never changes a bad number to a good number without telling you. You must fix every bad value before `Guardar` works. The mark `falta que lo mires` stays until you review the character. A generated character starts with that mark.

A test interview asks 1 to 3 questions in a new session. It is not a debate. It does not write a character, a run or a debate. With a topic in step 3, the interview screen can offer the topic context. The character then knows the shared description, its own private text, its own briefing and its own relations. The screen shows the answer, the length limit and any self-reported red-line flag. You judge the answer. Select `g) Guardar esta conversación de prueba` to write a short log under `<data_root>/interviews/<character>/`.

### Step 3: Preparación

In this step each character forms a starting opinion, stance and confidence. The menu entries are:

- `Hacer que la IA piense su punto de partida`: build the briefings for the characters that need one.
- `Escribir yo lo que piensa alguien`: fix a stance, a confidence or an opinion for one character before the build.
- `Cómo se llevan entre ellos (opcional)`: set relations between characters.
- `Revisar lo que pensó cada uno`: review, edit or regenerate each briefing.
- `Empezar de nuevo con los cambios`: start a new run from the current characters.

An override fixes one or more fields for one character. Select `Escribir yo lo que piensa alguien`, then a character, then the field: `Si está a favor, en contra o no se decide`, `Cuánta seguridad tiene`, `Qué opina`, or `Quitar lo que decidí`. The build uses a fixed value for the chosen field and lets the model fill the others. When you fix all three fields, the character needs no model request.

A relation points from one character to another. The kinds are `trusts`, `distrusts`, `boss_of`, `reports_to`, `ally`, `rival` and `other`, with a free note of at most 300 characters. The TUI shows the Spanish label of each kind. Only the source character knows the relation. An agent sees its own relation about a partner when it meets that partner. In the plenary, an agent sees its own relation once, when the speaker first talks. Select `p) Que la IA proponga` to ask the model for ideas. The model sees the shared description and the public traits, not the private texts. You accept, discard or edit each idea. An idea never replaces a relation that you set.

A failed briefing shows a warning. The program keeps an earlier good briefing when a retry fails. A run with a partial result stays a draft, and the earlier run stays current. The status line names the characters with a failure. Select `Hacer que la IA piense su punto de partida` again to retry the missing characters.

If a character or a relation changes after a run, the workspace says that the run changed and suggests `Empezar de nuevo con los cambios`. The new run keeps the shared description, the private texts and your overrides. It uses the current characters. Your manual edits to the briefings are lost. Old runs and old debates stay on disk. The re-run confirmation says this before it starts.

### Step 4: Debate

Select `Empezar el debate` (the next action for step 4). The screen asks the debate settings:

| Question | Range | Default |
| --- | --- | --- |
| `¿Cuántas veces habla como mínimo cada personaje en cada conversación de dos?` | 1 to 20 | 5 |
| `¿Cuántas vueltas como máximo?` | 1 to 10 | 3 |
| `¿Hacer una reunión general antes de votar?` | yes or no | no |
| `¿Cuántas veces debe hablar cada uno antes de poder terminar antes de tiempo?` | 1 to 20 | 2 |
| `¿Cuántas conversaciones a la vez?` | 1 to 6 | 1 |

The parallel conversations entry is not active yet. The program runs the pairs one at a time and shows a notice when the value is more than 1.

If a briefing is not reviewed, the program asks before it starts. Type `S` to start or `N` to go back to `Preparación`.

The live debate shows a panel with the round, the state, the pairs and the current positions. At the bottom, the key bar shows the single-letter keys:

| Key | Action |
| --- | --- |
| `P` | Pause the debate. While paused, the same key continues. |
| `D` | Add a fact that every character hears at its next turn. |
| `G` | Ask one character a private question. |
| `V` | Go to the vote now. |
| `S` | Open the exit menu: leave, end without a vote, or return. |
| `?` | Show the help. |

A key acts only when the command line is empty. To type a command, push Enter on an empty line or start the line with `/`. The commands work in Spanish and in English:

| Word | Result |
| --- | --- |
| `pausar`, `pause` | Pause after the turns in progress. |
| `seguir`, `resume` | Continue an automatic debate. |
| `paso`, `step` | While paused, run one single turn. |
| `mas <n> [k]`, `more` | Add `k` turns to both characters of a conversation. The default is 2. |
| `dato [texto]`, `fact` | Add a public fact. Without text, the editor opens. |
| `preguntar [nombre] [texto]`, `ask` | Ask one character in private. Without a name, the program shows a list. |
| `estado`, `status` | Show the conversations and the current positions. |
| `registro`, `log` | Show everything that happened. |
| `votar`, `vote` | Start the vote now. The plenary runs first when it is active. |
| `cerrar`, `close` | End the debate without a vote. The outcome is `cerrado`. |
| `salir`, `q` | Leave the debate. The program keeps the record as `interrumpido`. |
| `ayuda`, `help` | Show the command help. |

The rules of the live debate are:

- Two characters talk in a private conversation. Only those two characters and the moderator read it.
- Each conversation lasts at least the minimum number of turns for each character.
- Both characters can agree to stop early: both must say `wants_to_end` in two turns in a row, and only after the early-end minimum turns each.
- An added fact reaches every character at its next turn. A private question reaches only the asked character and does not count as a turn. A private question does not change a stance.
- A character's confidence cannot move more than the persuasibility limit for that turn. The program shows the cap when it applies.
- An argument over the verbosity limit is cut at a sentence end and marked `recortado`.
- A character can flag a red line that it crosses or contradicts. The program shows the flag to you.

If you leave with `salir` or `S` and answer yes, the program keeps the debate with status `interrumpido`. A new process cannot continue an interrupted debate, because the model sessions end with the process. Replay the saved debate, or start a new one. Ctrl+C pauses a running debate. Ctrl+C at a paused prompt asks whether you want to leave.

### Step 5: Resultado

This step lists the saved debates of the topic. Select a debate to see its result. The screen shows the vote table, the official outcome, the red-line flags and, when present, the relations of the debate.

The official outcome is the plain majority of the valid votes:

- `a favor` or `en contra` when that side has more votes.
- `empate` when the two sides have the same count.
- `sin quorum` when fewer than half of the characters cast a decisive vote.
- `cerrado` when you end the debate without a vote.
- No outcome after an interruption or a failure before the vote.

A failed vote shows as `No respondió` and counts as `sin respuesta`. The screen also shows a confidence-weighted tally as information only. The weighted tally does not change the official outcome.

The actions are:

- `v) Volver a ver el debate`: replay the debate. The replay screen asks `¿Cómo quieres ver el debate?` with `p) Ver paso a paso`, `t) Ver todo el texto` and `x) Guardar como documento`. In step mode, push Enter for the next event, `T` for the full text or `S` to exit.
- `x) Guardar el debate como documento`: write a Markdown file in `<data_root>/exports/`. The program offers to open the folder.
- `c) Comparar con otro debate`: compare two v2 debates of the same topic. The table shows only the rows that differ. Type `t` to show or hide the rows that do not change.
- `d) Ver más detalles`: show the weighted tally, the run id, the model, the debate id, the seed and the log path.

You can also open the replay and the comparison from the tools menu.

## Where the program keeps your data

The data root holds every file. The default data root is the repository root. Change it with `--data-root <path>` or the environment variable `ARGSIM_HOME`.

```text
<data_root>/
  cast/<character>.json
  situations/<topic>/brief.md
  situations/<topic>/private/<character>.md
  situations/<topic>/runs/<run>/briefings.json
  situations/<topic>/debates/<debate>.json
  situations/<topic>/debates/<debate>.events.jsonl
  exports/<document>.md
  interviews/<character>/<interview>.json
  logs/argsim.log
  settings.json
```

The program writes each change immediately. A closed window keeps the work that the program wrote. The exports folder holds every saved document. A document name has the topic slug and the local date and time, for example a name like `debate-<topic>-<date>-<time>.md`. If the name exists, the program adds `-2`, `-3` and so on.

## Tools and settings

Select `T` on the workspace or `Más opciones` on the start screen to open `Herramientas`. The menu groups are:

- `Mis personajes`: `Ver mis personajes`, `Cambiar un personaje`, `Hacer una copia de un personaje`.
- `Mis temas de debate y debates`: `Ver todos mis temas de debate`, `Hacer una copia de un tema`, `Ver todos los debates (también los guardados con una versión anterior)`, `Volver a ver un debate guardado`, `Comparar dos debates`, `Ver los modelos de tema`.
- `Ajustes y mantenimiento`: `Ajustes (inteligencia artificial, editor, carpeta de datos)`, `Configurar la inteligencia artificial (asistente)`, `Arreglar temas guardados con una versión anterior`.

The `Ajustes` screen has these entries:

1. `Inteligencia artificial: <model> · Cambiar`: change the model and try the connection.
2. `Programa para escribir textos: <editor> · Cambiar`: select the system editor, type here in this window, or type another command.
3. `Dónde se guardan tus cosas: <folder> · Abrir la carpeta`: open the data folder in the file manager.
4. `Opciones avanzadas`: show the model, the editor, the data root and the log path.
5. `Configurar la inteligencia artificial (asistente)`: run the setup assistant again.

The editor choice `Escribir aquí, en esta ventana` is the same as `ARGSIM_EDITOR=none`.

## Multiline text and the editor

For a long text, the program opens your editor: Notepad on Windows, TextEdit on macOS with `open -e`, or `xdg-open` on Linux. Write the text, keep the file and close the window. On macOS and Linux, the editor returns at once, so the program asks whether you finished.

Without an editor, type the lines and finish with a line that says only `.fin`. The `.fin` block is also the fallback when the editor does not open. `ARGSIM_EDITOR` selects the editor command or the value `none`.

## The command line

The command line runs the same operations as the TUI for scripts and advanced users. Start with `python -m src` or `python main.py`. Global flags go before the subcommand.

```text
Global flags: --data-root, --log-level, --model, --plain, --fake, --help
```

The exit codes are 0 for success, 1 for a handled error, 2 for a usage error and 130 for Ctrl+C.

Common subcommands:

```text
situation init --name <name>
situation list
situation status --name <name>
situation show --name <name>
situation edit --name <name>
situation add-agent --name <name> --agent <slug>
situation remove-agent --name <name> --agent <slug>
situation duplicate --from <slug> --title <name>
situation private edit --situation <slug> --agent <slug>
cast generate --count <n>
cast propose
cast list
cast review --slug <slug>
cast create
cast interview --slug <slug> [--situation <slug>] [--question <text>] [--save-log]
cast duplicate --slug <slug> --name <name>
cast edit --slug <slug>
override show --situation <slug>
override set --situation <slug> --agent <slug> [--stance <value>] [--confidence <n>] [--opinion <text>]
override clear --situation <slug> --agent <slug> [--field <name>]
relation show --situation <slug>
relation set --situation <slug> --from <slug> --to <slug> --kind <kind> [--note <text>]
relation clear --situation <slug> [--from <slug> --to <slug> | --all]
relation propose --situation <slug> [--accept]
briefing build --situation <slug> [--agents <slugs>] [--new-run] [--yes]
briefing show --situation <slug>
briefing review --situation <slug> [--agent <slug>]
briefing accept --situation <slug> [--agent <slug>]
debate run --situation <slug> [--min-turns <n>] [--max-rounds <n>] [--early-end-after <n>] [--plenary] [--parallel <n>] [--model <id>] [--fake] [--yes] [--no-input]
debate rerun --situation <slug>
debate list [--situation <slug>]
debate replay <ref> [--situation <slug>] [--step] [--export md]
debate compare <ref-a> <ref-b> [--situation <slug>] [--all]
transcript show --situation <slug>
transcript list
setup [--check]
migrate [--dry-run]
```

Example of a full demo debate with no network, on a topic with at least 2 characters:

```powershell
python -m src --fake briefing build --situation mi-situacion
python -m src --plain --fake debate run --situation mi-situacion --yes --max-rounds 1
```

Example of a Markdown export with the command line:

```powershell
python -m src debate replay <debate-id> --situation mi-situacion --export md
```

Environment variables:

| Variable | Effect |
| --- | --- |
| `ARGSIM_HOME` | The data root when `--data-root` is absent |
| `OPENCODE_MODEL` | The model id when `--model` and `settings.json` do not set one |
| `ARGSIM_EDITOR` | The editor command, or `none` for the `.fin` block |
| `ARGSIM_LLM_TIMEOUT` | Seconds per model request, default 300 |
| `ARGSIM_LOG_LEVEL` | The log level when `--log-level` is absent |

## Migration of older topics

An older topic folder has no `situation.json`. At program start, the program finds these folders and adds the v2 files. It never removes or rewrites the old files. If a topic shows a message about an old format, push Enter to fix it. `Herramientas` also has `Arreglar temas guardados con una versión anterior`. The migration is safe to start again.

## Troubleshooting

| Message or problem | What to do |
| --- | --- |
| `Falta una herramienta del programa (uv)` | Install `uv`. Close the window, open a new one and start the program. |
| `El programa no pudo arrancar` | Check the internet connection on the first start. Start the program again. |
| `Falta un componente del programa (opencode)` | Install `opencode` and start the program again. Ask the installer for help. |
| `La IA no responde ahora` | The start check or a model request failed. Use actions that need no model. Check the connection and the credentials. |
| `No pude leer un tema` or `No pude leer un personaje` | The program skips a damaged file or a file with a bad name. Create it again or ask the installer. |
| The editor does not open | The program switches to the `.fin` block. Type the text and `.fin` on its own line. |
| The program closed by an error | The saved data stays. The traceback is in `<data_root>/logs/argsim.log` or in `logs/crash-<stamp>.txt`. |
| A debate shows `interrumpido` | The program closed, or you left the debate. Open the saved debate in `Resultado` or start a new one. |
| `sin quorum` | Fewer than half of the characters cast a decisive vote. Start a new debate or accept the result. |
| The model id does not work | Run `python -m src setup --check`, select another model or ask the installer. |
| The setup assistant does not open | Open `Ajustes` and select `Configurar la inteligencia artificial (asistente)`. |

## Related documents

- [project.md](../../project.md) holds the project glossary and the document map.
- [docs/developer/architecture.md](../developer/architecture.md) describes the modules and the data flow.
- [docs/developer/run-and-test.md](../developer/run-and-test.md) gives the development commands.
- [docs/agents/map.md](../agents/map.md) gives the file map for agents.
