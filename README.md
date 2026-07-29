# Bryggan

A local execution bridge between a ChatGPT conversation in Safari and any
project folder on this Mac.

**You start it deliberately**, when you want ChatGPT to take over a piece of
work — it is not an automatic failover. The point is economic: a flat-rate
ChatGPT web subscription is the cheap place to run work that reads a lot and
writes a little, so Bryggan exists for the moments when metered assistants are
unavailable or too expensive for the job.

The first thing it asks is **which project**. Targets live in `config.json`;
picking one decides the project root, the handshake, the brief, and often which
ChatGPT conversation to attach to.

## Layout

```text
Bryggan/
  Bryggan.applescript      Safari controller (UTF-8 - keep it so git can diff)
  bridge_runner.py         the JSON runner; does all file and process work
  bryggan_config.py        config reader for the AppleScript
  config.json              targets, chat defaults, retention
  test_bridge_runner.py    pytest suite
  profiles/
    _protocol.md           protocol + actions, shared by every handshake
    bryggan/{handshake.md,brief.py}
    messenger/{handshake.md,brief.py}
    free/{handshake.md,brief.py}
  .bridge/                 audit trail for ALL targets (gitignored)
```

Bryggan lives at the iCloud Drive root so every project folder is within easy
reach.

## Targets

`config.json` → `targets[]`. Each entry:

| Field | Meaning |
| --- | --- |
| `id`, `label` | identity, and the text shown in the picker |
| `root` | project root; everything the assistant does is confined here |
| `ask_root` | if true, pick the folder at run time instead |
| `handshake` | profile prompt template |
| `brief` | argv for the brief generator |
| `modes` | optional extra question (Peroptyx: live / simulator) |
| `conversation_url`, `project_fragment`, `conversation_fragment` | optional per-target ChatGPT tab, falling back to `chat` |

Placeholders: `{bryggan}`, `{root}`, `{icloud}`.

Adding a project is: one entry here, plus `profiles/<id>/handshake.md` and a
`brief.py`. Copy `profiles/free/` as the starting point — it is deliberately
generic.

### The three that ship

- **bryggan** — Bryggan itself. Brief carries git state, the provider table, the
  test count, and the traps this codebase has already sprung: the MacRoman/BOM
  problem, osacompile not catching undeclared variables, `contains ""` being
  false, and Council's streaming assumptions. It also warns that you are editing
  the bridge while the bridge is running.
- **messenger** — iMessage exports. Brief lists existing exports per person, the
  most active threads in `chat.db`, and the `messages_query.py` command shapes.
- **free** — pick any folder, describe the job yourself. Brief just orients:
  contents, recent changes, git state, which docs to read first.

## Start

**Double-click `Starta Bryggan.command`**, or from a terminal:

```bash
osascript ~/Library/Mobile\ Documents/com~apple~CloudDocs/Bryggan/Bryggan.applescript
```

> **Never open `Bryggan.applescript` in Script Editor.** It guesses the character
> encoding, guesses MacRoman, and saves it back as MacRoman without the BOM. That
> breaks every continuation glyph *and* strips comments: observed 2026-07-28, 157
> comment lines became 41 and the file stopped compiling with "Expected
> expression but found unknown token". `osascript` reads UTF-8 correctly and never
> writes to the file. If it happens anyway: `git checkout -- Bryggan.applescript`.

```bash
osascript ~/Library/Mobile\ Documents/com~apple~CloudDocs/Bryggan/Bryggan.applescript
```

No macOS dialogs. Bryggan attaches to the chat tab, sends a bootstrap prompt
carrying the protocol and the target menu, and then **the model asks you** which
project this is about. You only ever talk to one thing.

```text
Hej David! Vilket projekt vill du arbeta med?
  Bryggan - arbeta på bryggan sjalv [bryggan]
  Messenger-export - iMessage-historik [messenger]
  Fritt - jag väljer katalog och beskriver själv [free]
```

