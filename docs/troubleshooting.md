# Troubleshooting

Start with the two built-in checks. They don't touch Safari:

```bash
python3 webagent_dock.py doctor
python3 bridge_runner.py --self-test
```

While WebAgent Dock runs, a Terminal window shows what it is doing. The same text is in `.bridge/controller.log`. It can
contain file names and output from your workspace, so read it through before you share it.

## It starts, but can't read the page

Safari has to allow it: turn on **Develop → Allow JavaScript from Apple Events**. In newer versions of
Safari it is in **Settings → Developer**. If there is no Develop menu, first turn on
**Settings → Advanced → Show features for web developers** in Safari.

## “Not authorized to send Apple events”

macOS asks once if Terminal may control Safari and System Events. If you said no, turn it on in **System Settings → Privacy
& Security → Automation**, under Terminal, and start again. Accessibility and Full Disk Access are not needed.

## “The chat input box did not become available”

- Sign in to the AI service in Safari, and wait until the page is ready before you start.
- The service may have changed its page. Its selectors are in `config.json`. Only services with `verified: true` have been tested.

## The AI says it did something, but nothing happened

Only a finished answer with a `BRIDGE:` block counts. Ask the AI to send the request as a block. If the block was wrong, the AI
gets the error back and can try again.

## “project root is too broad”

The home folder, system folders and whole disks can't be used. Choose a folder for the project.

## The AppleScript gives “unknown token”

Script Editor has saved it in another encoding. Get the file back with `git checkout Bryggan.applescript`, and start with
`Start WebAgent Dock.command`, which doesn't open Script Editor.
