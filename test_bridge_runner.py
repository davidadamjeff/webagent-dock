#!/usr/bin/env python3
"""Smoke tests for scripts/bryggan/bridge_runner.py.

  python3 -m pytest scripts/bryggan/ -q

History (2026-07-26): this file used to live at bryggan/test_bridge_runner.py next
to an EARLIER copy of the runner, and it contained no `def test_*` functions at
all - it was a `main()` that pytest silently collected as zero tests, so the repo
reported a test file it never actually ran. It has been moved next to the
surviving hardened runner and rewritten as real tests.

The interesting difference between the two copies was the shell policy: the old
runner ran `action: shell` unconditionally, the hardened one refuses it. That
refusal is asserted here so the hardening cannot be lost silently.

2026-07-27: shell is now gated on `allow_shell` rather than
`allow_outside_project`, so that a routine pipeline no longer forces the caller
to switch off path confinement as well. Both the new flag and the legacy one are
asserted, because stored requests and habits still use the old spelling.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

RUNNER = Path(__file__).with_name("bridge_runner.py")
CONFIG = Path(__file__).with_name("bryggan_config.py")
PROFILES = Path(__file__).parent / "profiles"


def make_root(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "AGENTS.md").write_text("# Test\n", encoding="utf-8")
    (root / "README.md").write_text("# Test project\n", encoding="utf-8")
    (root / "tmp").mkdir(exist_ok=True)
    (root / "tmp" / "example.txt").write_text("hello\nworld\n", encoding="utf-8")
    return root


def run_request(root: Path, request, extra=()):
    req = root / "request.json"
    res = root / "result.json"
    req.write_text(json.dumps(request), encoding="utf-8")
    subprocess.run(
        [sys.executable, str(RUNNER), "--project-root", str(root),
         "--request-file", str(req), "--result-file", str(res)] + list(extra),
        stdout=subprocess.DEVNULL, check=False,
    )
    return json.loads(res.read_text(encoding="utf-8"))


def call(request, extra=()):
    with tempfile.TemporaryDirectory() as temporary:
        return run_request(make_root(Path(temporary)), request, extra)


@pytest.fixture()
def project(tmp_path):
    """A project root that survives the test, so files can be inspected."""
    return make_root(tmp_path / "project")


def req(**kw):
    return dict({"schema_version": 1, "id": kw.get("action", "r")}, **kw)


# ------------------------------------------------------------ existing floor


def test_ping():
    assert call(req(action="ping"))["ok"] is True


def test_write_then_exec_reads_it_back():
    out = call(req(action="exec", argv=["/bin/cat", "tmp/example.txt"]))
    assert out["ok"] is True
    assert out["data"]["stdout"] == "hello\nworld\n"


def test_read_outside_project_root_is_refused():
    out = call(req(action="read_file", path="/etc/passwd"))
    assert out["ok"] is False
    assert "outside the project root" in out["error"]["message"]


def test_privileged_executable_is_blocked():
    out = call(req(action="exec", argv=["sudo", "true"]))
    assert out["ok"] is False
    assert "blocked" in out["error"]["message"]


def test_shell_is_refused_by_default():
    """The hardening the older duplicate lacked - keep it."""
    out = call(req(action="shell", command="printf hello | tr a-z A-Z", shell="/bin/bash"))
    assert out["ok"] is False
    assert "allow_shell" in out["error"]["message"]


def test_shell_runs_when_explicitly_unconfined():
    """The legacy spelling must keep working for stored requests."""
    out = call(req(action="shell", command="printf hello | tr a-z A-Z",
                   shell="/bin/bash", allow_outside_project=True))
    assert out["ok"] is True
    assert out["data"]["stdout"] == "HELLO"


# ------------------------------------------------- allow_shell vs confinement


def test_allow_shell_runs_pipeline_without_lifting_path_confinement():
    out = call(req(action="shell", command="printf hello | tr a-z A-Z",
                   shell="/bin/bash", allow_shell=True))
    assert out["ok"] is True
    assert out["data"]["stdout"] == "HELLO"
    assert out["data"]["outside_project_allowed"] is False
    assert out["data"]["project_confinement"] == "shell_allowed_cwd_confined"


def test_allow_shell_does_not_permit_a_blocked_executable():
    out = call(req(action="shell", command="sudo id", shell="/bin/bash",
                   allow_shell=True))
    assert out["ok"] is False
    assert "blocked" in out["error"]["message"]


# ------------------------------------------------------------ expect_exit_codes


def test_nonzero_exit_is_an_error_by_default():
    out = call(req(action="exec", argv=["/usr/bin/grep", "nope", "tmp/example.txt"]))
    assert out["ok"] is False
    assert out["error"]["type"] == "ProcessExitError"


def test_expected_nonzero_exit_is_success():
    """grep exiting 1 means 'no match', not 'failed'."""
    out = call(req(action="exec", argv=["/usr/bin/grep", "nope", "tmp/example.txt"],
                   expect_exit_codes=[0, 1]))
    assert out["ok"] is True
    assert out["data"]["exit_code"] == 1
    assert out["data"]["expected_exit_codes"] == [0, 1]


def test_expect_exit_codes_must_be_a_list():
    out = call(req(action="exec", argv=["/bin/echo", "x"], expect_exit_codes=0))
    assert out["ok"] is False
    assert "expect_exit_codes" in out["error"]["message"]


# ------------------------------------------------------------ replace_in_file


def test_replace_in_file_edits_and_keeps_a_backup(project):
    out = run_request(project, req(action="replace_in_file", path="tmp/example.txt",
                                   old="world", new="there"))
    assert out["ok"] is True
    assert out["data"]["replacements"] == 1
    assert (project / "tmp" / "example.txt").read_text() == "hello\nthere\n"
    backup = project / out["data"]["backup_file"]
    assert backup.read_text() == "hello\nworld\n"


def test_replace_in_file_refuses_an_ambiguous_match(project):
    (project / "tmp" / "dup.txt").write_text("x\nx\n", encoding="utf-8")
    out = run_request(project, req(action="replace_in_file", path="tmp/dup.txt",
                                   old="x", new="y"))
    assert out["ok"] is False
    assert "matches 2 times" in out["error"]["message"]
    assert (project / "tmp" / "dup.txt").read_text() == "x\nx\n"


def test_replace_all_handles_repeats(project):
    (project / "tmp" / "dup.txt").write_text("x\nx\n", encoding="utf-8")
    out = run_request(project, req(action="replace_in_file", path="tmp/dup.txt",
                                   old="x", new="y", replace_all=True))
    assert out["ok"] is True
    assert out["data"]["replacements"] == 2
    assert (project / "tmp" / "dup.txt").read_text() == "y\ny\n"


def test_replace_in_file_reports_a_missing_match(project):
    out = run_request(project, req(action="replace_in_file", path="tmp/example.txt",
                                   old="absent", new="x"))
    assert out["ok"] is False
    assert "not found" in out["error"]["message"]


def test_replace_in_file_is_project_confined():
    out = call(req(action="replace_in_file", path="/etc/hosts", old="a", new="b"))
    assert out["ok"] is False
    assert "outside the project root" in out["error"]["message"]


# ------------------------------------------------------------------- search


def test_search_finds_matches(project):
    out = run_request(project, req(action="search", pattern="wor.d", path="tmp"))
    assert out["ok"] is True
    assert out["data"]["match_count"] == 1
    assert out["data"]["matches"][0]["line"] == 2


def test_search_caps_results(project):
    (project / "tmp" / "many.txt").write_text("hit\n" * 50, encoding="utf-8")
    out = run_request(project, req(action="search", pattern="hit", path="tmp",
                                   max_results=5))
    assert out["ok"] is True
    assert out["data"]["match_count"] == 5
    assert out["data"]["truncated"] is True


def test_search_by_name_finds_files_without_reading_them(project):
    """Verified live 2026-07-27: ChatGPT reached for search to list files by
    name and invented "type": "path". Content-only search read the whole tree
    for zero matches."""
    (project / "tmp" / "David-Anna-2026-07-20-json.txt").write_text("x\n", encoding="utf-8")
    (project / "tmp" / "David-Agnes-2026-07-01-json.txt").write_text("x\n", encoding="utf-8")
    out = run_request(project, req(action="search", pattern=r"David-Anna-.*\.txt",
                                   path="tmp", match="name"))
    assert out["ok"] is True
    assert out["data"]["match_count"] == 1
    assert out["data"]["files_scanned"] == 0, "name mode must not read contents"
    assert out["data"]["matches"][0]["kind"] == "name"


def test_search_rejects_an_unknown_match_mode(project):
    out = run_request(project, req(action="search", pattern="x", match="path"))
    assert out["ok"] is False
    assert "match must be" in out["error"]["message"]


def test_unknown_field_is_refused_with_the_accepted_list(project):
    """Silently ignoring an unknown key makes the assistant think it asked for
    something it did not. Fail loudly and say what is accepted."""
    out = run_request(project, req(action="search", pattern="x", type="path"))
    assert out["ok"] is False
    message = out["error"]["message"]
    assert "unknown field for action search: type" in message
    assert "match" in message, "the error must name the field it should have used"


def test_unknown_action_lists_the_real_ones(project):
    out = run_request(project, req(action="grep", pattern="x"))
    assert out["ok"] is False
    assert "replace_in_file" in out["error"]["message"]


def test_search_rejects_a_bad_pattern(project):
    out = run_request(project, req(action="search", pattern="([unclosed"))
    assert out["ok"] is False
    assert "regular expression" in out["error"]["message"]


def test_search_skips_the_audit_directory(project):
    """.bridge holds task and account data; it must never turn up in results."""
    noisy = project / ".bridge" / "sessions" / "old"
    noisy.mkdir(parents=True)
    (noisy / "leak.txt").write_text("needle\n", encoding="utf-8")
    out = run_request(project, req(action="search", pattern="needle"))
    assert out["ok"] is True
    # request.json sits in the root during tests and contains the pattern, so
    # assert the actual invariant rather than a zero count.
    assert not any(
        match["path"].startswith(".bridge") for match in out["data"]["matches"]
    )


# ------------------------------------------------- session dir, chat, prune


def test_session_dir_override_keeps_one_directory_per_job(project):
    session = project / ".bridge" / "sessions" / "job-1"
    out = run_request(project, req(action="ping"),
                      extra=["--session-dir", str(session)])
    assert out["ok"] is True
    assert (session / "request.json").is_file()
    assert (session / "result.json").is_file()


def test_chat_result_is_written_and_bounded(project):
    session = project / ".bridge" / "sessions" / "job-2"
    session.mkdir(parents=True)
    chat = session / "chat-result.json"
    out = run_request(
        project,
        req(action="exec", argv=["/usr/bin/seq", "1", "20000"],
            max_capture_chars=150_000),
        extra=["--session-dir", str(session),
               "--chat-result-file", str(chat),
               "--max-chat-chars", "4000"],
    )
    assert out["ok"] is True
    payload = json.loads(chat.read_text(encoding="utf-8"))
    assert payload["_bridge_transport"]["chat_truncated"] is True
    assert len(chat.read_text(encoding="utf-8")) < 4000
    # The full copy is still complete on disk.
    assert len(json.dumps(out["data"]["stdout"])) > 50_000


def test_chat_result_is_compact_so_prosemirror_cannot_corrupt_it(project):
    """Verified live 2026-07-27 against ChatGPT.

    result.json is pretty-printed for human reading. Pretty-printed JSON does
    NOT survive the composer: ProseMirror converts each run of indentation
    spaces into U+00A0, and the receiver's JSON.parse dies with
    "Unrecognized token ' '". The chat copy must have no consecutive spaces.
    """
    session = project / ".bridge" / "sessions" / "job-compact"
    session.mkdir(parents=True)
    chat = session / "chat-result.json"
    run_request(project, req(action="ping"),
                extra=["--session-dir", str(session),
                       "--chat-result-file", str(chat)])

    chat_text = chat.read_text(encoding="utf-8")
    full_text = (session / "result.json").read_text(encoding="utf-8")

    assert "  " in full_text, "result.json should stay readable on disk"
    assert "  " not in chat_text, "chat copy must not contain consecutive spaces"
    assert "\n" not in chat_text.strip(), "chat copy must be a single line"
    assert json.loads(chat_text)["ok"] is True


def test_large_search_keeps_a_usable_prefix_of_matches(project):
    """200 matches is ~57 KB. Trim the list; never delete it outright."""
    (project / "tmp" / "many.txt").write_text(
        "a line that mentions needle here\n" * 400, encoding="utf-8"
    )
    session = project / ".bridge" / "sessions" / "job-3"
    session.mkdir(parents=True)
    chat = session / "chat-result.json"
    out = run_request(
        project,
        req(action="search", pattern="needle", path="tmp", max_results=400),
        extra=["--session-dir", str(session),
               "--chat-result-file", str(chat),
               "--max-chat-chars", "6000"],
    )
    assert out["ok"] is True
    assert out["data"]["match_count"] == 400

    payload = json.loads(chat.read_text(encoding="utf-8"))
    matches = payload["data"]["matches"]
    assert isinstance(matches, list), "matches must survive as a list"
    assert 0 < len(matches) < 400
    assert payload["data"]["matches_truncated"]["total"] == 400
    assert matches[0]["line"] == 1
    assert len(chat.read_text(encoding="utf-8")) < 6500


def test_prune_removes_old_sessions_only(project):
    import os
    import time

    base = project / ".bridge" / "sessions"
    old = base / "old"
    fresh = base / "fresh"
    old.mkdir(parents=True)
    fresh.mkdir(parents=True)
    ancient = time.time() - (60 * 86_400)
    os.utime(old, (ancient, ancient))

    completed = subprocess.run(
        [sys.executable, str(RUNNER), "--project-root", str(project),
         "--prune-days", "14"],
        stdout=subprocess.PIPE, check=False,
    )
    summary = json.loads(completed.stdout.decode())
    assert summary["removed"] == 1
    assert not old.exists()
    assert fresh.exists()


# -------------------------------------------------------------------- brief


@pytest.mark.parametrize("profile", ["bryggan", "messenger", "free"])
def test_every_profile_brief_survives_a_nonsense_root(profile, tmp_path):
    """A brief must never crash - it runs exactly when things are going badly."""
    completed = subprocess.run(
        [sys.executable, str(PROFILES / profile / "brief.py"),
         "--root", str(tmp_path / "does-not-exist"), "--scope", "nothing"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    assert completed.returncode == 0, completed.stderr.decode()
    assert "Bryggan" in completed.stdout.decode("utf-8")


@pytest.mark.parametrize("profile", ["bryggan", "messenger", "free"])
def test_every_profile_brief_stays_small(profile):
    completed = subprocess.run(
        [sys.executable, str(PROFILES / profile / "brief.py"), "--json"],
        stdout=subprocess.PIPE, check=False,
    )
    payload = json.loads(completed.stdout.decode("utf-8"))
    assert payload["bytes"] < 14_000


@pytest.mark.parametrize("profile", ["bryggan", "messenger", "free"])
def test_every_profile_has_a_handshake_with_the_shared_protocol(profile):
    template = (PROFILES / profile / "handshake.md").read_text(encoding="utf-8")
    for placeholder in ("{{PROTOCOL}}", "{{BRIEF}}", "{{PROJECT_ROOT}}"):
        assert placeholder in template, "%s missing %s" % (profile, placeholder)
    assert (PROFILES / "_protocol.md").is_file()


def config(*args):
    completed = subprocess.run(
        [sys.executable, str(CONFIG)] + list(args),
        stdout=subprocess.PIPE, check=False,
    )
    return completed.stdout.decode("utf-8")


PROVIDER_IDS = ["chatgpt", "claude", "gemini", "grok", "deepseek",
                "qwen", "mistral", "kimi", "meta"]


@pytest.mark.parametrize("provider_id", PROVIDER_IDS)
def test_every_provider_resolves_to_fourteen_fields(provider_id):
    """AppleScript indexes these positionally; a short record errors at startup."""
    fields = config("provider", provider_id).split("|~|")
    assert len(fields) == 14, fields
    assert fields[0] == provider_id
    assert fields[2], "domain missing"
    assert fields[6], "input selector missing"
    assert fields[8], "assistant selector missing"
    assert fields[11] in ("button", "enter")


# Driven end to end in Bryggan: prompt sent, BRIDGE block read back out of a
# pre>code element, job executed, BRIDGE_RESULT posted back and parsed intact.
VERIFIED_PROVIDERS = {"chatgpt", "gemini", "meta"}


def test_only_actually_tested_providers_claim_to_be_verified():
    """Selectors came from Council, which reads answers as TEXT. Bryggan reads
    pre>code blocks, which is a different thing - so verified must mean somebody
    watched a real round trip, not that a selector exists."""
    for provider_id in PROVIDER_IDS:
        verified = config("provider", provider_id).split("|~|")[13]
        expected = "1" if provider_id in VERIFIED_PROVIDERS else "0"
        assert verified == expected, provider_id


@pytest.mark.parametrize("provider_id", sorted(VERIFIED_PROVIDERS))
def test_verified_providers_carry_a_note_about_what_was_tested(provider_id):
    import json as _json
    entry = _json.load(
        (Path(__file__).with_name("config.json")).open(encoding="utf-8")
    )["providers"][provider_id]
    assert entry.get("verified") is True
    assert "erified live" in str(entry.get("_note", "")), provider_id


def test_kimi_uses_enter_because_it_has_no_send_button():
    fields = config("provider", "kimi").split("|~|")
    assert fields[11] == "enter"
    assert fields[7] == "", "kimi has no send button in Council either"


def test_active_provider_defaults_to_chatgpt():
    assert config("provider").split("|~|")[0] == "chatgpt"


def test_broken_config_is_loud():
    """A dropped comma used to yield an empty target list and a menu-less
    bootstrap. Verified on a real hand edit 2026-07-27."""
    import shutil, tempfile
    source = Path(__file__).with_name("config.json")
    with tempfile.TemporaryDirectory() as tmp:
        backup = Path(tmp) / "config.json"
        shutil.copy(source, backup)
        try:
            source.write_text(
                source.read_text(encoding="utf-8").replace(
                    '"retention_days": 21,', '"retention_days" 21,', 1),
                encoding="utf-8")
            out = config("list-targets")
            assert out.startswith("CONFIG_ERROR")
            assert "rad" in out
        finally:
            shutil.copy(backup, source)


def test_applescript_stays_utf8():
    """Script Editor re-saves .applescript as MacRoman.

    It has already happened once: the file came back as MacRoman, git treated it
    as binary and showed 'Binary files differ' instead of a diff, and every
    Swedish character plus the continuation glyph broke. Fail loudly rather than
    discover it in a diff three weeks later. Fix with:
      python3 -c "p='Bryggan.applescript';import io;\
        open(p,'w',encoding='utf-8').write(open(p,'rb').read().decode('mac_roman'))"
    """
    source = Path(__file__).with_name("Bryggan.applescript")
    raw = source.read_bytes()

    # A BOM is what makes Script Editor read it as UTF-8. Without one it guesses,
    # guesses MacRoman, and every continuation glyph becomes two characters:
    # "message \u00ac" reads as "message \u00c2\u00ac", and compiling fails with
    # "Forvantade uttryck men hittade okand token". osacompile always got it
    # right, which is why the command line looked fine while opening the file
    # did not. Verified 2026-07-27.
    assert raw[:3] == b"\xef\xbb\xbf", (
        "Bryggan.applescript has lost its UTF-8 BOM; Script Editor will misread "
        "it as MacRoman and refuse to compile"
    )

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AssertionError(
            "Bryggan.applescript is not UTF-8 (Script Editor re-saved it as "
            "MacRoman?): %s" % exc
        )
    assert "\u00ac" in text, "the AppleScript continuation glyph is missing"
    assert "\u00e4" in text or "\u00f6" in text, "Swedish characters are mangled"


def test_applescript_compiles():
    """osacompile is the only real syntax check; skip where unavailable."""
    import shutil as _shutil
    if not _shutil.which("osacompile"):
        pytest.skip("osacompile not available")
    import tempfile as _tf
    source = Path(__file__).with_name("Bryggan.applescript")
    with _tf.TemporaryDirectory() as tmp:
        done = subprocess.run(
            ["osacompile", "-o", str(Path(tmp) / "b.scpt"), str(source)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False,
        )
        assert done.returncode == 0, done.stdout.decode()


def test_log_rotation_trims_and_keeps_the_tail(tmp_path):
    """Retention only pruned .bridge/sessions; the logs grew without limit."""
    root = tmp_path / "audit"
    (root / ".bridge").mkdir(parents=True)
    log = root / ".bridge" / "controller.log"
    log.write_text("\n".join("line %d padding padding" % i for i in range(80_000)),
                   encoding="utf-8")
    before = log.stat().st_size
    done = subprocess.run(
        [sys.executable, str(RUNNER), "--audit-root", str(root), "--prune-days", "21"],
        stdout=subprocess.PIPE, check=False,
    )
    summary = json.loads(done.stdout.decode())
    assert "controller.log" in summary["rotated"]
    assert log.stat().st_size < before
    text = log.read_text(encoding="utf-8")
    assert text.startswith("--- trimmed ")
    assert "line 79999" in text, "the most recent lines must survive"


def test_small_logs_are_left_alone(tmp_path):
    root = tmp_path / "audit"
    (root / ".bridge").mkdir(parents=True)
    log = root / ".bridge" / "bridge.log"
    log.write_text("short\n", encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(RUNNER), "--audit-root", str(root), "--prune-days", "21"],
        stdout=subprocess.PIPE, check=False,
    )
    assert json.loads(done.stdout.decode())["rotated"] == []
    assert log.read_text(encoding="utf-8") == "short\n"


def test_bootstrap_tells_the_model_it_can_shut_bryggan_down():
    """The model can only offer what the first prompt told it about."""
    boot = (Path(__file__).parent / "profiles" / "_bootstrap.md").read_text(encoding="utf-8")
    assert '"action":"shutdown"' in boot
    for phrase in ("stäng bryggan", "avsluta bryggan"):
        assert phrase in boot.lower(), phrase
    assert "Safari-fliken lämnas orörd" in boot


def test_protocol_lists_shutdown_as_an_action():
    protocol = (Path(__file__).parent / "profiles" / "_protocol.md").read_text(encoding="utf-8")
    assert "shutdown" in protocol


def test_shutdown_is_a_controller_action_not_a_runner_one(project):
    """It ends the session rather than doing work in a project, so the runner
    must refuse it - and say clearly that the controller should have caught it."""
    out = run_request(project, req(action="shutdown"))
    assert out["ok"] is False
    assert "controller" in out["error"]["message"]


def test_config_lists_targets():
    rows = [r for r in config("list-targets").split("|~~|") if r]
    assert len(rows) >= 3
    ids = [r.split("|~|")[0] for r in rows]
    assert {"bryggan", "messenger", "free"} <= set(ids)


@pytest.mark.parametrize("target_id", ["bryggan", "messenger", "free"])
def test_every_target_resolves_to_nine_fields(target_id):
    """AppleScript indexes these positionally; a short record is a crash."""
    fields = config("target", target_id).split("|~|")
    assert len(fields) == 9, fields
    assert fields[0] == target_id
    assert Path(fields[3]).is_file(), "handshake missing: %s" % fields[3]


@pytest.mark.parametrize("bad", ["/", "/Users", "/Volumes", "/System",
                                 str(Path.home() / "Library")])
def test_config_refuses_broad_roots(bad):
    assert config("check-root", bad).startswith("REFUSED")


def test_home_is_allowed_on_purpose():
    """David asked for the home folder to be usable as a project root.

    It is a wide grant - everything under ~ becomes reachable, including
    ~/Library, Messages, keys and browser profiles - so it is asserted here
    rather than left to look like an oversight if someone reads the guard list.
    """
    assert config("check-root", str(Path.home())) == "OK"


def test_config_accepts_a_real_project():
    verdict = config("check-root", str(Path(__file__).parent))
    assert verdict == "OK"


def test_runner_refuses_a_broad_root(tmp_path):
    request = tmp_path / "r.json"
    request.write_text(json.dumps(req(action="ping")), encoding="utf-8")
    completed = subprocess.run(
        [sys.executable, str(RUNNER), "--project-root", "/Users",
         "--request-file", str(request)],
        stdout=subprocess.PIPE, check=False,
    )
    payload = json.loads(completed.stdout.decode("utf-8"))
    assert payload["ok"] is False
    assert "too broad" in payload["error"]["message"]


def test_runner_accepts_an_unmarked_project(tmp_path):
    """messenger-skill has no AGENTS.md/README.md; that must be fine now."""
    root = tmp_path / "plain" / "project"
    root.mkdir(parents=True)
    (root / "note.txt").write_text("hi\n", encoding="utf-8")
    out = run_request(root, req(action="list_dir", path="."))
    assert out["ok"] is True


def test_audit_root_keeps_the_target_folder_clean(tmp_path):
    target = tmp_path / "target" / "proj"
    target.mkdir(parents=True)
    (target / "f.txt").write_text("x\n", encoding="utf-8")
    audit = tmp_path / "bryggan" / "home"
    audit.mkdir(parents=True)

    request = target / "r.json"
    result = target / "res.json"
    request.write_text(json.dumps(req(action="ping")), encoding="utf-8")
    subprocess.run(
        [sys.executable, str(RUNNER), "--project-root", str(target),
         "--audit-root", str(audit), "--request-file", str(request),
         "--result-file", str(result)],
        stdout=subprocess.DEVNULL, check=False,
    )
    assert (audit / ".bridge" / "bridge.log").is_file()
    assert not (target / ".bridge").exists()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
