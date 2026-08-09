#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read WebAgent Dock configuration on behalf of the Safari controller.

WHY A HELPER
------------
AppleScript has no JSON parser, and `do shell script` normalises line endings on
the way back - whether that lands as CR or LF is the kind of detail that works on
one machine and splits wrong on the next. So every value crosses the boundary
joined by explicit tokens that cannot occur in a path or a label:

    fields joined by  |~|
    records joined by |~~|

Placeholders expanded everywhere:
    {bryggan}  this folder
    {root}     the selected target root
    {icloud}   iCloud Drive root

Python 3.9 compatible, stdlib only.

    bryggan_config.py chat                 -> url|~|projfrag|~|convfrag
    bryggan_config.py retention            -> integer
    bryggan_config.py list-targets         -> id|~|label|~~|id|~|label...
    bryggan_config.py target <id>          -> id|~|label|~|root|~|handshake|~|
                                              modes|~|ask_root|~|url|~|pf|~|cf
    bryggan_config.py brief <id> [--root R]-> one argv item per record
    bryggan_config.py check-root <path>    -> OK  or  REFUSED: reason
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

FIELD = "|~|"
RECORD = "|~~|"

HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = HERE / "config.json"
LOCAL_CONFIG_PATH = HERE / "config.local.json"
ICLOUD = Path.home() / "Library/Mobile Documents/com~apple~CloudDocs"

# Roots that must never become a project root. A typo in the folder picker
# should not hand ChatGPT the whole machine. iCloud Drive itself is allowed on
# purpose. The home directory is forbidden: choosing it would give a web AI
# access to browser profiles, messages and other personal data.
FORBIDDEN_ROOTS = {
    Path("/"),
    Path("/Users"),
    Path("/System"),
    Path("/Library"),
    Path("/Applications"),
    Path("/Volumes"),
    Path("/private"),
    Path("/etc"),
    Path("/var"),
    Path("/tmp"),
    Path.home(),
    Path.home() / "Library",
}


class ConfigError(Exception):
    """config.json could not be used."""


def config_path() -> Path:
    """Prefer a private local configuration without making it required."""
    override = os.environ.get("WEBAGENT_DOCK_CONFIG", "").strip()
    if override:
        return Path(override).expanduser()
    if LOCAL_CONFIG_PATH.is_file():
        return LOCAL_CONFIG_PATH
    return DEFAULT_CONFIG_PATH


def load() -> Dict[str, Any]:
    """Read config.json, loudly.

    This used to swallow every error and return {}. A single missing comma then
    produced an empty target list and a bootstrap prompt with no menu - the
    bridge looked like it worked and simply had nothing to offer. Verified
    2026-07-27 on a real hand edit. Fail with the parse position instead.
    """

    path = config_path()
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        raise ConfigError("configuration file is missing: %s" % path)
    except json.JSONDecodeError as exc:
        raise ConfigError(
            "configuration is not valid JSON: line %d column %d - %s"
            % (exc.lineno, exc.colno, exc.msg)
        )
    except OSError as exc:
        raise ConfigError("configuration could not be read: %s" % exc)

    if not isinstance(data, dict):
        raise ConfigError("configuration must contain a JSON object")

    return data


def expand(value: str, root: Optional[str] = None) -> str:
    text = str(value or "")
    text = text.replace("{bryggan}", str(HERE))
    text = text.replace("{icloud}", str(ICLOUD))
    if root is not None:
        text = text.replace("{root}", str(root))
    return text


