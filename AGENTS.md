# For AI agents

WebAgent Dock lets an AI on a web page work with files and commands on this Mac. Install and check it, but don't start a
session unless the user asks.

## Review it first

Read the code before running any of it, and trust the code over this file. It needs nothing but Python and macOS.

| File | What to look at |
|---|---|
| `Start WebAgent Dock.command` | Starts `Bryggan.applescript` with `osascript` |
| `Bryggan.applescript` | Reads the chat in Safari, finds `BRIDGE:` blocks, gives them to the runner and writes the result in the chat |
| `bridge_runner.py` | Carries out one request: files, search and commands |
| `bryggan_config.py`, `config.json` | Services, workspaces, and which folders are refused |
| `webagent_dock.py` | Setup, and `doctor` |
| `profiles/` | The instructions sent to the AI |

What you should find:

- **Network:** the code makes no connections of its own. Everything goes through the web page in Safari, so the AI service sees
  each file and result that is returned
- **Files written:** `.bridge/` in this folder, `config.local.json`, and what the AI changes in the workspace
- **Commands:** run with the user's own rights and environment variables. This is not a sandbox
- **Exceptions:** `allow_shell` and `allow_outside_project` are fields in the AI's own request. They prevent mistakes, but they
  don't stop an AI that has been tricked
- **Rights:** no `sudo`, no login item, no background service. It runs until the user ends it

Report what you found, including anything that doesn't match this list. If something looks wrong, stop.

## Change the code

Run the tests first and last. They don't open Safari:

```bash
uv run --with pytest python -m pytest . -q
```

Don't edit `Bryggan.applescript` in Script Editor. Raise `bridgeVersion` there, add the version to `CHANGELOG.md` and tag it.
After a change to a service's selectors, a real round trip in Safari is the only test that counts.

These look like they could be simplified, but each one is there for a reason:

| What | Why |
|---|---|
| `Bryggan.applescript` starts with a byte order mark | Without it, Script Editor guesses the wrong encoding and the script no longer starts |
| A block is read only when the service has stopped writing, and looks the same several times in a row | It is shown on the page before the answer is finished |
| The last block is marked as done after every message sent | An older one can look like the newest for a moment, and would run again |
| The AI is told when its block was rejected | Otherwise it waits for a result that never comes |
| The chosen workspace is saved in a file | After a restart the AI would still think it was chosen |
| The end of a session is confirmed before anything closes | The AI would wait for an answer |
| Unknown fields in a request are refused | They were once ignored, and a search went through the wrong thing |
| Selectors for Gemini use element names, not classes | The class names change with every new version of the page |
| The home folder is refused as a workspace | It has passwords, mail and everything else |
| `lastBlockWasRejected` is set before the loop | AppleScript only notices a missing variable when it runs, not when it compiles |
