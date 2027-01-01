# WebAgent Dock

[![Tests](https://github.com/davidadamjeff/webagent-dock/actions/workflows/tests.yml/badge.svg)](https://github.com/davidadamjeff/webagent-dock/actions/workflows/tests.yml)

> Let the AI you already chat with in Safari (ChatGPT, Gemini, Claude …) read, edit and run things in a folder on your Mac, without spending your Codex or Cowork quota.

WebAgent Dock is a local, auditable bridge for AI web apps such as ChatGPT and Gemini. Start it deliberately from your Mac, choose a workspace, and the AI can read and edit files or run commands inside that workspace.

It is for people who want the hands-on workflow of a coding agent while using the AI subscription they already pay for in the browser. No API keys, no hosted relay: it drives the Safari tab you already have open.

## At a glance

- **Local-first:** the bridge runs on your Mac; there is no hosted relay.
- **Workspace-scoped:** file access and command working directories stay inside the folder you selected.
- **Auditable:** every structured request and result is saved locally.
- **Customizable:** define named workspaces and copy a profile for a new workflow—without editing the Safari controller.
- **Deliberate:** normal chat does nothing. A local action requires a marked, structured request.

> [!WARNING]
> This project gives a web-based AI the ability to act on files and commands on your machine. Use a dedicated workspace, review what you connect, and never point it at secrets or private archives you would not share with that AI provider.

## Quick start

**Requirements:** macOS, Safari, Python 3.9+, and an account with a supported AI web app. In Safari, enable **Develop → Allow JavaScript from Apple Events**. macOS will also ask whether Terminal may control Safari and System Events.

```bash
git clone https://github.com/davidadamjeff/webagent-dock.git
cd webagent-dock
python3 webagent_dock.py init
python3 webagent_dock.py doctor
open "Start WebAgent Dock.command"
```

If something doesn't work, see [troubleshooting](docs/troubleshooting.md).

Open ChatGPT, Gemini, or another configured service in Safari before launching. The AI will ask which workspace to use. Choose **Choose a workspace** and give it an absolute path, or add a reusable workspace first:

```bash
python3 webagent_dock.py add-workspace "My project" ~/Code/my-project
```

## How it works

```text
AI web app in Safari
        ↓ structured request
WebAgent Dock controller
        ↓ validated local action
Selected workspace on your Mac
        ↑ result + local audit trail
```

The controller only runs a request when the AI’s latest response contains a valid `BRIDGE:` block. It validates that request, invokes the local runner, and posts the result back to the same conversation.

## What the AI can do

Within the selected workspace, it can:

- inspect folders and files;
- search project content;
- make narrow or whole-file edits;
- run non-interactive commands and tests; and
- return results to the browser conversation.

Shell syntax and access outside the workspace are explicit exceptions, not defaults. The home directory, system directories, and volumes cannot be used as workspace roots.

## Make it yours

Your personal configuration lives in `config.local.json`, which is ignored by Git. Create named workspaces and copy the generic profile for a custom workflow:

```bash
python3 webagent_dock.py create-profile research
python3 webagent_dock.py add-workspace "Research notes" ~/Documents/notes --profile research
```

A profile is a small folder under `profiles/` containing:

- `handshake.md` — instructions sent to the AI after a workspace is selected;
- `brief.py` — optional context generator; and
- `profile.json` — human-readable metadata.

Read [Creating profiles](docs/creating-profiles.md) for the full guide.

## Supported services

The included configuration has adapters for ChatGPT, Gemini, Meta AI, Claude, Grok, DeepSeek, Qwen, Mistral, and Kimi, with selectors for both English and Swedish UI labels. Browser automation is inherently fragile; only adapters marked `verified: true` in `config.json` have completed a real end-to-end test. If a service changes its UI, update the selectors and test the full round trip before relying on it.

## Privacy and safety

WebAgent Dock is not an operating-system sandbox. It is designed for one person present at their own Mac.

- The connected AI provider receives whatever workspace content and command output the conversation requests.
- The bridge keeps a local `.bridge/` audit trail, which can itself contain sensitive filenames and output.
- Do not commit `.bridge/` or `config.local.json`.
- Check the terms and privacy policy of each connected AI service.

Read the complete [security notes](docs/security.md) before using it with real work.

## Development

```bash
uv run --with pytest python -m pytest . -q
python3 bridge_runner.py --self-test
osacompile -o /tmp/webagent-dock.scpt Bryggan.applescript
```

The Safari controller and configuration reader retain legacy filenames while the project transitions from its original internal name. They are part of the public interface only through the launcher and configuration helper above.

## Contributing

Contributions are welcome, especially provider-adapter fixes, clearer setup guides, and small reusable profiles. Keep changes local-first, conservative by default, and covered by a test where practical.

Licensed under [MIT](LICENSE).
