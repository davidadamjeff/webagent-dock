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
    peroptyx/{handshake.md,brief.py}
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

- **peroptyx** — Maps Search assessment. Brief reads the workflow state: active
  task, which mandatory artifacts exist, unconfirmed gate checks, next step.
- **messenger** — iMessage exports. Brief lists existing exports per person, the
  most active threads in `chat.db`, and the `messages_query.py` command shapes.
- **free** — pick any folder, describe the job yourself. Brief just orients:
  contents, recent changes, git state, which docs to read first.

## Start

1. Open the intended ChatGPT conversation in Safari.
2. Run `Bryggan.applescript`, or `Bryggan.app`.
3. **Pick a target.**
4. Pick a mode, if the target has any.
5. Pick a folder, if the target asks for one.
6. Describe in one line what ChatGPT should do (optional).

Bryggan then generates the brief, attaches to the tab, and sends one handshake
containing the protocol, the actions, the safety rules and the current state —
about 1500–2000 tokens. A cold session starts warm instead of being handed a
reading list.

## Safety

- Paths and `cwd` are confined to the selected target root.
- `allow_outside_project: true` lifts that; `allow_shell: true` separately
  unlocks shell syntax. They used to be one flag, which meant a routine
  `grep | head` disarmed every path check.
- The runner refuses `/`, `/Users`, `$HOME`, `$HOME/Library`, `/Volumes`,
  `/System` and anything shallower than three path components. There is no
  marker-file requirement any more: `messenger-skill` has no `AGENTS.md`, and a
  rule you must remember for every new folder is a rule you forget once.
- `sudo`, `ssh`, `vim`, `less`, `top` and friends are blocked. Inline
  interpreter code (`python3 -c`) is blocked — write a project-local script.
- Timeouts are enforced; processes run in their own group so a timeout kills the
  whole tree.
- Every job is archived under Bryggan's own `.bridge/sessions/`, never in the
  target folder. Pruned at 21 days on startup.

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
