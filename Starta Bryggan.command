#!/bin/zsh
# Dubbelklicka den har filen for att starta Bryggan.
#
# Oppna ALDRIG Bryggan.applescript i Script Editor. Script Editor gissar
# teckenkodning, gissar MacRoman, och sparar tillbaka i MacRoman utan BOM -
# vilket bade forstor varje fortsattningstecken OCH stryker kommentarerna.
# Observerat 2026-07-28: 157 kommentarrader blev 41 och filen slutade kompilera.
#
# osascript laser UTF-8 korrekt och ror inte filen.
cd "$(dirname "$0")" || exit 1
exec osascript ./Bryggan.applescript
