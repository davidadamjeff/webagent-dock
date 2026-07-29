#!/usr/bin/env python3
"""Bryggan: structured local runner for the ChatGPT AppleScript bridge.

The AppleScript transports one JSON request to this process. The runner performs
file and process operations, writes an audit trail below .bridge/sessions, and
returns one JSON result.

Compatible with macOS system Python 3.9+.

Security model
--------------
File actions and cwd are project-confined unless allow_outside_project is true.
Processes are started in their own process group so a timeout can terminate the
whole process tree.

Arbitrary processes are not a complete OS sandbox. In the default mode this
runner applies a conservative argument guard and blocks inline interpreters and
shell execution. Use allow_outside_project=true only when unrestricted process
access is genuinely required.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import signal
import stat as stat_module
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

SCHEMA_VERSION = 1
DEFAULT_TIMEOUT_SECONDS = 120
MAX_TIMEOUT_SECONDS = 1800
DEFAULT_MAX_CAPTURE_CHARS = 20_000
MAX_READ_BYTES = 5_000_000
PROCESS_TERMINATE_GRACE_SECONDS = 1.5

BLOCKED_EXECUTABLES = {
    "sudo",
    "su",
    "login",
    "ssh",
    "sftp",
    "scp",
    "telnet",
    "ftp",
    "vim",
    "vi",
    "nano",
    "emacs",
    "less",
    "more",
    "man",
    "top",
    "htop",
    "watch",
    "fzf",
}

# These can execute arbitrary code or launch arbitrary commands. In default
# project-confined mode, inline-code forms are blocked. A project-local script
# file is allowed because it is inspectable and versionable project content.
INTERPRETER_NAMES = {
    "python",
    "python3",
    "python3.9",
    "python3.10",
    "python3.11",
    "python3.12",
    "python3.13",
    "perl",
    "ruby",
    "node",
    "php",
    "osascript",
    "bash",
    "zsh",
    "sh",
    "env",
    "xargs",
    "find",
}

INLINE_CODE_FLAGS = {
    "-c",
    "-e",
    "-m",
    "--eval",
    "--execute",
    "--command",
}

SAFE_EXECUTABLE_ROOTS = tuple(
    Path(path)
    for path in (
        "/bin",
        "/sbin",
        "/usr/bin",
        "/usr/sbin",
    )
)

SHELL_RISK_PATTERN = re.compile(
    r"(^|[\s;&|()])"
    r"(?:sudo|su|ssh|sftp|scp|vim|vi|nano|emacs|less|more|man|top|htop|watch|fzf)"
    r"(?=\s|$)",
    re.IGNORECASE,
)



# Roots that must never become a project root. Bryggan is no longer tied to one
# repository, so the old "must contain AGENTS.md and README.md" rule stopped
# making sense - messenger-skill has neither, and demanding a marker file in
# every future folder is a rule you forget exactly once. The real risk was never
# a missing marker; it is a mistyped or over-broad root handing the assistant the
# whole machine. So: any directory is acceptable EXCEPT the ones below.
# NOTE: the home folder is deliberately ALLOWED as a project root on
# David's request. That is a wide grant - everything under ~ becomes
# reachable, including ~/Library, Messages, keys and browser profiles -
# so the remaining entries only stop the genuinely catastrophic ones.
FORBIDDEN_ROOTS = frozenset(
    str(path)
    for path in (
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
        Path.home() / "Library",
    )
)

MINIMUM_ROOT_DEPTH = 3


class BridgeError(Exception):
    """A user-facing request validation or execution error."""


def guard_project_root(project_root: Path) -> None:
    """Refuse roots that are too broad to be a project."""

    if not project_root.is_dir():
        raise BridgeError(
            "project root is not a directory: %s" % project_root
        )

    if str(project_root) in FORBIDDEN_ROOTS:
        raise BridgeError(
            "project root is too broad: %s. Point Bryggan at a project "
            "folder, not a system directory or the whole home folder."
            % project_root
        )

    if len(project_root.parts) < MINIMUM_ROOT_DEPTH:
        raise BridgeError(
            "project root sits too high in the filesystem: %s"
            % project_root
        )


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def compact_timestamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def ensure_object(value: Any, label: str) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise BridgeError("%s must be a JSON object" % label)
    return value


def ensure_string(
    value: Any,
    label: str,
    allow_empty: bool = False,
) -> str:
    if not isinstance(value, str):
        raise BridgeError("%s must be a string" % label)
    if not allow_empty and not value:
        raise BridgeError("%s must not be empty" % label)
    return value


def ensure_bool(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        raise BridgeError("%s must be true or false" % label)
    return value


def ensure_int(
    value: Any,
    label: str,
    minimum: int,
    maximum: int,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise BridgeError("%s must be an integer" % label)
    if value < minimum or value > maximum:
        raise BridgeError(
            "%s must be between %d and %d"
            % (label, minimum, maximum)
        )
    return value


def is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def resolve_project_path(
    project_root: Path,
    raw_path: str,
    *,
    allow_outside: bool = False,
    must_exist: bool = False,
) -> Path:
    raw = ensure_string(raw_path, "path")
    candidate = Path(raw).expanduser()

    if not candidate.is_absolute():
        candidate = project_root / candidate

    resolved = candidate.resolve(strict=False)

    if not allow_outside and not is_within(
        resolved,
        project_root,
    ):
        raise BridgeError(
            "path is outside the project root: %s"
            % resolved
        )

    if must_exist and not resolved.exists():
        raise BridgeError(
            "path does not exist: %s"
            % resolved
        )

    return resolved


def relative_or_absolute(
    path: Path,
    project_root: Path,
) -> str:
    try:
        return str(path.relative_to(project_root))
    except ValueError:
        return str(path)


def safe_write_bytes(
    path: Path,
    data: bytes,
    mode: Optional[int] = None,
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    fd, temp_name = tempfile.mkstemp(
        prefix=".%s." % path.name,
        dir=str(path.parent),
    )
    temp_path = Path(temp_name)

    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())

        if mode is not None:
            os.chmod(
                str(temp_path),
                mode,
            )

        os.replace(
            str(temp_path),
            str(path),
        )
    finally:
        try:
            temp_path.unlink()
        except FileNotFoundError:
            pass


def write_json(
    path: Path,
    payload: Mapping[str, Any],
) -> None:
    encoded = (
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")

    safe_write_bytes(
        path,
        encoded,
        0o600,
    )


def append_jsonl(
    path: Path,
    payload: Mapping[str, Any],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    line = (
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")

    with path.open("ab") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())


def load_request(path: Path) -> Dict[str, Any]:
    try:
        text = path.read_text(
            encoding="utf-8",
        )
    except OSError as exc:
        raise BridgeError(
            "could not read request file: %s"
            % exc
        )

    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise BridgeError(
            "invalid JSON at line %d column %d: %s"
            % (
                exc.lineno,
                exc.colno,
                exc.msg,
            )
        )

    return ensure_object(
        payload,
        "request",
    )


def parse_mode(raw: Any) -> Optional[int]:
    if raw is None:
        return None

    if isinstance(raw, int) and not isinstance(
        raw,
        bool,
    ):
        mode = raw
    elif isinstance(raw, str) and re.fullmatch(
        r"0?[0-7]{3}",
        raw,
    ):
        mode = int(raw, 8)
    else:
        raise BridgeError(
            "mode must be an integer or an octal string such as 0644"
        )

    if mode < 0 or mode > 0o777:
        raise BridgeError(
            "mode must be between 0000 and 0777"
        )

    return mode


def truncate_text(
    text: str,
    limit: int,
) -> Tuple[str, bool]:
    if len(text) <= limit:
        return text, False

    half = max(
        1,
        limit // 2,
    )

    return (
        text[:half]
        + "\n\n[output truncated; middle omitted]\n\n"
        + text[-half:],
        True,
    )


def decode_process_bytes(
    value: Optional[bytes],
) -> str:
    if not value:
        return ""

    return value.decode(
        "utf-8",
        errors="replace",
    )


def request_timeout(
    request: Mapping[str, Any],
) -> int:
    raw = request.get(
        "timeout_seconds",
        DEFAULT_TIMEOUT_SECONDS,
    )

    return ensure_int(
        raw,
        "timeout_seconds",
        1,
        MAX_TIMEOUT_SECONDS,
    )


def request_capture_limit(
    request: Mapping[str, Any],
) -> int:
    raw = request.get(
        "max_capture_chars",
        DEFAULT_MAX_CAPTURE_CHARS,
    )

    return ensure_int(
        raw,
        "max_capture_chars",
        1_000,
        200_000,
    )


def request_allow_outside(
    request: Mapping[str, Any],
) -> bool:
    if "allow_outside_project" not in request:
        return False

    return ensure_bool(
        request["allow_outside_project"],
        "allow_outside_project",
    )


def request_allow_shell(
    request: Mapping[str, Any],
) -> bool:
    """Whether shell syntax is permitted, independently of path confinement.

    These used to be the same flag, which was a real problem in practice: to run
    something as ordinary as ``grep ... | head`` you had to set
    allow_outside_project=true, and that ALSO switched off every path check in
    the request. The routine case trained the caller to disarm the guard.

    ``allow_shell`` now unlocks shell syntax while leaving path confinement
    intact. ``allow_outside_project`` still implies it, so existing callers and
    stored requests keep working.
    """

    if "allow_shell" in request:
        if ensure_bool(request["allow_shell"], "allow_shell"):
            return True

    return request_allow_outside(request)


def request_expected_exit_codes(
    request: Mapping[str, Any],
) -> Tuple[int, ...]:
    """Exit codes that should be reported as success.

    Defaults to (0,). Needed because plenty of standard tools use a non-zero
    exit as a normal answer rather than a failure - grep exits 1 when there is
    no match, diff exits 1 when files differ. Reporting those as ok=false makes
    the assistant retry work that already succeeded.
    """

    raw = request.get("expect_exit_codes")

    if raw is None:
        return (0,)

    if not isinstance(raw, list) or not raw:
        raise BridgeError(
            "expect_exit_codes must be a non-empty JSON array of integers"
        )

    codes: List[int] = []

    for index, value in enumerate(raw):
        codes.append(
            ensure_int(
                value,
                "expect_exit_codes[%d]" % index,
                -1,
                255,
            )
        )

    return tuple(codes)


def resolve_cwd(
    project_root: Path,
    request: Mapping[str, Any],
) -> Path:
    raw = request.get(
        "cwd",
        ".",
    )

    cwd = resolve_project_path(
        project_root,
        ensure_string(
            raw,
            "cwd",
        ),
        allow_outside=request_allow_outside(
            request
        ),
        must_exist=True,
    )

    if not cwd.is_dir():
        raise BridgeError(
            "cwd is not a directory: %s"
            % cwd
        )

    return cwd


def build_env(
    request: Mapping[str, Any],
) -> Dict[str, str]:
    env = dict(os.environ)
    raw_env = request.get("env")

    if raw_env is None:
        return env

    obj = ensure_object(
        raw_env,
        "env",
    )

    for key, value in obj.items():
        key_text = ensure_string(
            key,
            "env key",
        )
        value_text = ensure_string(
            value,
            "env[%s]" % key_text,
            allow_empty=True,
        )

        if "\x00" in key_text or "=" in key_text:
            raise BridgeError(
                "invalid environment variable name: %s"
                % key_text
            )

        if "\x00" in value_text:
            raise BridgeError(
                "environment variable contains NUL: %s"
                % key_text
            )

        env[key_text] = value_text

    return env


def build_stdin(
    request: Mapping[str, Any],
) -> Optional[bytes]:
    has_text = "stdin" in request
    has_base64 = "stdin_base64" in request

    if has_text and has_base64:
        raise BridgeError(
            "use either stdin or stdin_base64, not both"
        )

    if has_text:
        return ensure_string(
            request["stdin"],
            "stdin",
            allow_empty=True,
        ).encode("utf-8")

    if has_base64:
        raw = ensure_string(
            request["stdin_base64"],
            "stdin_base64",
            allow_empty=True,
        )

        try:
            return base64.b64decode(
                raw,
                validate=True,
            )
        except Exception as exc:
            raise BridgeError(
                "stdin_base64 is invalid: %s"
                % exc
            )

    return None


def validate_argv(raw_argv: Any) -> List[str]:
    if not isinstance(raw_argv, list) or not raw_argv:
        raise BridgeError(
            "argv must be a non-empty JSON array"
        )

    argv: List[str] = []

    for index, value in enumerate(raw_argv):
        text = ensure_string(
            value,
            "argv[%d]" % index,
            allow_empty=False,
        )

        if "\x00" in text:
            raise BridgeError(
                "argv[%d] contains NUL"
                % index
            )

        argv.append(text)

    executable = Path(
        argv[0]
    ).name.lower()

    if executable in BLOCKED_EXECUTABLES:
        raise BridgeError(
            "interactive or privileged executable is blocked: %s"
            % executable
        )

    return argv


def _path_candidate_from_arg(
    arg: str,
) -> Optional[str]:
    """Return a path-looking value or None."""

    value = arg

    if value.startswith("file://"):
        value = value[7:]
    elif "=" in value and value.startswith("-"):
        _, possible = value.split(
            "=",
            1,
        )
        value = possible

    if value.startswith(
        (
            "/",
            "~/",
            "../",
            "./",
        )
    ):
        return value

    return None


def _executable_is_safe_system_binary(
    executable: str,
) -> bool:
    path = Path(
        executable
    ).expanduser()

    if not path.is_absolute():
        located = shutil.which(executable)

        if located is None:
            return False

        path = Path(located)

    try:
        resolved = path.resolve(
            strict=True
        )
    except OSError:
        return False

    return any(
        is_within(
            resolved,
            root,
        )
        or resolved == root
        for root in SAFE_EXECUTABLE_ROOTS
    )


def guard_exec_request(
    argv: Sequence[str],
    project_root: Path,
    request: Mapping[str, Any],
) -> str:
    """Apply best-effort confinement for exec.

    This is deliberately conservative. It is not an OS sandbox. It blocks known
    arbitrary-code forms and explicit outside-project path arguments unless the
    request opts out with allow_outside_project=true.
    """

    if request_allow_outside(request):
        return "explicitly_unrestricted"

    executable_name = Path(
        argv[0]
    ).name.lower()

    if not _executable_is_safe_system_binary(
        argv[0]
    ):
        executable_path = Path(
            argv[0]
        ).expanduser()

        if not executable_path.is_absolute():
            executable_path = (
                project_root
                / executable_path
            )

        resolved_executable = executable_path.resolve(
            strict=False
        )

        if not is_within(
            resolved_executable,
            project_root,
        ):
            raise BridgeError(
                "executable is outside the project and is not a standard "
                "system binary; set allow_outside_project=true if this "
                "is intentional"
            )

    if executable_name in INTERPRETER_NAMES:
        if executable_name in {
            "bash",
            "zsh",
            "sh",
            "env",
            "xargs",
            "find",
        }:
            raise BridgeError(
                "%s can launch arbitrary commands; use action=shell with "
                "allow_outside_project=true, or run a project-local script"
                % executable_name
            )

        if any(
            arg in INLINE_CODE_FLAGS
            for arg in argv[1:]
        ):
            raise BridgeError(
                "inline interpreter code is not project-confined; set "
                "allow_outside_project=true or write a project-local "
                "script first"
            )

        script_arg: Optional[str] = None

        for arg in argv[1:]:
            if arg.startswith("-"):
                continue

            script_arg = arg
            break

        if script_arg is not None:
            script_path = Path(
                script_arg
            ).expanduser()

            if not script_path.is_absolute():
                script_path = (
                    project_root
                    / script_path
                )

            resolved_script = script_path.resolve(
                strict=False
            )

            if not is_within(
                resolved_script,
                project_root,
            ):
                raise BridgeError(
                    "interpreter script is outside the project: %s"
                    % resolved_script
                )

    for index, arg in enumerate(
        argv[1:],
        start=1,
    ):
        candidate = _path_candidate_from_arg(
            arg
        )

        if candidate is None:
            continue

        path = Path(
            candidate
        ).expanduser()

        if not path.is_absolute():
            path = (
                project_root
                / path
            )

        resolved = path.resolve(
            strict=False
        )

        if not is_within(
            resolved,
            project_root,
        ):
            raise BridgeError(
                "argv[%d] references a path outside the project: %s; "
                "set allow_outside_project=true if this is intentional"
                % (
                    index,
                    resolved,
                )
            )

    return "best_effort_argument_guard"


def _terminate_process_group(
    process: subprocess.Popen[bytes],
) -> str:
    """Terminate the process group and return the strongest signal used."""

    if process.poll() is not None:
        return "none"

    used = "SIGTERM"

    try:
        os.killpg(
            process.pid,
            signal.SIGTERM,
        )
    except ProcessLookupError:
        return "none"
    except OSError:
        process.terminate()

    try:
        process.wait(
            timeout=PROCESS_TERMINATE_GRACE_SECONDS
        )
        return used
    except subprocess.TimeoutExpired:
        used = "SIGKILL"

        try:
            os.killpg(
                process.pid,
                signal.SIGKILL,
            )
        except ProcessLookupError:
            return "SIGTERM"
        except OSError:
            process.kill()

        try:
            process.wait(
                timeout=PROCESS_TERMINATE_GRACE_SECONDS
            )
        except subprocess.TimeoutExpired:
            pass

        return used


def execute_process(
    argv: List[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    stdin_bytes: Optional[bytes],
    timeout_seconds: int,
    session_dir: Path,
    max_capture_chars: int,
    project_root: Path,
    confinement: str,
    outside_project_allowed: bool,
) -> Dict[str, Any]:
    started = time.monotonic()

    stdout_bytes = b""
    stderr_bytes = b""
    timed_out = False
    exit_code: Optional[int] = None
    timeout_signal = "none"

    try:
        process = subprocess.Popen(
            argv,
            cwd=str(cwd),
            env=dict(env),
            stdin=(
                subprocess.PIPE
                if stdin_bytes is not None
                else subprocess.DEVNULL
            ),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            start_new_session=True,
        )

        try:
            stdout_bytes, stderr_bytes = process.communicate(
                input=stdin_bytes,
                timeout=timeout_seconds,
            )
            exit_code = int(
                process.returncode
            )

        except subprocess.TimeoutExpired:
            timed_out = True

            timeout_signal = _terminate_process_group(
                process
            )

            # A second communicate() returns all buffered output without
            # duplicating partial data from TimeoutExpired.
            stdout_bytes, stderr_bytes = process.communicate()

            exit_code = 124

    except FileNotFoundError:
        raise BridgeError(
            "executable not found: %s"
            % argv[0]
        )
    except PermissionError:
        raise BridgeError(
            "permission denied when starting: %s"
            % argv[0]
        )
    except OSError as exc:
        raise BridgeError(
            "could not start process: %s"
            % exc
        )

    stdout_bytes = stdout_bytes or b""
    stderr_bytes = stderr_bytes or b""

    duration_ms = int(
        (
            time.monotonic()
            - started
        )
        * 1000
    )

    stdout_path = (
        session_dir
        / "stdout.bin"
    )
    stderr_path = (
        session_dir
        / "stderr.bin"
    )

    safe_write_bytes(
        stdout_path,
        stdout_bytes,
        0o600,
    )
    safe_write_bytes(
        stderr_path,
        stderr_bytes,
        0o600,
    )

    stdout_text = decode_process_bytes(
        stdout_bytes
    )
    stderr_text = decode_process_bytes(
        stderr_bytes
    )

    stdout_preview, stdout_truncated = truncate_text(
        stdout_text,
        max_capture_chars,
    )
    stderr_preview, stderr_truncated = truncate_text(
        stderr_text,
        max_capture_chars,
    )

    return {
        "argv": argv,
        "cwd": relative_or_absolute(
            cwd,
            project_root,
        ),
        "exit_code": exit_code,
        "timed_out": timed_out,
        "timeout_seconds": timeout_seconds,
        "timeout_process_group_signal": timeout_signal,
        "process_group_isolated": True,
        "project_confinement": confinement,
        "outside_project_allowed": outside_project_allowed,
        "duration_ms": duration_ms,
        "stdout": stdout_preview,
        "stderr": stderr_preview,
        "stdout_truncated": stdout_truncated,
        "stderr_truncated": stderr_truncated,
        "stdout_file": relative_or_absolute(
            stdout_path,
            project_root,
        ),
        "stderr_file": relative_or_absolute(
            stderr_path,
            project_root,
        ),
    }


def action_exec(
    request: Mapping[str, Any],
    project_root: Path,
    session_dir: Path,
) -> Dict[str, Any]:
    argv = validate_argv(
        request.get("argv")
    )

    confinement = guard_exec_request(
        argv,
        project_root,
        request,
    )

    cwd = resolve_cwd(
        project_root,
        request,
    )

    outside_allowed = request_allow_outside(
        request
    )

    return execute_process(
        argv,
        cwd=cwd,
        env=build_env(request),
        stdin_bytes=build_stdin(request),
        timeout_seconds=request_timeout(request),
        session_dir=session_dir,
        max_capture_chars=request_capture_limit(request),
        project_root=project_root,
        confinement=confinement,
        outside_project_allowed=outside_allowed,
    )


def action_shell(
    request: Mapping[str, Any],
    project_root: Path,
    session_dir: Path,
) -> Dict[str, Any]:
    command = ensure_string(
        request.get("command"),
        "command",
    )

    if SHELL_RISK_PATTERN.search(command):
        raise BridgeError(
            "shell command contains a blocked interactive or privileged "
            "executable"
        )

    if not request_allow_shell(request):
        raise BridgeError(
            "shell syntax is refused by default; set allow_shell=true when a "
            "pipeline or redirection is genuinely required, or use the search "
            "action instead of grep pipelines. allow_shell keeps the cwd "
            "inside the project; allow_outside_project additionally lifts "
            "path confinement"
        )

    shell_path = ensure_string(
        request.get(
            "shell",
            "/bin/zsh",
        ),
        "shell",
    )

    shell_name = Path(
        shell_path
    ).name.lower()

    if shell_name not in {
        "zsh",
        "bash",
        "sh",
    }:
        raise BridgeError(
            "shell must be zsh, bash, or sh"
        )

    cwd = resolve_cwd(
        project_root,
        request,
    )

    return execute_process(
        [
            shell_path,
            "-lc",
            command,
        ],
        cwd=cwd,
        env=build_env(request),
        stdin_bytes=build_stdin(request),
        timeout_seconds=request_timeout(request),
        session_dir=session_dir,
        max_capture_chars=request_capture_limit(request),
        project_root=project_root,
        confinement=(
            "explicitly_unrestricted_shell"
            if request_allow_outside(request)
            else "shell_allowed_cwd_confined"
        ),
        outside_project_allowed=request_allow_outside(request),
    )


def action_write_file(
    request: Mapping[str, Any],
    project_root: Path,
    session_dir: Path,
) -> Dict[str, Any]:
    path = resolve_project_path(
        project_root,
        ensure_string(
            request.get("path"),
            "path",
        ),
        allow_outside=request_allow_outside(
            request
        ),
        must_exist=False,
    )

    encoding = ensure_string(
        request.get(
            "encoding",
            "utf-8",
        ),
        "encoding",
    ).lower()

    content = ensure_string(
        request.get(
            "content",
            "",
        ),
        "content",
        allow_empty=True,
    )

    if encoding in {
        "utf-8",
        "utf8",
        "text",
    }:
        data = content.encode("utf-8")
        normalized_encoding = "utf-8"

    elif encoding == "base64":
        try:
            data = base64.b64decode(
                content,
                validate=True,
            )
        except Exception as exc:
            raise BridgeError(
                "content is not valid base64: %s"
                % exc
            )

        normalized_encoding = "base64"

    else:
        raise BridgeError(
            "encoding must be utf-8 or base64"
        )

    mode = parse_mode(
        request.get("mode")
    )

    if mode is None and path.exists():
        mode = stat_module.S_IMODE(
            path.stat().st_mode
        )

    if mode is None:
        mode = 0o644

    safe_write_bytes(
        path,
        data,
        mode,
    )

    return {
        "path": relative_or_absolute(
            path,
            project_root,
        ),
        "bytes_written": len(data),
        "encoding": normalized_encoding,
        "mode": format(
            mode,
            "04o",
        ),
        "sha256": hashlib.sha256(
            data
        ).hexdigest(),
    }


def action_read_file(
    request: Mapping[str, Any],
    project_root: Path,
    session_dir: Path,
) -> Dict[str, Any]:
    path = resolve_project_path(
        project_root,
        ensure_string(
            request.get("path"),
            "path",
        ),
        allow_outside=request_allow_outside(
            request
        ),
        must_exist=True,
    )

    if not path.is_file():
        raise BridgeError(
            "path is not a regular file: %s"
            % path
        )

    max_bytes = ensure_int(
        request.get(
            "max_bytes",
            500_000,
        ),
        "max_bytes",
        1,
        MAX_READ_BYTES,
    )

    encoding = ensure_string(
        request.get(
            "encoding",
            "utf-8",
        ),
        "encoding",
    ).lower()

    data = path.read_bytes()
    truncated = len(data) > max_bytes
    shown = data[:max_bytes]

    if encoding in {
        "utf-8",
        "utf8",
        "text",
    }:
        content = shown.decode(
            "utf-8",
            errors="replace",
        )
        normalized_encoding = "utf-8"

    elif encoding == "base64":
        content = base64.b64encode(
            shown
        ).decode("ascii")
        normalized_encoding = "base64"

    else:
        raise BridgeError(
            "encoding must be utf-8 or base64"
        )

    return {
        "path": relative_or_absolute(
            path,
            project_root,
        ),
        "size_bytes": len(data),
        "returned_bytes": len(shown),
        "truncated": truncated,
        "encoding": normalized_encoding,
        "content": content,
    }


def action_list_dir(
    request: Mapping[str, Any],
    project_root: Path,
    session_dir: Path,
) -> Dict[str, Any]:
    path = resolve_project_path(
        project_root,
        ensure_string(
            request.get(
                "path",
                ".",
            ),
            "path",
        ),
        allow_outside=request_allow_outside(
            request
        ),
        must_exist=True,
    )

    if not path.is_dir():
        raise BridgeError(
            "path is not a directory: %s"
            % path
        )

    limit = ensure_int(
        request.get(
            "limit",
            500,
        ),
        "limit",
        1,
        5_000,
    )

    all_children = sorted(
        path.iterdir(),
        key=lambda item: item.name.lower(),
    )

    entries: List[Dict[str, Any]] = []

    for child in all_children[:limit]:
        try:
            st = child.lstat()

            kind = (
                "symlink"
                if child.is_symlink()
                else "directory"
                if child.is_dir()
                else "file"
                if child.is_file()
                else "other"
            )

            entries.append(
                {
                    "name": child.name,
                    "kind": kind,
                    "size_bytes": int(
                        st.st_size
                    ),
                    "modified_ns": int(
                        st.st_mtime_ns
                    ),
                }
            )

        except OSError as exc:
            entries.append(
                {
                    "name": child.name,
                    "kind": "unreadable",
                    "error": str(exc),
                }
            )

    return {
        "path": relative_or_absolute(
            path,
            project_root,
        ),
        "entries": entries,
        "truncated": (
            len(all_children)
            > len(entries)
        ),
    }


def action_stat(
    request: Mapping[str, Any],
    project_root: Path,
    session_dir: Path,
) -> Dict[str, Any]:
    path = resolve_project_path(
        project_root,
        ensure_string(
            request.get("path"),
            "path",
        ),
        allow_outside=request_allow_outside(
            request
        ),
        must_exist=True,
    )

    st = path.lstat()

    kind = (
        "symlink"
        if path.is_symlink()
        else "directory"
        if path.is_dir()
        else "file"
        if path.is_file()
        else "other"
    )

    return {
        "path": relative_or_absolute(
            path,
            project_root,
        ),
        "kind": kind,
        "size_bytes": int(
            st.st_size
        ),
        "mode": format(
            stat_module.S_IMODE(
                st.st_mode
            ),
            "04o",
        ),
        "modified_ns": int(
            st.st_mtime_ns
        ),
        "created_ns": int(
            getattr(
                st,
                "st_birthtime",
                st.st_ctime,
            )
            * 1_000_000_000
        ),
    }


def action_replace_in_file(
    request: Mapping[str, Any],
    project_root: Path,
    session_dir: Path,
) -> Dict[str, Any]:
    """Targeted edit by exact string match.

    Before this, every edit was a write_file of the whole file, which meant the
    assistant had to re-emit the entire content through the chat transport. That
    is slow, expensive in context, and turns a two-line change into an
    opportunity to corrupt everything else in the file.

    The match must be unique unless replace_all is set, so an ambiguous edit
    fails loudly instead of silently changing the wrong occurrence. The previous
    content is kept in the session directory so any edit can be undone.
    """

    path = resolve_project_path(
        project_root,
        ensure_string(request.get("path"), "path"),
        allow_outside=request_allow_outside(request),
        must_exist=True,
    )

    if not path.is_file():
        raise BridgeError("path is not a regular file: %s" % path)

    old = ensure_string(request.get("old"), "old", allow_empty=False)
    new = ensure_string(request.get("new"), "new", allow_empty=True)

    if old == new:
        raise BridgeError("old and new are identical; nothing to do")

    replace_all = False

    if "replace_all" in request:
        replace_all = ensure_bool(request["replace_all"], "replace_all")

    raw = path.read_bytes()

    if len(raw) > MAX_READ_BYTES:
        raise BridgeError(
            "file is too large to edit safely: %d bytes" % len(raw)
        )

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise BridgeError(
            "file is not valid UTF-8; use write_file with base64 instead"
        )

    occurrences = text.count(old)

    if occurrences == 0:
        raise BridgeError(
            "old text not found in %s; it must match exactly, including "
            "indentation and line endings"
            % relative_or_absolute(path, project_root)
        )

    if occurrences > 1 and not replace_all:
        raise BridgeError(
            "old text matches %d times in %s; make it unique or set "
            "replace_all=true"
            % (
                occurrences,
                relative_or_absolute(path, project_root),
            )
        )

    updated = text.replace(old, new) if replace_all else text.replace(old, new, 1)

    backup_path = session_dir / "before-edit.txt"
    safe_write_bytes(backup_path, raw, 0o600)

    try:
        original_mode = stat_module.S_IMODE(path.stat().st_mode)
    except OSError:
        original_mode = None

    safe_write_bytes(path, updated.encode("utf-8"), original_mode)

    return {
        "path": relative_or_absolute(path, project_root),
        "replacements": occurrences if replace_all else 1,
        "occurrences_found": occurrences,
        "bytes_before": len(raw),
        "bytes_after": len(updated.encode("utf-8")),
        "backup_file": relative_or_absolute(backup_path, project_root),
    }


SEARCH_SKIP_DIRECTORIES = {
    ".git",
    ".bridge",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".mypy_cache",
    ".pytest_cache",
}

SEARCH_MAX_FILE_BYTES = 2_000_000


def action_search(
    request: Mapping[str, Any],
    project_root: Path,
    session_dir: Path,
) -> Dict[str, Any]:
    """Project-confined regex search.

    This exists so that the everyday reason to reach for `shell` - a grep
    piped into head - no longer requires unlocking shell syntax at all. It walks
    the tree in Python, so there is no command line to quote and nothing for a
    stray metacharacter to do.
    """

    pattern_text = ensure_string(request.get("pattern"), "pattern", allow_empty=False)

    # Verified live 2026-07-27: asked to list files by name, ChatGPT reached
    # straight for search and invented "type": "path". Finding a file by NAME is
    # at least as common as grepping contents, and without it the assistant
    # reads every file in the tree to get zero matches - here 29 files including
    # several megabytes of message exports - and then falls back to list_dir.
    match_mode = ensure_string(request.get("match", "content"), "match").lower()

    if match_mode not in {"content", "name", "both"}:
        raise BridgeError('match must be "content", "name" or "both"')

    ignore_case = True

    if "ignore_case" in request:
        ignore_case = ensure_bool(request["ignore_case"], "ignore_case")

    try:
        pattern = re.compile(
            pattern_text,
            re.IGNORECASE if ignore_case else 0,
        )
    except re.error as exc:
        raise BridgeError("pattern is not a valid regular expression: %s" % exc)

    root = resolve_project_path(
        project_root,
        ensure_string(request.get("path", "."), "path"),
        allow_outside=request_allow_outside(request),
        must_exist=True,
    )

    if not root.is_dir():
        raise BridgeError("path is not a directory: %s" % root)

    glob_filter = request.get("glob")

    if glob_filter is not None:
        glob_filter = ensure_string(glob_filter, "glob", allow_empty=False)

    max_results = ensure_int(
        request.get("max_results", 200),
        "max_results",
        1,
        2_000,
    )

    matches: List[Dict[str, Any]] = []
    files_scanned = 0
    files_skipped = 0
    truncated = False

    for directory, subdirectories, filenames in os.walk(str(root)):
        subdirectories[:] = sorted(
            name
            for name in subdirectories
            if name not in SEARCH_SKIP_DIRECTORIES
            and not name.startswith(".tmp")
        )

        for filename in sorted(filenames):
            if truncated:
                break

            candidate = Path(directory) / filename

            if glob_filter and not candidate.match(glob_filter):
                continue

            relative = relative_or_absolute(candidate, project_root)

            if match_mode in ("name", "both") and pattern.search(candidate.name):
                try:
                    size = candidate.stat().st_size
                except OSError:
                    size = 0

                matches.append(
                    {
                        "path": relative,
                        "kind": "name",
                        "size_bytes": size,
                    }
                )

                if len(matches) >= max_results:
                    truncated = True
                    break

            if match_mode == "name":
                continue

            try:
                if candidate.stat().st_size > SEARCH_MAX_FILE_BYTES:
                    files_skipped += 1
                    continue
                blob = candidate.read_bytes()
            except OSError:
                files_skipped += 1
                continue

            if b"\x00" in blob[:8192]:
                files_skipped += 1
                continue

            files_scanned += 1

            for number, line in enumerate(
                blob.decode("utf-8", "replace").splitlines(),
                start=1,
            ):
                if not pattern.search(line):
                    continue

                matches.append(
                    {
                        "path": relative,
                        "line": number,
                        "text": line.strip()[:300],
                    }
                )

                if len(matches) >= max_results:
                    truncated = True
                    break

        if truncated:
            break

    return {
        "pattern": pattern_text,
        "match": match_mode,
        "root": relative_or_absolute(root, project_root),
        "match_count": len(matches),
        "files_scanned": files_scanned,
        "files_skipped": files_skipped,
        "truncated": truncated,
        "matches": matches,
    }


def action_ping(
    request: Mapping[str, Any],
    project_root: Path,
    session_dir: Path,
) -> Dict[str, Any]:
    return {
        "message": "pong",
        "python": sys.version.split()[0],
        "runner": str(
            Path(__file__).resolve()
        ),
        "process_tree_timeout": True,
        "process_confinement": (
            "best_effort unless allow_outside_project=true"
        ),
    }


# Verified live 2026-07-27: ChatGPT sent {"action":"search","type":"path"},
# expecting a filename search. The runner ignored the unknown key, searched file
# CONTENTS instead, and returned zero matches - so the assistant believed it had
# asked one thing and been answered about another, and burned a round finding
# out. Unknown keys are now refused with the list of what is accepted, which
# turns a silent mismatch into one corrective sentence.
COMMON_KEYS = frozenset({
    "schema_version",
    "id",
    "action",
    "allow_outside_project",
    "allow_shell",
})

PROCESS_KEYS = frozenset({
    "cwd",
    "env",
    "stdin",
    "stdin_base64",
    "timeout_seconds",
    "max_capture_chars",
    "expect_exit_codes",
})

ACTION_KEYS = {
    "exec": PROCESS_KEYS | {"argv"},
    "shell": PROCESS_KEYS | {"command", "shell"},
    "write_file": frozenset({"path", "content", "encoding", "mode"}),
    "replace_in_file": frozenset({"path", "old", "new", "replace_all"}),
    "read_file": frozenset({"path", "encoding", "max_bytes"}),
    "list_dir": frozenset({"path", "limit"}),
    "search": frozenset({
        "pattern", "path", "glob", "max_results", "ignore_case", "match",
    }),
    "stat": frozenset({"path"}),
    "ping": frozenset(),
}


def validate_request_keys(request: Mapping[str, Any], action: str) -> None:
    allowed = COMMON_KEYS | ACTION_KEYS.get(action, frozenset())
    unknown = sorted(set(request) - allowed)

    if not unknown:
        return

    raise BridgeError(
        "unknown field%s for action %s: %s. Accepted: %s"
        % (
            "" if len(unknown) == 1 else "s",
            action,
            ", ".join(unknown),
            ", ".join(sorted(allowed)),
        )
    )


ACTION_HANDLERS = {
    "exec": action_exec,
    "shell": action_shell,
    "write_file": action_write_file,
    "replace_in_file": action_replace_in_file,
    "read_file": action_read_file,
    "list_dir": action_list_dir,
    "search": action_search,
    "stat": action_stat,
    "ping": action_ping,
}


def normalize_request_id(raw: Any) -> str:
    if raw is None:
        return uuid.uuid4().hex

    request_id = ensure_string(
        raw,
        "id",
    )

    if not re.fullmatch(
        r"[A-Za-z0-9._-]{1,100}",
        request_id,
    ):
        raise BridgeError(
            "id may contain only letters, digits, dot, underscore, "
            "and hyphen"
        )

    return request_id


def make_session_dir(
    project_root: Path,
    request_id: str,
) -> Path:
    base = (
        project_root
        / ".bridge"
        / "sessions"
    )

    base.mkdir(
        parents=True,
        exist_ok=True,
    )

    candidate = base / (
        compact_timestamp()
        + "-"
        + request_id
    )

    suffix = 1

    while candidate.exists():
        candidate = base / (
            compact_timestamp()
            + "-"
            + request_id
            + "-%d"
            % suffix
        )
        suffix += 1

    candidate.mkdir(
        parents=True,
        mode=0o700,
    )

    return candidate


CHAT_CLIP_THRESHOLD = 6_000
CHAT_CLIP_HEAD_TAIL = 3_000


def clip_for_chat(value: Any, state: Dict[str, bool]) -> Any:
    """Shorten long strings anywhere in the result, recursively."""

    if isinstance(value, str):
        if len(value) > CHAT_CLIP_THRESHOLD:
            state["changed"] = True
            return (
                value[:CHAT_CLIP_HEAD_TAIL]
                + "\n...[truncated by Bryggan chat transport]...\n"
                + value[-CHAT_CLIP_HEAD_TAIL:]
            )
        return value

    if isinstance(value, list):
        return [clip_for_chat(item, state) for item in value]

    if isinstance(value, dict):
        return {key: clip_for_chat(item, state) for key, item in value.items()}

    return value


def build_chat_result(
    result: Mapping[str, Any],
    limit: int,
    result_reference: str,
    original_bytes: int,
) -> str:
    """Produce a chat-sized rendering of a result.

    This used to be a 60-line Python program built up as an AppleScript string
    literal and written to disk on every oversized result - precisely the
    generate-code-through-a-string-parser pattern Bryggan was created to get rid
    of. It belongs here, where it is ordinary testable code.

    COMPACT ON PURPOSE - verified live 2026-07-27. Pretty-printed JSON does not
    survive the trip into ChatGPT's composer: ProseMirror turns each run of
    indentation spaces into U+00A0 non-breaking spaces, and JSON.parse then dies
    with "Unrecognized token ' '". Compact output has no consecutive spaces, so
    there is nothing to convert. result.json on disk stays pretty-printed for
    human reading; only the chat copy is compact.
    """

    state = {"changed": False}
    payload = clip_for_chat(dict(result), state)

    payload["_bridge_transport"] = {
        "result_file": result_reference,
        "chat_truncated": state["changed"],
        "original_bytes": original_bytes,
    }

    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    if len(text) <= limit:
        return text

    payload["_bridge_transport"]["chat_truncated"] = True
    data = payload.get("data")

    # A search returning 200 matches is ~57 KB of many small strings, so
    # per-string clipping does nothing and the old fallback deleted the whole
    # list. That left the assistant with no results at all and forced a rerun.
    # Trim lists down instead: a prefix of the matches is genuinely useful.
    if isinstance(data, dict):
        for key in ("matches", "entries"):
            items = data.get(key)

            if not isinstance(items, list) or not items:
                continue

            for keep in (100, 50, 25, 10, 5):
                if keep >= len(items):
                    continue

                data[key] = items[:keep]
                data[key + "_truncated"] = {
                    "shown": keep,
                    "total": len(items),
                    "full_result": result_reference,
                }

                text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

                if len(text) <= limit:
                    return text

    # Last resort: the bulky free-text fields go, with a pointer to the copy on
    # disk. Applies mainly to a large stdout, where a prefix is less useful.
    if isinstance(data, dict):
        for key in ("stdout", "stderr", "content"):
            if key in data and isinstance(data[key], str):
                data[key] = (
                    "[omitted from chat; full result stored in %s]"
                    % result_reference
                )

        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

        if len(text) <= limit:
            return text

        for key in ("matches", "entries"):
            if key in data:
                data[key] = (
                    "[omitted from chat; full result stored in %s]"
                    % result_reference
                )

    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


MAX_LOG_BYTES = 1_000_000


def rotate_log(path: Path) -> bool:
    """Truncate a log to its last half once it passes MAX_LOG_BYTES.

    Retention only ever pruned .bridge/sessions, so bridge.log and especially
    controller.log grew without limit - and controller.log is the chatty one
    (379 lines after a single day of testing, 150 of them tab-lookup debug).
    Kept as a truncation rather than a rename so there is exactly one file to
    tail and no .1/.2 generations to reason about.
    """

    try:
        if not path.is_file() or path.stat().st_size <= MAX_LOG_BYTES:
            return False

        data = path.read_bytes()
        keep = data[len(data) // 2 :]
        newline = keep.find(b"\n")

        if newline >= 0:
            keep = keep[newline + 1 :]

        header = (
            "--- trimmed %s: kept the most recent %d bytes ---\n"
            % (utc_now_iso(), len(keep))
        ).encode("utf-8")

        safe_write_bytes(path, header + keep, 0o600)
        return True
    except OSError:
        return False


def prune_sessions(project_root: Path, keep_days: int) -> Dict[str, Any]:
    """Delete audit directories older than keep_days, and trim the logs.

    .bridge grows without limit otherwise, and the README notes it can hold task
    and account data, so unbounded retention is a liability rather than a
    feature.
    """

    bridge = project_root / ".bridge"
    rotated = [
        name
        for name in ("controller.log", "bridge.log")
        if rotate_log(bridge / name)
    ]

    base = bridge / "sessions"

    if not base.is_dir():
        return {"removed": 0, "kept": 0, "rotated": rotated}

    cutoff = time.time() - (keep_days * 86_400)
    removed = 0
    kept = 0

    for entry in base.iterdir():
        if not entry.is_dir():
            continue
        try:
            if entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
            else:
                kept += 1
        except OSError:
            kept += 1

    return {"removed": removed, "kept": kept, "rotated": rotated}


def handle_request(
    request: Dict[str, Any],
    project_root: Path,
    session_dir_override: Optional[Path] = None,
    audit_root: Optional[Path] = None,
) -> Dict[str, Any]:
    started_iso = utc_now_iso()
    started_monotonic = time.monotonic()

    request_id = normalize_request_id(
        request.get("id")
    )

    action = ensure_string(
        request.get("action"),
        "action",
    ).lower()

    if action not in ACTION_HANDLERS:
        raise BridgeError(
            "unsupported action: %s. Available: %s. Note that set_target and "
            "shutdown are handled by the controller, not by this runner - if one "
            "reached here the controller did not intercept it."
            % (action, ", ".join(sorted(ACTION_HANDLERS)))
        )

    validate_request_keys(request, action)

    schema = request.get(
        "schema_version",
        SCHEMA_VERSION,
    )

    if schema != SCHEMA_VERSION:
        raise BridgeError(
            "schema_version must be %d"
            % SCHEMA_VERSION
        )

    audit_base = audit_root if audit_root is not None else project_root

    if session_dir_override is not None:
        session_dir = session_dir_override
        session_dir.mkdir(parents=True, exist_ok=True)
    else:
        session_dir = make_session_dir(
            audit_base,
            request_id,
        )

    request_for_log = dict(request)
    request_for_log.setdefault(
        "id",
        request_id,
    )
    request_for_log.setdefault(
        "schema_version",
        SCHEMA_VERSION,
    )

    write_json(
        session_dir / "request.json",
        request_for_log,
    )

    try:
        data = ACTION_HANDLERS[action](
            request,
            project_root,
            session_dir,
        )

        ok = True
        status = "ok"
        error = None

        if action in {
            "exec",
            "shell",
        }:
            expected = request_expected_exit_codes(request)
            exit_code = data.get("exit_code")

            data["expected_exit_codes"] = list(expected)

            if exit_code not in expected:
                ok = False
                status = "error"

                error = {
                    "type": "ProcessExitError",
                    "message": (
                        "process exited with status %s (expected %s)"
                        % (
                            exit_code,
                            ", ".join(str(code) for code in expected),
                        )
                    ),
                }

    except BridgeError as exc:
        ok = False
        status = "error"
        data = None

        error = {
            "type": exc.__class__.__name__,
            "message": str(exc),
        }

    except Exception as exc:
        ok = False
        status = "error"
        data = None

        traceback_path = (
            session_dir
            / "traceback.txt"
        )

        error = {
            "type": exc.__class__.__name__,
            "message": str(exc),
            "traceback_file": relative_or_absolute(
                traceback_path,
                project_root,
            ),
        }

        safe_write_bytes(
            traceback_path,
            traceback.format_exc().encode(
                "utf-8"
            ),
            0o600,
        )

    result: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "id": request_id,
        "action": action,
        "status": status,
        "ok": ok,
        "started_at": started_iso,
        "finished_at": utc_now_iso(),
        "duration_ms": int(
            (
                time.monotonic()
                - started_monotonic
            )
            * 1000
        ),
        "project_root": str(
            project_root
        ),
        "session_dir": relative_or_absolute(
            session_dir,
            project_root,
        ),
        "data": data,
        "error": error,
    }

    write_json(
        session_dir / "result.json",
        result,
    )

    append_jsonl(
        audit_base
        / ".bridge"
        / "bridge.log",
        {
            "finished_at": result[
                "finished_at"
            ],
            "id": request_id,
            "action": action,
            "status": status,
            "ok": ok,
            "duration_ms": result[
                "duration_ms"
            ],
            "session_dir": result[
                "session_dir"
            ],
        },
    )

    return result


def fatal_result(
    message: str,
    project_root: Optional[Path] = None,
) -> Dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "id": None,
        "action": None,
        "status": "error",
        "ok": False,
        "started_at": utc_now_iso(),
        "finished_at": utc_now_iso(),
        "duration_ms": 0,
        "project_root": (
            str(project_root)
            if project_root
            else None
        ),
        "session_dir": None,
        "data": None,
        "error": {
            "type": "BridgeFatalError",
            "message": message,
        },
    }


def run_self_test() -> int:
    failures: List[str] = []

    def check(
        condition: bool,
        label: str,
    ) -> None:
        if not condition:
            failures.append(label)

    with tempfile.TemporaryDirectory(
        prefix="bryggan-self-test-"
    ) as temp_name:
        root = Path(
            temp_name
        ).resolve()

        (
            root
            / "AGENTS.md"
        ).write_text(
            "self-test\n",
            encoding="utf-8",
        )

        (
            root
            / "README.md"
        ).write_text(
            "self-test\n",
            encoding="utf-8",
        )

        ping = handle_request(
            {
                "schema_version": 1,
                "id": "ping",
                "action": "ping",
            },
            root,
        )

        check(
            bool(ping.get("ok"))
            and ping.get(
                "data",
                {},
            ).get("message")
            == "pong",
            "ping",
        )

        write_result = handle_request(
            {
                "schema_version": 1,
                "id": "write",
                "action": "write_file",
                "path": "tmp/example.txt",
                "encoding": "utf-8",
                "content": "hello\n",
            },
            root,
        )

        check(
            bool(write_result.get("ok")),
            "write_file",
        )

        read_result = handle_request(
            {
                "schema_version": 1,
                "id": "read",
                "action": "read_file",
                "path": "tmp/example.txt",
                "encoding": "utf-8",
            },
            root,
        )

        check(
            bool(read_result.get("ok"))
            and read_result.get(
                "data",
                {},
            ).get("content")
            == "hello\n",
            "read_file",
        )

        echo_path = (
            "/bin/echo"
            if Path(
                "/bin/echo"
            ).exists()
            else shutil.which("echo")
        )

        if echo_path:
            exec_result = handle_request(
                {
                    "schema_version": 1,
                    "id": "exec",
                    "action": "exec",
                    "argv": [
                        echo_path,
                        "bridge-ok",
                    ],
                },
                root,
            )

            check(
                bool(exec_result.get("ok"))
                and "bridge-ok"
                in exec_result.get(
                    "data",
                    {},
                ).get(
                    "stdout",
                    "",
                ),
                "exec",
            )
        else:
            failures.append(
                "exec:no-echo"
            )

        inline_result = handle_request(
            {
                "schema_version": 1,
                "id": "inline",
                "action": "exec",
                "argv": [
                    sys.executable,
                    "-c",
                    "print('should-not-run')",
                ],
            },
            root,
        )

        check(
            not bool(
                inline_result.get("ok")
            ),
            "inline-interpreter-block",
        )

        shell_result = handle_request(
            {
                "schema_version": 1,
                "id": "shell",
                "action": "shell",
                "command": (
                    "printf bridge-shell-ok"
                ),
                "shell": "/bin/sh",
                "allow_outside_project": True,
            },
            root,
        )

        check(
            bool(shell_result.get("ok"))
            and "bridge-shell-ok"
            in shell_result.get(
                "data",
                {},
            ).get(
                "stdout",
                "",
            ),
            "shell",
        )

        outside_result = handle_request(
            {
                "schema_version": 1,
                "id": "outside",
                "action": "read_file",
                "path": str(
                    root.parent
                    / "not-allowed.txt"
                ),
            },
            root,
        )

        check(
            not bool(
                outside_result.get("ok")
            ),
            "project-confinement",
        )

        sudo_result = handle_request(
            {
                "schema_version": 1,
                "id": "sudo",
                "action": "exec",
                "argv": [
                    "sudo",
                    "true",
                ],
            },
            root,
        )

        check(
            not bool(
                sudo_result.get("ok")
            ),
            "sudo-block",
        )

        timeout_result = handle_request(
            {
                "schema_version": 1,
                "id": "timeout",
                "action": "exec",
                "argv": [
                    sys.executable,
                    "-c",
                    (
                        "import time; "
                        "time.sleep(10)"
                    ),
                ],
                "allow_outside_project": True,
                "timeout_seconds": 1,
            },
            root,
        )

        timeout_data = (
            timeout_result.get("data")
            or {}
        )

        check(
            timeout_data.get(
                "timed_out"
            )
            is True
            and timeout_data.get(
                "process_group_isolated"
            )
            is True
            and timeout_data.get(
                "exit_code"
            )
            == 124,
            "process-group-timeout",
        )

    if failures:
        sys.stderr.write(
            "BRIDGE_RUNNER_SELF_TEST=ERROR "
            + ",".join(failures)
            + "\n"
        )
        return 1

    sys.stdout.write(
        "BRIDGE_RUNNER_SELF_TEST=OK\n"
    )
    return 0


def parse_args(
    argv: Optional[List[str]] = None,
) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run one structured Bryggan JSON request"
        )
    )

    parser.add_argument(
        "--self-test",
        action="store_true",
        help=(
            "Run the built-in self-test and exit"
        ),
    )

    parser.add_argument(
        "--project-root",
        help=(
            "Project root used for relative paths and confinement"
        ),
    )

    parser.add_argument(
        "--request-file",
        help="UTF-8 JSON request file",
    )

    parser.add_argument(
        "--result-file",
        help=(
            "Optional path for the JSON result"
        ),
    )

    parser.add_argument(
        "--pretty",
        action="store_true",
        help=(
            "Pretty-print result to stdout"
        ),
    )

    parser.add_argument(
        "--session-dir",
        help=(
            "Use this directory for the audit trail instead of creating one "
            "under .bridge/sessions. Lets the caller keep every artifact for a "
            "job in a single directory."
        ),
    )

    parser.add_argument(
        "--chat-result-file",
        help=(
            "Also write a chat-sized rendering of the result here"
        ),
    )

    parser.add_argument(
        "--max-chat-chars",
        type=int,
        default=24_000,
        help=(
            "Character budget for --chat-result-file (default: 24000)"
        ),
    )

    parser.add_argument(
        "--audit-root",
        help=(
            "Where .bridge/ lives. Defaults to the project root. Bryggan now "
            "serves several projects, so it points this at its own folder: one "
            "history in one place, one .gitignore, and prune works globally "
            "instead of littering every target folder with an audit trail."
        ),
    )

    parser.add_argument(
        "--prune-days",
        type=int,
        help=(
            "Delete .bridge/sessions entries older than this many days, then "
            "exit. Runs on its own; no request needed."
        ),
    )

    return parser.parse_args(argv)


def main(
    argv: Optional[List[str]] = None,
) -> int:
    args = parse_args(argv)

    if args.self_test:
        return run_self_test()

    if args.prune_days is not None:
        if not args.project_root and not args.audit_root:
            sys.stderr.write(
                "--prune-days requires --project-root or --audit-root\n"
            )
            return 2

        prune_base = Path(
            args.audit_root or args.project_root
        ).expanduser().resolve(strict=True)

        summary = prune_sessions(prune_base, max(0, args.prune_days))

        sys.stdout.write(json.dumps(summary, ensure_ascii=False) + "\n")
        return 0

    if (
        not args.project_root
        or not args.request_file
    ):
        sys.stderr.write(
            "--project-root and --request-file are required "
            "unless --self-test is used\n"
        )
        return 2

    project_root: Optional[Path] = None
    result: Dict[str, Any]

    try:
        project_root = Path(
            args.project_root
        ).expanduser().resolve(
            strict=True
        )

        guard_project_root(project_root)

        request_path = Path(
            args.request_file
        ).expanduser().resolve(
            strict=True
        )

        request = load_request(
            request_path
        )

        session_override: Optional[Path] = None

        if args.session_dir:
            session_override = (
                Path(args.session_dir).expanduser().resolve(strict=False)
            )

        audit_override: Optional[Path] = None

        if args.audit_root:
            audit_override = (
                Path(args.audit_root).expanduser().resolve(strict=False)
            )

        result = handle_request(
            request,
            project_root,
            session_dir_override=session_override,
            audit_root=audit_override,
        )

    except Exception as exc:
        result = fatal_result(
            str(exc),
            project_root,
        )

    if args.result_file:
        result_path = Path(
            args.result_file
        ).expanduser().resolve(
            strict=False
        )

        write_json(
            result_path,
            result,
        )

    if args.chat_result_file:
        chat_path = Path(args.chat_result_file).expanduser().resolve(strict=False)

        try:
            full_text = json.dumps(result, ensure_ascii=False, sort_keys=True)
            reference = (
                relative_or_absolute(
                    Path(args.result_file).expanduser().resolve(strict=False),
                    project_root,
                )
                if (args.result_file and project_root)
                else str(args.result_file or "")
            )

            chat_text = build_chat_result(
                result,
                max(1_000, args.max_chat_chars),
                reference,
                len(full_text.encode("utf-8")),
            )
        except Exception as exc:  # noqa: BLE001 - transport must not break
            chat_text = json.dumps(
                {
                    "schema_version": SCHEMA_VERSION,
                    "status": "transport_truncated",
                    "ok": False,
                    "error": {
                        "type": "ChatTransportError",
                        "message": str(exc),
                    },
                },
                ensure_ascii=False,
                indent=2,
            )

        safe_write_bytes(chat_path, chat_text.encode("utf-8") + b"\n")

    output = json.dumps(
        result,
        ensure_ascii=False,
        indent=(
            2
            if args.pretty
            else None
        ),
        sort_keys=True,
    )

    sys.stdout.write(
        output
        + "\n"
    )

    return 0


if __name__ == "__main__":
    sys.exit(main())