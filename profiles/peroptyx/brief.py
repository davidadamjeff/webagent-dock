#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate the Bryggan handover brief.

WHY THIS EXISTS
---------------
Bryggan is started deliberately, at the moment David wants ChatGPT to take over.
Before this script the handshake handed ChatGPT a reading list - AGENTS.md,
README.md, scripts/README.md and guides/assessment-workflow.md, about 1074 lines
- and expected it to work out where the work stood. A cold session either burns
its whole context reading, or skips and dies in the NO-SKIP gate.

This replaces the reading list with one page of ACTUAL STATE, derived from the
repository itself: which task is open, which workflow artifacts already exist,
which gates are still missing, and the exact next commands.

DESIGN RULES
------------
1. Never raise. A brief that crashes at the handover moment is worse than no
   brief, because it fails exactly when the fallback is being reached for.
   Every section is independently guarded; a broken section degrades to a note.
2. Stay small. Target under ~7 KB. It is prepended to the handshake and lands in
   ChatGPT's context, so budget matters.
3. Derive, never assume. Everything here is read off disk at run time.

Python 3.9 compatible, stdlib only, to match bridge_runner.py.

  python3 scripts/bryggan/bryggan_brief.py --mode live --scope "finish 2050608195"
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent

# The brief now lives in the Bryggan project, not inside Peroptyx, so the root
# arrives as --root instead of being derived from this file's location.
ROOT = Path(
    os.environ.get("BRYGGAN_ROOT")
    or str(Path.home() / "Library/Mobile Documents/com~apple~CloudDocs/Peroptyx")
)
OUTPUT_DIR = ROOT / "scripts" / "output"
DECISION_LOG = ROOT / "scripts" / "decision_log.jsonl"


def set_root(new_root: str) -> None:
    global ROOT, OUTPUT_DIR, DECISION_LOG
    ROOT = Path(new_root).expanduser().resolve(strict=False)
    OUTPUT_DIR = ROOT / "scripts" / "output"
    DECISION_LOG = ROOT / "scripts" / "decision_log.jsonl"

EXPORT_PREFIXES = ("sim_export_", "tryrating_export_", "tryrating_complete_")

# Mirrors workflow_gate.CORE_ARTIFACTS / CONDITIONAL_ARTIFACTS. Kept as a local
# copy on purpose: the brief must still render if workflow_gate.py is mid-edit.
CORE_ARTIFACTS = (
    ("export", EXPORT_PREFIXES),
    ("rateable_filter", ("rateable_filter_",)),
    ("casecheck", ("casecheck_",)),
    ("ask_llm", ("ask_llm_",)),
)

CONDITIONAL_ARTIFACTS = (
    ("location_intent", ("location_intent_",)),
    ("usps", ("usps_zip_lookup_",)),
    ("pin_check", ("pin_check_",)),
    ("apple_maps_open", ("apple_maps_open_",)),
    ("streetview_open", ("streetview_open_",)),
)

REQUIRED_CHECKS = ("visual_review", "guideline_check", "kb_check", "sanity_check")

MAX_SECTION_ERROR_CHARS = 200


