# Protocol

When a local action is needed, reply with exactly one fenced block containing:

```text
BRIDGE:
{"schema_version":1,"id":"short-unique-id","action":"exec","argv":["/bin/pwd"],"cwd":"."}
:END:
```

Write nothing outside that block. Run one job at a time. When you receive a
`BRIDGE_RESULT` JSON response, use it before continuing.

## Actions

- `exec` — run a process with an argument list. Prefer this action.
- `search` — search workspace content or filenames.
- `read_file` — read a file.
- `replace_in_file` — make one exact, unique replacement.
- `write_file` — create a new file or replace an entire file deliberately.
- `list_dir`, `stat` — inspect the workspace.
- `shell` — only for syntax such as pipes and redirects; requires
  `allow_shell: true`.
- `ping` — check that the bridge is alive.
- `shutdown` — end the current WebAgent Dock session when the user asks.

## Rules

- Prefer `exec` with `argv`. Inline interpreter code such as `python3 -c` is
  blocked; create a workspace-local script instead.
- Paths and command working directories are confined to the selected workspace.
  `allow_outside_project: true` is an explicit exception and needs user approval.
- Set `expect_exit_codes: [0,1]` when a non-zero exit code can be expected, for
  example an empty search or a diff with changes.
- Set a longer `timeout_seconds` for long-running work. The default is 120.
- Do not use `sudo` or interactive programs.
- Check calculated totals and dates through the bridge rather than estimating.

## Results and audit trail

Every job is archived under WebAgent Dock’s `.bridge/sessions/` directory.
Large results are shortened for the chat but retained locally; the result
includes the path to the full file.
