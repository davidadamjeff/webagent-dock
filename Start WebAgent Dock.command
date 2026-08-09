#!/bin/zsh
# Start WebAgent Dock without opening the AppleScript in Script Editor.
cd "$(dirname "$0")" || exit 1
exec osascript ./Bryggan.applescript
