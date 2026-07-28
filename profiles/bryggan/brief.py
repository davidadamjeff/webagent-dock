#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bryggan handover brief for working on Bryggan itself.

Same contract as every profile brief: --root, --mode, --scope, markdown to
stdout, never raises.

What matters here is different again. There is no workflow gate and no export
history; the useful orientation is what the tree looks like, what git thinks,
which providers have actually been verified, and - most valuable - the specific
ways this codebase has bitten us, because several of them are invisible to the
tools you would normally trust.

Python 3.9 compatible, stdlib only.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

ROOT = Path.home() / "Library/Mobile Documents/com~apple~CloudDocs/Bryggan"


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


@guarded("Filer")
def section_files() -> List[str]:
    names = ["Bryggan.applescript", "bridge_runner.py", "bryggan_config.py",
             "config.json", "test_bridge_runner.py", "README.md"]
    lines = []
    for name in names:
        path = ROOT / name
        if not path.is_file():
            lines.append("- `%s` - SAKNAS" % name)
            continue
        try:
            n = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
            lines.append("- `%s` - %d rader, %.0f KB" % (name, n, path.stat().st_size / 1024))
        except OSError:
            lines.append("- `%s`" % name)
    pdir = ROOT / "profiles"
    if pdir.is_dir():
        lines.append("- Profiler: " + ", ".join(
            "`%s`" % p.name for p in sorted(pdir.iterdir()) if p.is_dir()))
    return lines


@guarded("Git")
def section_git() -> List[str]:
    if not (ROOT / ".git").exists():
        return ["Inget git-repo."]
    branch = run(["/usr/bin/git", "rev-parse", "--abbrev-ref", "HEAD"]) or "?"
    dirty = [l for l in run(["/usr/bin/git", "status", "--short"]).splitlines() if l.strip()]
    log = run(["/usr/bin/git", "log", "-5", "--format=%h %s"]).splitlines()
    lines = ["- Branch: `%s`" % branch, "- Oincheckat: %d filer" % len(dirty)]
    for l in dirty[:10]:
        lines.append("  - `%s`" % l.strip())
    if log:
        lines += ["", "Senaste commits:"] + ["- %s" % l[:96] for l in log]
    return lines


@guarded("Providers")
def section_providers() -> List[str]:
    data = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    prov = data.get("providers", {})
    ver = [k for k, v in prov.items() if v.get("verified")]
    un = [k for k, v in prov.items() if not v.get("verified")]
    return [
        "- Aktiv: **%s**" % data.get("active_provider", "?"),
        "- Verifierade skarpt: %s" % (", ".join("`%s`" % v for v in ver) or "inga"),
        "- Otestade: %s" % (", ".join("`%s`" % v for v in un) or "inga"),
        "",
        "`verified: true` betyder att nagon sett ett helt varv, inte att en "
        "selektor finns. Ett test upprätthaller det.",
    ]


@guarded("Tester")
def section_tests() -> List[str]:
    path = ROOT / "test_bridge_runner.py"
    if not path.is_file():
        return ["Ingen testfil."]
    text = path.read_text(encoding="utf-8", errors="replace")
    return [
        "- %d testfunktioner (%d parametriserade)" % (
            len(re.findall(r"^def test_", text, re.M)),
            len(re.findall(r"@pytest\.mark\.parametrize", text))),
        "- Kor: `python3 -m pytest . -q`",
        "- Testerna tacker runnern, configlasaren och profilerna.",
        "  De tacker **inte** AppleScript-loopen - se fallgroparna ovan.",
    ]


@guarded("Senaste jobb")
def section_jobs() -> List[str]:
    log = ROOT / ".bridge" / "bridge.log"
    if not log.is_file():
        return ["Inga jobb loggade."]
    rows = []
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    if not rows:
        return ["Inga jobb loggade."]
    ok = sum(1 for r in rows if r.get("ok"))
    lines = ["- %d jobb totalt, %d ok, %d fel" % (len(rows), ok, len(rows) - ok), ""]
    for r in rows[-5:]:
        lines.append("- `%s` %s ok=%s" % (r.get("id"), r.get("action"), r.get("ok")))
    return lines