def targets(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = data.get("targets")
    return [t for t in raw if isinstance(t, dict)] if isinstance(raw, list) else []


def find_target(data: Dict[str, Any], target_id: str) -> Optional[Dict[str, Any]]:
    for target in targets(data):
        if str(target.get("id")) == target_id:
            return target
    return None


def providers(data: Dict[str, Any]) -> Dict[str, Any]:
    raw = data.get("providers")
    return raw if isinstance(raw, dict) else {}


def active_provider_id(data: Dict[str, Any]) -> str:
    """Which service to drive. active_provider wins; otherwise the first
    provider flagged active:true; otherwise chatgpt."""

    named = str(data.get("active_provider") or "").strip()
    table = providers(data)

    if named and named in table:
        return named

    for key, value in table.items():
        if isinstance(value, dict) and value.get("active"):
            return key

    return "chatgpt" if "chatgpt" in table else (next(iter(table), ""))


def selector_list(value: Any) -> str:
    """Join a selector list into one comma-separated CSS group."""
    if isinstance(value, list):
        return ",".join(str(item) for item in value if str(item).strip())
    return str(value or "")


def check_root(path_text: str) -> str:
    """Return 'OK' or 'REFUSED: reason'."""
    if not path_text.strip():
        return "REFUSED: ingen katalog angiven"

    try:
        path = Path(path_text).expanduser().resolve(strict=False)
    except Exception as exc:
        return "REFUSED: kunde inte tolka sokvagen (%s)" % exc

    if not path.is_dir():
        return "REFUSED: %s ar ingen katalog" % path

    if path in FORBIDDEN_ROOTS:
        return (
            "REFUSED: %s ar for bred som projektrot. Valj en projektmapp, "
            "inte en systemkatalog eller hela hemkatalogen." % path
        )

    if len(path.parts) < 3:
        return "REFUSED: %s ligger for hogt upp i filsystemet" % path

    return "OK"


def emit(parts: List[str], separator: str = FIELD) -> None:
    sys.stdout.write(separator.join(parts))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="WebAgent Dock configuration reader")
    parser.add_argument("command")
    parser.add_argument("value", nargs="?", default="")
    parser.add_argument("--root", default=None)
    args = parser.parse_args(argv)

    try:
        data = load()
    except ConfigError as exc:
        sys.stderr.write(str(exc) + "\n")
        sys.stdout.write("CONFIG_ERROR" + FIELD + str(exc))
        return 3

    command = args.command

    if command == "chat":
        chat = data.get("chat") or {}
        emit([
            expand(chat.get("conversation_url") or "https://chatgpt.com/"),
            str(chat.get("project_fragment") or ""),
            str(chat.get("conversation_fragment") or ""),
        ])
        return 0

    if command == "provider":
        table = providers(data)
        wanted = args.value or active_provider_id(data)
        entry = table.get(wanted)

        if not isinstance(entry, dict):
            sys.stderr.write("unknown provider: %s\n" % wanted)
            return 1

        emit([
            wanted,
            str(entry.get("label") or wanted),
            str(entry.get("domain") or ""),
            expand(entry.get("conversation_url") or entry.get("url") or ""),
            str(entry.get("project_fragment") or ""),
            str(entry.get("conversation_fragment") or ""),
            selector_list(entry.get("input")),
            selector_list(entry.get("send")),
            selector_list(entry.get("assistant")),
            str(entry.get("message_id_attribute") or ""),
            selector_list(entry.get("stop")),
            str(entry.get("send_mode") or "button"),
            str(entry.get("stable_polls") or 4),
            "1" if entry.get("verified") else "0",
        ])
        return 0

    if command == "list-providers":
        table = providers(data)
        active = active_provider_id(data)
        rows = []

        for key, entry in table.items():
            if not isinstance(entry, dict):
                continue
            rows.append(FIELD.join([
                key,
                str(entry.get("label") or key),
                "1" if key == active else "0",
                "1" if entry.get("verified") else "0",
            ]))

        emit(rows, RECORD)
        return 0

    if command == "retention":
        sys.stdout.write(str(data.get("retention_days") or 21))
        return 0

    if command == "list-targets":
        rows = [
            FIELD.join([str(t.get("id") or ""), str(t.get("label") or t.get("id") or "")])
            for t in targets(data)
        ]
        emit(rows, RECORD)
        return 0

    if command == "target":
        target = find_target(data, args.value)
        if target is None:
            sys.stdout.write("")
            return 1

        chat = data.get("chat") or {}
        modes = target.get("modes")
        modes_text = ",".join(str(m) for m in modes) if isinstance(modes, list) else ""

        emit([
            str(target.get("id") or ""),
            str(target.get("label") or ""),
            expand(target.get("root") or ""),
            str(HERE / expand(target.get("handshake") or "")),
            modes_text,
            "1" if target.get("ask_root") else "0",
            expand(target.get("conversation_url") or chat.get("conversation_url") or "https://chatgpt.com/"),
            str(target.get("project_fragment", chat.get("project_fragment", "")) or ""),
            str(target.get("conversation_fragment", chat.get("conversation_fragment", "")) or ""),
        ])
        return 0

    if command == "brief":
        target = find_target(data, args.value)
        if target is None:
            sys.stdout.write("")
            return 1

        root = args.root if args.root is not None else expand(target.get("root") or "")
        brief = target.get("brief")

        if not isinstance(brief, list) or not brief:
            sys.stdout.write("")
            return 0

        emit([expand(item, root) for item in brief], RECORD)
        return 0

    if command == "check-root":
        sys.stdout.write(check_root(args.value or args.root or ""))
        return 0

    sys.stderr.write("unknown command: %s\n" % command)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
