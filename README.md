# WebAgent Dock

> A local bridge that lets AI web apps like ChatGPT and Gemini read and edit files and run commands on your Mac.

WebAgent Dock turns a browser-based AI conversation into a deliberately started,
workspace-scoped agent session. It watches for structured requests in Safari,
runs them locally, returns the result to the chat, and saves an audit trail.

It is an unofficial, local-only integration. Browser UI changes can break a
provider adapter, and you should review the terms of any AI service you connect.

## What it does

- Connects a Safari tab for ChatGPT, Gemini, Meta AI and experimental adapters.
- Lets the AI inspect and edit files, search a workspace, and run commands.
- Keeps paths inside the selected workspace by default.
- Records each job locally under `.bridge/` for review.
- Lets you create profiles and add workspaces without editing the controller.

## Quick start

Requirements: macOS, Safari, Python 3.9+, and Safari’s **Develop → Allow
JavaScript from Apple Events** setting. Grant the launcher Accessibility access
when macOS asks.

```bash
git clone https://github.com/YOUR-USER/webagent-dock.git
cd webagent-dock
python3 webagent_dock.py init
python3 webagent_dock.py doctor
open "Start WebAgent Dock.command"
```

Open a supported AI web app in Safari before starting. The AI will ask which
workspace to use. Choose **Choose a workspace** and provide an absolute folder
path, or add a named one first:

```bash
python3 webagent_dock.py add-workspace "My project" ~/Code/my-project
```

## Make it yours

Your personal settings live in `config.local.json`, which is ignored by Git.
The shared `config.json` is a safe starter configuration.

Create a profile when you want different instructions or a custom project brief:

```bash
python3 webagent_dock.py create-profile research
python3 webagent_dock.py add-workspace "Notes" ~/Documents/notes --profile research
```

A profile is just a folder under `profiles/` containing a `handshake.md` and
optional `brief.py`. Start with the generated copy, then edit its instructions.
See [creating profiles](docs/creating-profiles.md).

## Safety model

WebAgent Dock is powerful: a web AI can ask to edit files and run programs. It
is intended for one person using their own machine, with a workspace selected
deliberately for each session.

- The home directory, system directories and volumes cannot be selected as a
  workspace root.
- File operations and command working directories stay inside that workspace.
- Shell syntax and outside-workspace access require explicit request flags.
- Every job is recorded locally; do not commit `.bridge/`.

Do not point it at folders containing secrets or data you would not want sent to
the connected AI service. Read the full [security notes](docs/security.md)
before enabling broad permissions.

## Project layout

```text
WebAgent Dock/
  Bryggan.applescript       Safari controller (legacy filename)
  bridge_runner.py          validated local action runner
  bryggan_config.py         configuration reader (legacy filename)
  webagent_dock.py          init, profile, workspace and doctor helper
  config.json               public defaults
  config.local.json         your private settings (ignored)
  profiles/                 reusable AI workflows
  docs/                     extension and safety guides
```

## Verification

```bash
python3 -m pytest . -q
python3 bridge_runner.py --self-test
osacompile -o /tmp/webagent-dock.scpt Bryggan.applescript
```

## Contributing

Provider selectors are intentionally data-driven in `config.json`. If a web app
changes, add or update its selectors, mark it unverified until a full real
round-trip has been tested, and include a regression test where possible.

WebAgent Dock is released under the [MIT License](LICENSE).
