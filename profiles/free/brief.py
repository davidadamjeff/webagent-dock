#!/usr/bin/env python3
"""Small, safe orientation brief for an arbitrary workspace."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

ROOT = Path.cwd()
SKIP = {".git", ".bridge", "node_modules", "__pycache__", ".venv", "venv", ".pytest_cache"}
DOC_NAMES = ("README.md", "AGENTS.md", "SKILL.md", "CLAUDE.md", "CONTRIBUTING.md")


def command(argv: List[str]) -> str:
    try:
        done = subprocess.run(argv, cwd=str(ROOT), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=8, check=False)
        return done.stdout.decode("utf-8", "replace").strip()
    except Exception:
        return ""


def contents() -> List[str]:
    if not ROOT.is_dir():
        return ["The selected path is not a directory."]
    entries = [item for item in sorted(ROOT.iterdir(), key=lambda p: p.name.lower())
               if not item.name.startswith(".")]
    folders = [item.name + "/" for item in entries if item.is_dir()]
    files = [item.name for item in entries if item.is_file()]
    lines = ["%d folders and %d files at the workspace root." % (len(folders), len(files))]
    if folders:
        lines.append("Folders: " + ", ".join("`%s`" % item for item in folders[:20]))
    if files:
        lines.append("Files: " + ", ".join("`%s`" % item for item in files[:20]))
    return lines


def documentation() -> List[str]:
    found = [name for name in DOC_NAMES if (ROOT / name).is_file()]
    if not found:
        return ["No top-level README, AGENTS.md or project instructions were found."]
    return ["Read these first: " + ", ".join("`%s`" % name for name in found)]


def git_status() -> List[str]:
    if not (ROOT / ".git").exists():
        return ["This workspace is not a Git repository."]
    branch = command(["/usr/bin/git", "branch", "--show-current"]) or "detached HEAD"
    status = [line for line in command(["/usr/bin/git", "status", "--short"]).splitlines() if line]
    return ["Branch: `%s`" % branch, "Uncommitted paths: %d" % len(status)] + [
        "- `%s`" % line for line in status[:8]
    ]


def build(scope: Optional[str]) -> str:
    header = [
        "- Generated: %s" % datetime.now().isoformat(timespec="seconds"),
        "- Workspace: `%s`" % ROOT,
        "- Task: %s" % scope if scope else "- The user has not described a task yet.",
    ]
    blocks = [("WORKSPACE", header), ("DOCUMENTATION", documentation()),
              ("CONTENTS", contents()), ("GIT", git_status())]
    out = ["# Workspace brief", ""]
    for title, lines in blocks:
        out.extend(["## " + title, ""] + lines + [""])
    return "\n".join(out).rstrip() + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    global ROOT
    parser = argparse.ArgumentParser(description="WebAgent Dock workspace brief")
    parser.add_argument("--root")
    parser.add_argument("--mode")
    parser.add_argument("--scope")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.root:
        ROOT = Path(args.root).expanduser().resolve(strict=False)
    try:
        text = build(args.scope)
    except Exception as exc:  # A handover brief must never prevent a session.
        text = "# Workspace brief\n\nCould not build workspace brief: %s\n" % exc
    if args.json:
        sys.stdout.write(json.dumps({"brief": text, "bytes": len(text.encode("utf-8"))}) + "\n")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