You answer in the chat. The model then sends a `set_target` job, which the
controller — not the runner — handles: it switches the project root, runs that
target's brief and returns it. `set_target` can be re-run at any time to change
project mid-session, and the choice is persisted to `.bridge/state.json`, so a
restart resumes instead of leaving the model believing a project is still
selected while the controller has forgotten.

For the free target, include the folder:

```json
{"schema_version":1,"id":"valj","action":"set_target","target":"free",
 "root":"/absolute/path"}
```

Until a target is chosen only `set_target` and `ping` are allowed; anything else
is refused with the menu attached rather than guessing a root.

**Ordinary conversation does not touch the bridge.** The listener reads only the
last message, only if it is from the model, and runs it only if it contains both
`BRIDGE:` and `:END:` around valid JSON. Prose, explanations and unmarked code
examples are ignored and polling continues, so you can discuss freely between
jobs. A fenced code block is preferred but not required — Gemini has been seen
emitting a perfectly valid block as plain text.

## Choosing a model

`config.json` → `providers`. Set `active_provider` to the id you want.

| Provider | Verified live | Notes |
| --- | --- | --- |
| `chatgpt` | yes | strongest DOM: a real message id plus two stop signals |
| `gemini` | yes | large context; sometimes emits the block as plain text |
| `meta` | yes | slow — 200 words took over 68 seconds |
| `claude` | no | has a stop button, so likely the sturdiest of the untested |
| `grok` | no | input selector `[contenteditable="true"]` is dangerously generic |
| `deepseek`, `qwen`, `mistral`, `kimi` | no | selectors present, never round-tripped |

Per provider: `input`, `send`, `assistant`, `stop`, `message_id_attribute`,
`send_mode` (`button`, or `enter` — Kimi has no send button) and `stable_polls`.
Only ChatGPT exposes a per-message id; elsewhere the dedupe signature falls back
to turn index plus content hash.

`verified: true` means somebody watched a full round trip, not that a selector
exists. A test enforces that, and each verified provider carries a `_note` about
what was actually tested. **Do not trust Council's assumptions**: it passes
"never streaming" for several services, and copying that left both Gemini and
Meta marked as having no generation signal when both in fact have one. Getting
that wrong matters, because the code block renders *before* generation finishes.

## Errors you will see

- **`BlockRejected`** — the block could not be parsed and did **not** run;
  `error.fix` says what to correct. Previously a malformed block was archived and
  silently ignored, which from the model's side is an unexplainable hang. Now it
  self-corrects: verified against Gemini with a deliberately broken block.
- **`_bridge`** — rides along on every result with the job number and target. Its
  `note` is adaptive: a correction right after a rejection, a light protocol
  reminder every tenth job, silent otherwise. About 40 tokens against a median
  result of ~417.

## Safety

- Paths and `cwd` are confined to the selected target root.
- `allow_outside_project: true` lifts that; `allow_shell: true` separately
  unlocks shell syntax. They used to be one flag, which meant a routine
  `grep | head` disarmed every path check.
- The runner refuses `/`, `/Users`, `$HOME/Library`, `/Volumes`,
  `/System` and anything shallower than three path components. There is no
  marker-file requirement any more: `messenger-skill` has no `AGENTS.md`, and a
  rule you must remember for every new folder is a rule you forget once.
- `sudo`, `ssh`, `vim`, `less`, `top` and friends are blocked. Inline
  interpreter code (`python3 -c`) is blocked — write a project-local script.
- Timeouts are enforced; processes run in their own group so a timeout kills the
  whole tree.
- Every job is archived under Bryggan's own `.bridge/sessions/`, never in the
  target folder. Pruned at 21 days on startup.

### Audit and retention

Every job is archived under Bryggan's own `.bridge/sessions/`, never in the
target folder — the controller hands the runner `--audit-root`, so pointing the
bridge at somebody else's project does not litter it.

At startup Bryggan prunes session directories older than 21 days **and** trims
`controller.log` and `bridge.log` to their most recent half once either passes
1 MB. Only the sessions were pruned before, and controller.log is the chatty one:
tab lookup alone produced 150 of 379 lines after a single day, which is why that
debug output now sits behind the `debugLogging` property (set it to `true` to get
it back while chasing a tab problem).