def section_traps() -> List[str]:
    return [
        "Fallor som kostat tid har, alla verifierade:",
        "",
        "1. **Script Editor sparar tillbaka i MacRoman.** Filen har en UTF-8-BOM "
        "just for att tvinga ratt tolkning - utan den blir varje fortsattningstecken "
        "tva tecken och skriptet vagrar kompilera med *okand token*. Ett test kraver BOM:en.",
        "2. **osacompile fangar inte odeklarerade variabler.** AppleScript upptacker "
        "dem forst vid korning. En sadan stoppade lyssnaren medan den fortsatte logga "
        "heartbeats - levande pa ytan, obrukbar.",
        "3. **`\"abc\" contains \"\"` ar FALSKT i AppleScript.** Det antagandet gav en "
        "flikskapande oandlig loop.",
        "4. **Kommentarer far inte ligga mitt i en fortsattningsrad**, och `//` ar inte "
        "kommentarssyntax.",
        "5. **Reserverade ord**: `URL`, `log`, `prompt`, `before` fungerar inte som "
        "variabelnamn.",
        "6. **Lita inte pa Councils antaganden.** Den skickar 'strommar aldrig' for "
        "flera tjanster; bade Gemini och Meta har i sjalva verket en genereringssignal, "
        "och kodblocket renderas *innan* svaret ar klart.",
        "7. **Testa i loopen, inte bara i en harness.** En funktion har varit committad "
        "som klar medan den bara fanns i testkoden.",
    ]


def section_commands() -> List[str]:
    return [
        "```json",
        '{"schema_version":1,"id":"test","action":"exec","argv":[',
        '  "/usr/bin/python3","-m","pytest",".","-q"],"cwd":".","timeout_seconds":180}',
        "```",
        "",
        "```json",
        '{"schema_version":1,"id":"compile","action":"exec","argv":[',
        '  "/usr/bin/osacompile","-o","/tmp/check.scpt","Bryggan.applescript"],',
        '  "cwd":".","timeout_seconds":120}',
        "```",
        "",
        "- Andra med `replace_in_file`, inte `write_file` av hela filer.",
        "- Efter varje andring i AppleScriptet: kompilera OCH kor testsviten.",
        "- Kontrollera att BOM:en finns kvar om du skrivit om filen helt.",
    ]


def build(mode: Optional[str], scope: Optional[str]) -> str:
    header = [
        "- Genererad: %s" % datetime.now().isoformat(timespec="seconds"),
        "- Projektrot: `%s`" % ROOT,
    ]
    if scope:
        header.append("- **Uppdraget: %s**" % scope)
    header.append(
        "- VARNING: du arbetar pa Bryggan **medan Bryggan kor**. Skriptet som "
        "driver den har konversationen ar redan kompilerat i minnet, sa dina "
        "andringar far effekt forst nar David startar om det. En trasig fil kan "
        "dessutom gora att den inte startar alls - verifiera med osacompile "
        "innan du sager att du ar klar.")

    blocks = [("OVERLAMNING", header), ("FALLOR", section_traps()),
              ("GIT", section_git()), ("FILER", section_files()),
              ("PROVIDERS", section_providers()), ("TESTER", section_tests()),
              ("SENASTE JOBB", section_jobs()), ("SA ARBETAR DU HAR", section_commands())]

    out = ["# Bryggan - arbeta pa Bryggan sjalvt", ""]
    for title, lines in blocks:
        out += ["## " + title, ""] + lines + [""]
    return "\n".join(out).rstrip() + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    global ROOT
    p = argparse.ArgumentParser(description="Bryggan brief for Bryggan itself")
    p.add_argument("--root"); p.add_argument("--mode")
    p.add_argument("--scope"); p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if a.root:
        ROOT = Path(a.root).expanduser().resolve(strict=False)
    try:
        text = build(a.mode, a.scope)
    except Exception as exc:  # noqa: BLE001
        text = "# Bryggan\n\nBriefen kunde inte byggas: %s\n" % exc
    if a.json:
        sys.stdout.write(json.dumps({"brief": text, "bytes": len(text.encode("utf-8"))},
                                    ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
