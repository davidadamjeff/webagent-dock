#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bryggan handover brief for the 'free' target - any directory.

This one knows nothing about the folder in advance, so it does the only useful
thing: orient. What is in here, what changed recently, is it a git repo, is
there a README or a SKILL.md worth reading first.

Same contract as every profile brief: --root, --mode, --scope, markdown to
stdout, never raises.

Python 3.9 compatible, stdlib only.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

ROOT = Path.cwd()

SKIP_DIRECTORIES = {".git", ".bridge", "node_modules", "__pycache__", ".venv",
                    "venv", ".pytest_cache", ".mypy_cache"}

DOC_NAMES = ("README.md", "AGENTS.md", "SKILL.md", "CLAUDE.md", "CONTRACTS.md",
             "readme.md", "Readme.md")


def guarded(label: str):
    def decorate(function):
        def wrapper(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                return ["_%s kunde inte laddas: %s_" % (label, str(exc)[:200])]
        return wrapper
    return decorate


def run(argv: List[str], timeout: int = 10) -> str:
    try:
        done = subprocess.run(argv, cwd=str(ROOT), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=timeout)
        return done.stdout.decode("utf-8", "replace").strip()
    except Exception:
        return ""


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


@guarded("Innehåll")
def section_contents() -> List[str]:
    if not ROOT.is_dir():
        return ["`%s` är ingen katalog." % ROOT]

    directories, files = [], []

    for entry in sorted(ROOT.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith("."):
            continue
        (directories if entry.is_dir() else files).append(entry)

    lines = ["%d underkataloger, %d filer i toppnivån." % (len(directories), len(files))]

    if directories:
        lines.append("")
        lines.append("Kataloger: " + ", ".join("`%s/`" % d.name for d in directories[:24]))
        if len(directories) > 24:
            lines.append("... och %d till" % (len(directories) - 24))

    if files:
        lines.append("")
        shown = files[:14]
        lines.append("Filer:")
        for path in shown:
            try:
                size = "%.0f KB" % (path.stat().st_size / 1024)
            except OSError:
                size = "?"
            lines.append("- `%s` (%s)" % (path.name, size))
        if len(files) > len(shown):
            lines.append("- ... och %d till" % (len(files) - len(shown)))

    return lines


@guarded("Nyligen ändrat")
def section_recent() -> List[str]:
    candidates = []

    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRECTORIES or part.startswith(".") for part in path.relative_to(ROOT).parts[:-1]):
            continue
        if path.name.startswith("."):
            continue
        try:
            candidates.append((path.stat().st_mtime, path))
        except OSError:
            continue
        if len(candidates) > 4000:
            break

    if not candidates:
        return ["Inga filer hittade."]

    candidates.sort(reverse=True)

    return [
        "- `%s` (%s)" % (path.relative_to(ROOT), age(path))
        for _, path in candidates[:10]
    ]


@guarded("Git")
def section_git() -> List[str]:
    if not (ROOT / ".git").exists():
        return ["Inget git-repo."]

    branch = run(["/usr/bin/git", "rev-parse", "--abbrev-ref", "HEAD"]) or "?"
    head = run(["/usr/bin/git", "log", "-1", "--format=%h %s"]) or "?"
    dirty = [l for l in run(["/usr/bin/git", "status", "--short"]).splitlines() if l.strip()]

    lines = ["- Branch: `%s`" % branch, "- HEAD: %s" % head,
             "- Oincheckat: %d filer" % len(dirty)]

    for line in dirty[:8]:
        lines.append("  - `%s`" % line.strip())
    if len(dirty) > 8:
        lines.append("  - ... och %d till" % (len(dirty) - 8))

    return lines


@guarded("Dokumentation")
def section_docs() -> List[str]:
    found = [ROOT / name for name in DOC_NAMES if (ROOT / name).is_file()]
    nested = [p for p in ROOT.glob("*/SKILL.md") if p.is_file()][:5]

    if not found and not nested:
        return ["Ingen README/AGENTS/SKILL i toppnivån - fråga David vad mappen är till för."]

    lines = ["Läs dessa först:"]

    for path in found + nested:
        try:
            first = ""
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                for raw in handle:
                    if raw.strip() and not raw.strip().startswith("---"):
                        first = raw.strip().lstrip("# ")[:90]
                        break
            lines.append("- `%s` — %s" % (path.relative_to(ROOT), first))
        except OSError:
            lines.append("- `%s`" % path.relative_to(ROOT))

    return lines


def section_commands() -> List[str]:
    return [
        "Du vet inget om den här mappen i förväg. Börja med att orientera dig:",
        "läs dokumentationen ovan, och använd `search` och `list_dir` innan du",
        "ändrar något.",
        "",
        "- `search` istället för grep-pipelines — kräver inga extra flaggor.",
        "- `replace_in_file` för ändringar, inte `write_file` av hela filer.",
        "- Fråga David innan du ändrar eller raderar något du inte förstår.",
        "- Allt du gör loggas under Bryggans `.bridge/sessions/`.",
    ]


def build(mode: Optional[str], scope: Optional[str]) -> str:
    header = [
        "- Genererad: %s" % datetime.now().isoformat(timespec="seconds"),
        "- Katalog: `%s`" % ROOT,
    ]

    if scope:
        header.append("- **Uppdraget: %s**" % scope)
    else:
        header.append("- David har inte beskrivit uppgiften här — fråga honom.")

    blocks = [
        ("ÖVERLÄMNING", header),
        ("DOKUMENTATION", section_docs()),
        ("INNEHÅLL", section_contents()),
        ("NYLIGEN ÄNDRAT", section_recent()),
        ("GIT", section_git()),
        ("SÅ ARBETAR DU HÄR", section_commands()),
    ]

    out = ["# Bryggan - fritt uppdrag", ""]

    for title, lines in blocks:
        out.append("## " + title)
        out.append("")
        out.extend(lines)
        out.append("")

    return "\n".join(out).rstrip() + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    global ROOT

    parser = argparse.ArgumentParser(description="Bryggan brief for any directory")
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
        text = ("# Bryggan - fritt uppdrag\n\nBriefen kunde inte byggas: %s\n\n"
                "Fortsätt ändå: fråga David vad som ska göras.\n" % exc)

    if args.json:
        sys.stdout.write(json.dumps(
            {"brief": text, "bytes": len(text.encode("utf-8"))}, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(text)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