def guarded(label: str):
    """Run a section builder; convert any failure into a visible note."""

    def decorate(function):
        def wrapper(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - never break the brief
                text = str(exc)[:MAX_SECTION_ERROR_CHARS]
                return ["_%s kunde inte laddas: %s_" % (label, text)]

        return wrapper

    return decorate


def run(argv: List[str], timeout: int = 10) -> str:
    try:
        completed = subprocess.run(
            argv,
            cwd=str(ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
        return completed.stdout.decode("utf-8", "replace").strip()
    except Exception:
        return ""


def newest_matching(prefixes: Tuple[str, ...]) -> Optional[Path]:
    if not OUTPUT_DIR.is_dir():
        return None

    best: Optional[Path] = None
    best_mtime = -1.0

    for entry in OUTPUT_DIR.iterdir():
        if not entry.name.startswith(prefixes):
            continue
        if entry.suffix.lower() != ".json":
            continue
        # ask_llm_latest.json is a rolling receipt pointer, not a per-task
        # artifact. Counting it would report the ask_llm gate as satisfied for
        # any task at all, which is exactly the miss the gate exists to catch.
        if entry.stem.endswith("_latest"):
            continue
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        if mtime > best_mtime:
            best, best_mtime = entry, mtime

    return best


def read_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    return data if isinstance(data, dict) else {}


def age(path: Path) -> str:
    try:
        delta = datetime.now() - datetime.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return "?"

    minutes = int(delta.total_seconds() // 60)

    if minutes < 1:
        return "nyss"
    if minutes < 60:
        return "%d min sedan" % minutes
    if minutes < 60 * 24:
        return "%d h sedan" % (minutes // 60)

    return "%d dygn sedan" % (minutes // (60 * 24))


def decision_log_tail(limit: int) -> List[Dict[str, Any]]:
    if not DECISION_LOG.is_file():
        return []

    rows: List[Dict[str, Any]] = []

    with DECISION_LOG.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                rows.append(row)

    return rows[-limit:]


# ---------------------------------------------------------------- sections


@guarded("Repostatus")
def section_repo() -> List[str]:
    branch = run(["/usr/bin/git", "rev-parse", "--abbrev-ref", "HEAD"]) or "?"
    head = run(["/usr/bin/git", "log", "-1", "--format=%h %s"]) or "?"
    status = run(["/usr/bin/git", "status", "--short"])
    dirty = [line for line in status.splitlines() if line.strip()]

    lines = [
        "- Branch: `%s`" % branch,
        "- HEAD: %s" % head,
        "- Oincheckat: %d filer" % len(dirty),
    ]

    if dirty:
        shown = dirty[:8]
        for line in shown:
            lines.append("  - `%s`" % line.strip())
        if len(dirty) > len(shown):
            lines.append("  - ... och %d till" % (len(dirty) - len(shown)))

    return lines


@guarded("Aktiv task")
def section_active_task() -> Tuple[List[str], Optional[Path], Optional[str]]:
    export_path = newest_matching(EXPORT_PREFIXES)

    if export_path is None:
        return (
            [
                "Ingen exportartefakt hittad i `scripts/output/`.",
                "Ingen task är öppen - börja med en export innan något annat.",
            ],
            None,
            None,
        )

    data = read_json(export_path)
    task_id = str(data.get("taskId") or data.get("task_id") or "?").strip()
    query = str(data.get("query") or "?").strip()
    mode = str(data.get("mode") or "?").strip()
    rateable = data.get("rateable_count")
    indices = data.get("rateable_indices")

    lines = [
        "- Task: **%s**" % (task_id or "?"),
        '- Query: **"%s"**' % query,
        "- Export: `scripts/output/%s` (%s, mode=%s)"
        % (export_path.name, age(export_path), mode),
    ]

    if rateable is not None:
        detail = "- Rateable: %s" % rateable
        if isinstance(indices, list) and indices:
            detail += " (index %s)" % ", ".join(str(item) for item in indices)
        lines.append(detail)

    logged = [row for row in decision_log_tail(200) if str(row.get("task")) == task_id]

    if logged:
        last = logged[-1]
        rated = last.get("rated") or {}
        lines.append(
            "- Redan loggad i decision_log %s: rel=%s pin=%s"
            % (
                last.get("ts", "?"),
                (rated or {}).get("rel", "?"),
                (rated or {}).get("pin", "?"),
            )
        )
        lines.append(
            "  Den här tasken ser ut att vara AVSLUTAD. Bekräfta med David "
            "innan du fortsätter på den."
        )

    return lines, export_path, (task_id or None)


@guarded("Workflowläge")
def section_workflow(export_path: Optional[Path]) -> List[str]:
    if export_path is None:
        return ["Ingen export - workflowen har inte börjat."]

    try:
        export_mtime = export_path.stat().st_mtime
    except OSError:
        export_mtime = 0.0

    lines: List[str] = []
    missing_core: List[str] = []

    def check(key: str, prefixes: Tuple[str, ...]) -> Optional[Path]:
        found = newest_matching(prefixes)
        if found is None:
            return None
        try:
            if found.stat().st_mtime < export_mtime:
                return None
        except OSError:
            return None
        return found

    lines.append("Obligatoriska artefakter (måste vara nyare än exporten):")

    for key, prefixes in CORE_ARTIFACTS:
        if key == "export":
            lines.append("- [x] export - `%s`" % export_path.name)
            continue

        found = check(key, prefixes)

        if found is None:
            missing_core.append(key)
            lines.append("- [ ] **%s - SAKNAS**" % key)
        else:
            lines.append("- [x] %s - `%s` (%s)" % (key, found.name, age(found)))

    present_conditional = []

    for key, prefixes in CONDITIONAL_ARTIFACTS:
        found = check(key, prefixes)
        if found is not None:
            present_conditional.append("%s (%s)" % (key, age(found)))

    if present_conditional:
        lines.append("")
        lines.append("Villkorliga artefakter som finns: " + ", ".join(present_conditional))

    manifest = newest_matching(("workflow_manifest",))
    lines.append("")

    if manifest is None:
        lines.append("- [ ] **workflow_manifest - SAKNAS** (grinden är stängd)")
    else:
        fresh = ""
        try:
            if manifest.stat().st_mtime < export_mtime:
                fresh = "  ⚠️ ÄLDRE ÄN EXPORTEN - gäller en tidigare task"
        except OSError:
            pass

        lines.append(
            "- [x] workflow_manifest - `%s` (%s)%s"
            % (manifest.name, age(manifest), fresh)
        )

        try:
            payload = read_json(manifest)
            checks = payload.get("checks") or {}
            missing_checks = [
                key for key in REQUIRED_CHECKS if not (checks.get(key) or {}).get("confirmed")
            ]
            if missing_checks:
                lines.append("  Okvitterade checks: %s" % ", ".join(missing_checks))
            lines.append(
                "  mode=%s query=%s"
                % (payload.get("mode", "?"), payload.get("query", "?"))
            )
        except Exception:
            lines.append("  (manifestet kunde inte läsas)")

    lines.append("")
    lines.append("**Nästa steg:** " + next_step(missing_core, manifest, export_mtime))

    return lines


def next_step(
    missing_core: List[str],
    manifest: Optional[Path],
    export_mtime: float,
) -> str:
    if missing_core:
        return (
            "kör de saknade obligatoriska stegen först (%s). "
            "Grinden släpper inte igenom något innan de finns."
            % ", ".join(missing_core)
        )

    stale = False

    if manifest is not None:
        try:
            stale = manifest.stat().st_mtime < export_mtime
        except OSError:
            stale = True

    if manifest is None or stale:
        return (
            "alla obligatoriska artefakter finns - skapa manifestet med "
            "`workflow_gate.py create`, och skriv specen FÖRST DÄREFTER."
        )

    return (
        "manifestet finns - skriv/validera specen, kör sedan gated dry-run "
        "och apply. I live mode: fyll i, men submitta eller släpp ALDRIG."
    )


@guarded("Senaste tasks")
def section_recent() -> List[str]:
    rows = decision_log_tail(5)

    if not rows:
        return ["Inget i `scripts/decision_log.jsonl` ännu."]

    lines = []

    for row in reversed(rows):
        rated = row.get("rated") or {}
        flag = ""
        if row.get("error_class"):
            flag = "  ← MISS: %s" % row.get("error_class")
        lines.append(
            '- %s `%s` "%s" - rel=%s pin=%s%s'
            % (
                str(row.get("ts", "?"))[:16],
                row.get("task", "?"),
                str(row.get("query", "?"))[:44],
                rated.get("rel", "?"),
                rated.get("pin", "?"),
                flag,
            )
        )

    return lines


def section_commands() -> List[str]:
    """The commands ChatGPT cannot guess, especially the detach pattern."""
    return [
        "Kör allt via `exec` med argv. `python3` mot ett projektlokalt skript",
        "passerar guarden; `python3 -c` gör det inte.",
        "",
        "**Dubbelprovider-research (obligatorisk) - kör ALLTID detached.**",
        "Ett direkt anrop tar minuter och slår i timeouten. Detachmönstret:",
        "",
        "```json",
        '{"schema_version":1,"id":"llm-start","action":"exec","argv":[',
        '  "/usr/bin/python3","scripts/ask_llm.py","--provider","both",',
        '  "--detach","--output","scripts/output/ask_llm_<namn>.json",',
        '  "--poi","<POI-text>"],"cwd":".","timeout_seconds":60}',
        "```",
        "",
        "Vänta sedan in resultatet i ett eget jobb:",
        "",
        "```json",
        '{"schema_version":1,"id":"llm-wait","action":"exec","argv":[',
        '  "/usr/bin/python3","scripts/ask_llm_wait.py",',
        '  "--output","scripts/output/ask_llm_<namn>.json","--timeout","420"],',
        '  "cwd":".","timeout_seconds":460}',
        "```",
        "",
        "Bryggan kör i Safari, `ask_llm.py` kör i Chrome - de krockar inte.",
        "",
        "**Övriga nycklar:**",
        "- Casecheck: `scripts/casecheck.py --full` (~12-15k tokens, en gång per assessment)",
        "- Manifest: `scripts/workflow_gate.py create --mode <live|simulator> --query ... --output ...`",
        "- Läs ALDRIG `agent/rule_router.json` i sin helhet (~716 KB). En sektion i taget.",
        "- Ändra filer: `replace_in_file` (exakt unik matchning), inte `write_file` av hela filen.",
        "- Sök i repot: `search`-action, inte `shell`.",
    ]


# ---------------------------------------------------------------- assembly


def build(mode: Optional[str], scope: Optional[str]) -> str:
    active_lines, export_path, task_id = section_active_task()

    blocks: List[Tuple[str, List[str]]] = [
        ("ÖVERLÄMNING", header_lines(mode, scope)),
        ("AKTIV TASK", active_lines),
        ("WORKFLOWLÄGE", section_workflow(export_path)),
        ("SENASTE TASKS", section_recent()),
        ("REPO", section_repo()),
        ("SÅ KÖR DU SAKER HÄR", section_commands()),
    ]

    out: List[str] = ["# Bryggan - lägesbild vid överlämning", ""]

    for title, lines in blocks:
        out.append("## " + title)
        out.append("")
        out.extend(lines)
        out.append("")

    return "\n".join(out).rstrip() + "\n"


def header_lines(mode: Optional[str], scope: Optional[str]) -> List[str]:
    lines = [
        "- Genererad: %s" % datetime.now().isoformat(timespec="seconds"),
        "- Projektrot: `%s`" % ROOT,
    ]

    if mode:
        lines.append("- Läge: **%s**" % mode)

        if mode == "live":
            lines.append(
                "  I live mode får du fylla i värden efter godkända kontroller, "
                "men **aldrig submitta eller släppa en task**. David gör det själv."
            )
        elif mode == "simulator":
            lines.append(
                "  Simulatorn får submittas för att avslöja facit, som sedan loggas."
            )

    if scope:
        lines.append("- David vill att du tar över: **%s**" % scope)

    return lines


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate the Bryggan handover brief"
    )
    parser.add_argument("--root", help="Peroptyx project root")
    parser.add_argument("--mode", choices=("live", "simulator"))
    parser.add_argument("--scope", help="What David is handing over, free text")
    parser.add_argument("--output", help="Write the brief here instead of stdout")
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit {'brief': ...} as JSON instead of markdown",
    )

    args = parser.parse_args(argv)

    if args.root:
        set_root(args.root)

    try:
        text = build(args.mode, args.scope)
    except Exception as exc:  # noqa: BLE001 - last-resort guard
        text = (
            "# Bryggan - lägesbild vid överlämning\n\n"
            "Briefen kunde inte byggas: %s\n\n"
            "Fortsätt ändå: fråga David var arbetet står.\n" % exc
        )

    if args.output:
        path = Path(args.output).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp-%d" % os.getpid())
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)

    if args.json:
        sys.stdout.write(
            json.dumps({"brief": text, "bytes": len(text.encode("utf-8"))}, ensure_ascii=False)
            + "\n"
        )
    else:
        sys.stdout.write(text)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
