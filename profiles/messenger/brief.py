#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bryggan handover brief for the messenger-skill target.

Same contract as every profile brief: takes --root, --mode, --scope, prints
markdown to stdout, and NEVER raises. A brief that crashes at the handover
moment is worse than no brief.

What matters here is different from Peroptyx. There is no workflow gate; the
useful orientation is which conversations have already been exported, how fresh
they are, and the exact command shape for producing a new one.

Python 3.9 compatible, stdlib only.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

CHAT_DB = Path.home() / "Library/Messages/chat.db"
EXPORT_RE = re.compile(r"^David-([A-Za-zÅÄÖåäö0-9]+)-(\d{4}-\d{2}-\d{2})-(\d{4}-\d{2}-\d{2})")

ROOT = Path.home() / "Library/Mobile Documents/com~apple~CloudDocs/01_Projekt/Utveckling/messenger-skill"


def guarded(label: str):
    def decorate(function):
        def wrapper(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                return ["_%s kunde inte laddas: %s_" % (label, str(exc)[:200])]
        return wrapper
    return decorate


def age(path: Path) -> str:
    try:
        minutes = int((datetime.now() - datetime.fromtimestamp(path.stat().st_mtime)).total_seconds() // 60)
    except OSError:
        return "?"
    if minutes < 60:
        return "%d min sedan" % max(minutes, 1)
    if minutes < 60 * 24:
        return "%d h sedan" % (minutes // 60)
    return "%d dygn sedan" % (minutes // (60 * 24))


@guarded("Befintliga exporter")
def section_exports() -> List[str]:
    files = [p for p in ROOT.glob("David-*") if p.is_file()]

    if not files:
        return ["Inga exporter hittade i projektroten."]

    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)

    by_person: Dict[str, List[Path]] = {}
    for path in files:
        match = EXPORT_RE.match(path.name)
        person = match.group(1) if match else "okänd"
        by_person.setdefault(person, []).append(path)

    lines = ["Totalt %d exportfiler. Senaste per person:" % len(files)]

    for person in sorted(by_person, key=lambda k: by_person[k][0].stat().st_mtime, reverse=True):
        newest = by_person[person][0]
        match = EXPORT_RE.match(newest.name)
        span = "%s → %s" % (match.group(2), match.group(3)) if match else "?"
        lines.append(
            "- **%s** — %d filer, senaste `%s` (%s, %s, %.0f KB)"
            % (person, len(by_person[person]), newest.name, span, age(newest),
               newest.stat().st_size / 1024)
        )

    return lines


@guarded("Meddelandedatabasen")
def section_database() -> List[str]:
    if not CHAT_DB.is_file():
        return ["`~/Library/Messages/chat.db` hittades inte."]

    lines = ["Databas: `~/Library/Messages/chat.db` (%.0f MB)" % (CHAT_DB.stat().st_size / 1048576)]

    try:
        connection = sqlite3.connect("file:%s?mode=ro" % CHAT_DB, uri=True, timeout=5)
    except sqlite3.Error as exc:
        lines.append(
            "Kunde inte öppna databasen: %s" % exc
        )
        lines.append(
            "  Oftast betyder det att programmet som kör Bryggan saknar "
            "**Full Disk Access** (Systeminställningar → Integritet och säkerhet)."
        )
        return lines

    try:
        cursor = connection.cursor()
        cursor.execute("""
            SELECT c.chat_identifier, COUNT(m.ROWID) AS n, MAX(m.date) AS last
            FROM chat c
            JOIN chat_message_join cmj ON cmj.chat_id = c.ROWID
            JOIN message m ON m.ROWID = cmj.message_id
            GROUP BY c.chat_identifier
            ORDER BY n DESC LIMIT 8
        """)
        rows = cursor.fetchall()

        lines.append("")
        lines.append("Mest aktiva trådar:")

        for identifier, count, last in rows:
            when = ""
            if last:
                try:
                    stamp = datetime.fromtimestamp(last / 1_000_000_000 + 978307200)
                    when = ", senast %s" % stamp.strftime("%Y-%m-%d")
                except (OverflowError, OSError, ValueError):
                    when = ""
            lines.append("- `%s` — %d meddelanden%s" % (identifier, count, when))
    except sqlite3.Error as exc:
        lines.append("Frågan mot databasen misslyckades: %s" % exc)
    finally:
        connection.close()

    return lines


@guarded("Skillet")
def section_skill() -> List[str]:
    script = ROOT / "messenger-reader" / "scripts" / "messages_query.py"

    if not script.is_file():
        return ["`messenger-reader/scripts/messages_query.py` hittades inte."]

    return [
        "- Skript: `messenger-reader/scripts/messages_query.py`",
        "- Dokumentation: `messenger-reader/SKILL.md` — läs den innan du hittar på egna flaggor.",
        "- Databasen är **read-only**. Skriv aldrig till `chat.db`.",
    ]


def section_commands() -> List[str]:
    return [
        "Kör allt via `exec` med argv, med `cwd` satt till `messenger-reader`.",
        "",
        "**Lista kandidattrådar när namnet är tvetydigt:**",
        "",
        "```json",
        '{"schema_version":1,"id":"chats","action":"exec","argv":[',
        '  "/usr/bin/python3","scripts/messages_query.py",',
        '  "--contact","Anna","--resolve-contacts","--list-chats"],',
        '  "cwd":"messenger-reader","timeout_seconds":120}',
        "```",
        "",
        "**Full export för analys:**",
        "",
        "```json",
        '{"schema_version":1,"id":"export","action":"exec","argv":[',
        '  "/usr/bin/python3","scripts/messages_query.py",',
        '  "--contact","+46...","--contact-name","Anna","--me-name","David",',
        '  "--date-from","2026-07-20","--date-to","2026-07-27",',
        '  "--resolve-contacts","--include-all-matching-chats","--output","auto"],',
        '  "cwd":"messenger-reader","timeout_seconds":900}',
        "```",
        "",
        "**Kort läsbart utdrag:** lägg till `--limit N --format text`.",
        "",
        "**Att veta:**",
        "- `--output auto` skriver till nuvarande katalog. Övriga exporter ligger i",
        "  projektroten, så flytta filen dit efteråt om den ska ligga med de andra.",
        "- `--date-from/--date-to` utan `--limit` exporterar HELA intervallet.",
        "- `--describe-images` kör Vision på bilagor och tar avsevärd tid; sätt",
        "  `timeout_seconds` därefter, eller hoppa över det.",
        "- Filerna kan innehålla mycket privat text. Läs det du behöver, klistra",
        "  inte in hela exporter i chatten.",
    ]


def build(mode: Optional[str], scope: Optional[str]) -> str:
    header = [
        "- Genererad: %s" % datetime.now().isoformat(timespec="seconds"),
        "- Projektrot: `%s`" % ROOT,
    ]

    if scope:
        header.append("- David vill att du tar över: **%s**" % scope)

    blocks = [
        ("ÖVERLÄMNING", header),
        ("BEFINTLIGA EXPORTER", section_exports()),
        ("MEDDELANDEDATABASEN", section_database()),
        ("VERKTYGET", section_skill()),
        ("SÅ KÖR DU SAKER HÄR", section_commands()),
    ]

    out = ["# Bryggan - messenger-skill", ""]

    for title, lines in blocks:
        out.append("## " + title)
        out.append("")
        out.extend(lines)
        out.append("")

    return "\n".join(out).rstrip() + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    global ROOT

    parser = argparse.ArgumentParser(description="Bryggan brief for messenger-skill")
    parser.add_argument("--root")
    parser.add_argument("--mode")
    parser.add_argument("--scope")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if args.root:
        ROOT = Path(args.root).expanduser().resolve(strict=False)

    try:
        text = build(args.mode, args.scope)
    except Exception as exc:  # noqa: BLE001
        text = (
            "# Bryggan - messenger-skill\n\nBriefen kunde inte byggas: %s\n\n"
            "Fortsätt ändå: fråga David vad som ska göras.\n" % exc
        )

    if args.json:
        sys.stdout.write(json.dumps(
            {"brief": text, "bytes": len(text.encode("utf-8"))}, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(text)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