## Actions

`exec` · `search` · `read_file` · `replace_in_file` · `write_file` · `list_dir`
· `stat` · `shell` · `ping`

See `profiles/_protocol.md` — the same text ChatGPT receives — for the full
description. Notes worth repeating:

- `search` is a project-confined regex walk in Python. It exists so the everyday
  reason to reach for `shell` disappears.
- `replace_in_file` demands a unique match; ambiguity is refused rather than
  guessed. Previous content is kept as `before-edit.txt` in the job directory.
- `expect_exit_codes: [0,1]` for tools where non-zero is a normal answer
  (`grep` with no match, `diff` with a difference).

## Requirements

- macOS, Safari with **Develop → Allow JavaScript from Apple Events**.
- Accessibility permission for Bryggan/Script Editor to control Safari.
- System Python 3.9 is enough; no third-party packages.
- The messenger target additionally needs **Full Disk Access** for whatever runs
  Bryggan, since `~/Library/Messages/chat.db` is otherwise unreadable.

```bash
python3 -m pytest . -q          # 46 tests
python3 bridge_runner.py --self-test
osacompile -o /tmp/b.scpt Bryggan.applescript
```

## Verified live against ChatGPT, 2026-07-27

Three faults that only a real round trip could expose.

**The composer selector picked a hidden element.** The page holds two things
answering to `prompt-textarea`: a visible `div#prompt-textarea.ProseMirror` and
a hidden `textarea[name=prompt-textarea]`. The old selector went to
`querySelector`, which returns the first match in **document order, not selector
order**, so it chose the hidden one. Text would have landed in an invisible
element, ProseMirror would never have seen it, the send button would never have
rendered, and the controller would have waited forever.

**Pretty-printed JSON does not survive the composer.** ProseMirror converts each
run of indentation spaces into `U+00A0`, and the receiver's `JSON.parse` fails
with `Unrecognized token ' '`. `result.json` stays readable on disk; the chat
copy is compact, and a test asserts it has no consecutive spaces.

**ChatGPT appends its own UI text to `innerText`** — a collapsed long message
reads as `...\nVisa mer`. The probe required the block to *end with* `:END:`, so
a good request was rejected as invalid JSON. It now extracts *between* the
markers.

Confirmed end to end: prompt sent → ChatGPT replies with a `BRIDGE` block →
probe validates and canonicalises → runner executes → one session directory →
result posted back → parses intact with the real payload present.

One design decision was vindicated by accident. `confirmMessageLanded` checks
two independent signals, turn count and an emptied composer. Sending the first
message from `chatgpt.com` navigates to a new conversation and re-renders the
DOM, so the turn count still read 0 right after the click — the turn count alone
would have raised a false "message was not sent" after 20 seconds.

## History

**2026-07-26.** Two copies existed inside the Peroptyx repo, `bryggan/` and
`scripts/bryggan/`, added in the same commit and diverging silently. The
top-level one was an earlier draft and was not runnable: its AppleScript pointed
at a path that did not exist. The behavioural difference was the shell policy —
the old runner ran `action: shell` unconditionally. `test_bridge_runner.py`
still asserts the refusal so that hardening cannot be lost again.

**2026-07-27 (4.0).** Everything after the handshake was already sound; the
handover itself was not. Startup began asking for mode and scope and generating
a brief instead of pointing at ~1074 lines of documentation. Plus: config file
instead of a hardcoded conversation id, `insertText` instead of the clipboard,
verified sends, one audit directory per job with retention, compaction moved
into the runner, `search` and `replace_in_file`, `expect_exit_codes`,
`allow_shell` split from `allow_outside_project`, and the source converted from
MacRoman to UTF-8 so git can diff it.

**2026-07-27 (5.0).** Moved out of the Peroptyx repository into its own project
at the iCloud root — deliberately, rather than copying, because two copies is
exactly the failure documented above. Bryggan now serves any number of projects
through `config.json` targets, the root check was replaced by a
dangerous-root guard, and the audit trail moved to Bryggan's own folder so no
target gets littered with a `.bridge` directory.
