# Creating profiles

A profile tells an AI how to work in a class of workspace. It is ordinary text
and Python, so it can be reviewed and changed without touching the Safari
controller.

Create one from the built-in workspace profile:

```bash
python3 webagent_dock.py create-profile research
```

This creates `profiles/research/` with:

- `handshake.md` — instructions sent to the AI after a workspace is selected.
- `brief.py` — optional context generator. It receives `--root`, `--scope` and
  `--mode`, writes Markdown to standard output, and must not crash the session.
- `profile.json` — human-readable metadata and intended permissions.

Add a workspace that uses the profile:

```bash
python3 webagent_dock.py add-workspace "Research notes" ~/Documents/research --profile research
```

Keep profile instructions specific. Tell the AI what it may change, what must
be confirmed first, and which checks to run. Never put secrets in a profile:
the handshake is sent to the connected AI web app.
