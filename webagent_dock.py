#!/usr/bin/env python3
"""Set up and validate a personal WebAgent Dock configuration.

This helper uses only Python's standard library so a new user can customise
WebAgent Dock before installing any package manager or dependency.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import bryggan_config as config


HERE = Path(__file__).resolve().parent
LOCAL_CONFIG = HERE / "config.local.json"
PROFILE_DIR = HERE / "profiles"


def slug(value: str) -> str:
    result = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    if not result:
        raise ValueError("name must contain letters or numbers")
    return result


def write(data: Dict[str, Any]) -> None:
    LOCAL_CONFIG.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def initialise() -> None:
    if LOCAL_CONFIG.exists():
        print("Already exists: %s" % LOCAL_CONFIG)
        return
    shutil.copyfile(HERE / "config.json", LOCAL_CONFIG)
    print("Created %s" % LOCAL_CONFIG)


def local_data() -> Dict[str, Any]:
    initialise()
    try:
        return json.loads(LOCAL_CONFIG.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError("config.local.json is not valid JSON: %s" % exc)


def create_profile(name: str) -> None:
    profile_id = slug(name)
    destination = PROFILE_DIR / profile_id
    if destination.exists():
        raise ValueError("profile already exists: %s" % destination)
    shutil.copytree(PROFILE_DIR / "free", destination)
    handshake = destination / "handshake.md"
    text = handshake.read_text(encoding="utf-8").replace("workspace mode", "%s profile" % name)
    handshake.write_text(text, encoding="utf-8")
    (destination / "profile.json").write_text(json.dumps({
        "id": profile_id,
        "name": name,
        "permissions": ["read", "write", "exec"],
        "description": "Copy this profile and edit handshake.md for your workflow.",
    }, indent=2) + "\n", encoding="utf-8")
    print("Created profile: %s" % destination)


def add_workspace(name: str, root_text: str, profile: str) -> None:
    workspace_id = slug(name)
    profile_id = slug(profile)
    root = Path(root_text).expanduser().resolve(strict=False)
    refusal = config.check_root(str(root))
    if refusal != "OK":
        raise ValueError(refusal)
    if not (PROFILE_DIR / profile_id / "handshake.md").is_file():
        raise ValueError("profile does not exist: %s" % profile_id)
    data = local_data()
    targets = data.setdefault("targets", [])
    if any(isinstance(item, dict) and item.get("id") == workspace_id for item in targets):
        raise ValueError("workspace id already exists: %s" % workspace_id)
    targets.append({
        "id": workspace_id,
        "label": name,
        "root": str(root),
        "handshake": "profiles/%s/handshake.md" % profile_id,
        "brief": ["/usr/bin/python3", "{bryggan}/profiles/%s/brief.py" % profile_id,
                  "--root", "{root}"],
        "modes": [],
    })
    write(data)
    print("Added workspace '%s' to %s" % (name, LOCAL_CONFIG))


def doctor() -> None:
    data = config.load()
    errors: List[str] = []
    for target in config.targets(data):
        target_id = str(target.get("id") or "<missing id>")
        handshake = HERE / str(target.get("handshake") or "")
        if not handshake.is_file():
            errors.append("%s: handshake missing (%s)" % (target_id, handshake))
    provider_id = config.active_provider_id(data)
    if provider_id not in config.providers(data):
        errors.append("active provider is not configured: %s" % provider_id)
    if errors:
        for error in errors:
            print("ERROR: " + error)
        raise ValueError("configuration needs attention")
    print("WebAgent Dock is ready.")
    print("Configuration: %s" % config.config_path())
    print("Active provider: %s" % provider_id)
    print("Workspaces: %d" % len(config.targets(data)))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Configure WebAgent Dock")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="create a private config.local.json")
    profile_parser = sub.add_parser("create-profile", help="copy the workspace profile")
    profile_parser.add_argument("name")
    workspace_parser = sub.add_parser("add-workspace", help="add a workspace to config.local.json")
    workspace_parser.add_argument("name")
    workspace_parser.add_argument("root")
    workspace_parser.add_argument("--profile", default="free")
    sub.add_parser("doctor", help="validate configuration and profile files")
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            initialise()
        elif args.command == "create-profile":
            create_profile(args.name)
        elif args.command == "add-workspace":
            add_workspace(args.name, args.root, args.profile)
        else:
            doctor()
    except (OSError, ValueError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
