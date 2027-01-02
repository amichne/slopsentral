"""Skill route hook: the first governed action of a session names its skill, and only once.

Each plugin here is a small tree with the manifest of one host, so the cases do not depend on the
skills of this repository. The payloads are literal, with the fields that the page of each host
documents; only `/work/app`, where they work, becomes a repository beside the plugin. The last test
runs the published skills through the same code.
"""

from __future__ import annotations

import errno
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from importlib.machinery import SourceFileLoader
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from .decoded import table, tables

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "source/hooks/skill-route.py"
_loader = SourceFileLoader("skill_route", str(SCRIPT))
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
assert _spec is not None
hook: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules[_loader.name] = hook
_loader.exec_module(hook)
Passed = hook.Passed
STATE = f"slopsentral-skill-route-{os.geteuid()}"

MODULES = ("skill-route.py", "tool_call.py", "xchg_governs.py", "xchg_jsonvalue.py")
MANIFESTS = {
    "claude": ".claude-plugin/plugin.json",
    "codex": ".codex-plugin/plugin.json",
    "copilot": "plugin.json",
    "pi": "xchg/plugin.json",
}
# https://code.claude.com/docs/en/hooks#pretooluse-input
CLAUDE_SHELL: dict[str, object] = {
    "session_id": "abc123",
    "prompt_id": "550e8400-e29b-41d4-a716-446655440000",
    "transcript_path": "/home/user/.claude/projects/p/transcript.jsonl",
    "cwd": "/work/app",
    "permission_mode": "default",
    "hook_event_name": "PreToolUse",
    "tool_name": "Bash",
    "tool_input": {"command": "git push -u origin topic", "description": "Push the branch"},
    "tool_use_id": "toolu_01ABC123",
}
CLAUDE_EDIT: dict[str, object] = {
    **CLAUDE_SHELL,
    "tool_name": "Edit",
    "tool_input": {
        "file_path": "/work/app/tests/test_slug.py",
        "old_string": "a",
        "new_string": "b",
        "replace_all": False,
    },
}
CLAUDE_WRITE: dict[str, object] = {
    **CLAUDE_SHELL,
    "tool_name": "Write",
    "tool_input": {"file_path": "/work/app/tests/test_slug.py", "content": "x = 1\n"},
}
CLAUDE_NOTEBOOK: dict[str, object] = {
    **CLAUDE_SHELL,
    "tool_name": "NotebookEdit",
    "tool_input": {
        "notebook_path": "/work/app/analysis/report.ipynb",
        "cell_id": "cell-1",
        "new_source": "x = 1",
        "cell_type": "code",
        "edit_mode": "replace",
    },
}
# https://learn.chatgpt.com/docs/hooks, sections "Common input fields" and "PreToolUse"
CODEX_SHELL: dict[str, object] = {
    "session_id": "abc123",
    "transcript_path": None,
    "cwd": "/work/app",
    "hook_event_name": "PreToolUse",
    "model": "gpt-5",
    "permission_mode": "default",
    "turn_id": "turn-1",
    "tool_name": "Bash",
    "tool_use_id": "call_1",
    "tool_input": {"command": "git push -u origin topic"},
}
CODEX_EDIT: dict[str, object] = {
    **CODEX_SHELL,
    "tool_name": "apply_patch",
    "tool_input": {
        "command": "*** Begin Patch\n*** Update File: README.md\n@@\n-a\n+b\n"
        "*** Add File: tests/test_slug.py\n+x = 1\n*** End Patch\n"
    },
}
# https://docs.github.com/en/copilot/reference/hooks-reference#pretooluse--pretooluse
COPILOT_SHELL: dict[str, object] = {
    "hook_event_name": "PreToolUse",
    "session_id": "abc123",
    "timestamp": "2026-12-31T00:00:00.000Z",
    "cwd": "/work/app",
    "tool_name": "Bash",
    "tool_input": {"command": "git push -u origin topic"},
}
COPILOT_EDIT: dict[str, object] = {
    **COPILOT_SHELL,
    "tool_name": "Write",
    "tool_input": {"path": "/work/app/tests/test_slug.py", "file_text": "x = 1\n"},
}
# The extension that xchg puts in a Pi package gives a hook the fields of Claude Code:
# https://github.com/amichne/xchg, `docs/evaluation.md`, section "Events of Pi".
PI_SHELL: dict[str, object] = {
    "session_id": "abc123",
    "transcript_path": "",
    "cwd": "/work/app",
    "hook_event_name": "PreToolUse",
    "tool_name": "Bash",
    "tool_input": {"command": "git push -u origin topic", "timeout": 60000},
    "tool_use_id": "call_1",
}
PI_EDIT: dict[str, object] = {
    **PI_SHELL,
    "tool_name": "Edit",
    "tool_input": {
        "file_path": "/work/app/tests/test_slug.py",
        "old_string": "a",
        "new_string": "b",
    },
}
# The name of each skill of `plugin`, with what it governs.
SKILLS = {
    "publish": ("COMMAND", r"\bgit\s+push\b", "git push"),
    "tests": ("EDIT", r"(^|/)test_[^/]*\.py$", "test_a.py"),
    "typing": ("EDIT", r"\.py$", "a.py"),
    "notebooks": ("EDIT", r"\.ipynb$", "a.ipynb"),
}


def facts(action: str, pattern: str, example: str) -> dict[str, object]:
    return {
        "type": "SKILL_FACTS",
        "schemaVersion": 1,
        "invocation": "IMPLICIT",
        "governs": [{"action": action, "pattern": pattern, "example": example}],
    }


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(json.dumps(value))


def make_plugin(root: Path, host: str = "claude") -> Path:
    """A plugin as a projection writes it: one manifest, the hook files, and the skills.

    The repository `app` beside it is where the payloads work.
    """
    (root.parent / "app/.git").mkdir(parents=True)
    write_json(root / MANIFESTS[host], {"plugin" if host == "pi" else "name": "kit"})
    for name, governed in SKILLS.items():
        write_json(root / "skills" / name / "skill.json", facts(*governed))
    (root / "skills/plain").mkdir()
    (root / "hooks").mkdir()
    for name in MODULES:
        _ = shutil.copyfile(SCRIPT.parent / name, root / "hooks" / name)
    return root


@pytest.fixture
def plugin(tmp_path: Path) -> Path:
    return make_plugin(tmp_path / "plugin")


@pytest.fixture
def state(tmp_path: Path) -> Path:
    return tmp_path / STATE


def sent(event: dict[str, object], plugin: Path) -> bytes:
    """The event as a host sends it, from the repository beside the plugin."""
    return json.dumps(event).replace("/work/app", str(plugin.with_name("app"))).encode()


def routed(event: dict[str, object], plugin: Path, state: Path) -> object:
    """The skills that the hook names, or why the call passes."""
    outcome = hook.route(sent(event, plugin), plugin, state)
    return outcome.skills if isinstance(outcome, hook.Denied) else outcome


def environment(temporary: Path, runtime: str = "") -> dict[str, str]:
    """An empty `PYTHONUNBUFFERED` gives the default of Python: a failed write shows at exit."""
    own = {"TMPDIR": str(temporary), "PYTHONSAFEPATH": "1", "PYTHONUNBUFFERED": ""}
    return {**os.environ, **own, "XDG_RUNTIME_DIR": runtime}


def start(plugin: Path, temporary: Path) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        (sys.executable, str(plugin / "hooks/skill-route.py")),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=environment(temporary),
    )


def run(event: bytes, plugin: Path, temporary: Path) -> bytes:
    """Run the hook as a host does. It must exit with 0 and report nothing on stderr."""
    process = start(plugin, temporary)
    stdout, stderr = process.communicate(event, timeout=30)
    assert (process.returncode, stderr) == (0, b"")
    return stdout


# --- What each host gets ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("host", "event", "named"),
    [
        ("claude", CLAUDE_SHELL, "/kit:publish"),
        ("claude", CLAUDE_EDIT, "/kit:tests, /kit:typing"),
        ("claude", CLAUDE_WRITE, "/kit:tests, /kit:typing"),
        ("claude", CLAUDE_NOTEBOOK, "/kit:notebooks"),
        ("codex", CODEX_SHELL, "$kit:publish"),
        ("codex", CODEX_EDIT, "$kit:tests, $kit:typing"),
        ("copilot", COPILOT_SHELL, "/publish"),
        ("copilot", COPILOT_EDIT, "/tests, /typing"),
        ("pi", PI_SHELL, "/skill:publish"),
        ("pi", PI_EDIT, "/skill:tests, /skill:typing"),
    ],
)
def test_each_host_gets_one_denial_with_its_own_names(
    host: str, event: dict[str, object], named: str, tmp_path: Path
) -> None:
    plugin = make_plugin(tmp_path / "plugin", host)
    payload = sent(event, plugin)
    assert json.loads(run(payload, plugin, tmp_path)) == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"The procedure for this call is in: {named}. Read each "
            "skill in this list, then repeat the call. If you have already read them, repeat the "
            "call now. This hook names each skill once, so the repeated call passes.",
        }
    }
    assert run(payload, plugin, tmp_path) == b""
    assert run(payload, plugin, tmp_path) == b""


def test_the_hook_writes_only_its_records(plugin: Path, tmp_path: Path) -> None:
    before = {path: path.read_bytes() for path in plugin.rglob("*") if path.is_file()}
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    _ = run(sent(CLAUDE_EDIT, plugin), plugin, temporary)
    assert {path: path.read_bytes() for path in plugin.rglob("*") if path.is_file()} == before
    (directory,) = temporary.iterdir()
    assert directory.name == STATE
    records = sorted(directory.iterdir())
    # sha256 of `abc123`; the identifier itself is not on disk.
    session = "6ca13d52ca70c883e0f0bb101e425a89e8624de51db2d2392593af6a84118090"
    assert [path.name for path in records] == [f"{session}-main-tests", f"{session}-main-typing"]
    assert [path.read_bytes() for path in records] == [b"", b""]


# --- Once for each session, agent, and skill -----------------------------------------------------


def test_a_skill_is_named_once_in_a_session(plugin: Path, state: Path) -> None:
    source = {**CLAUDE_EDIT, "tool_input": {"file_path": "/work/app/src/report.py"}}
    assert routed(source, plugin, state) == ("typing",)
    # This edit matches two skills, and the session already has the record of one.
    assert routed(CLAUDE_EDIT, plugin, state) == ("tests",)
    assert routed(CLAUDE_EDIT, plugin, state) is Passed.ALREADY_NAMED
    assert routed(source, plugin, state) is Passed.ALREADY_NAMED
    assert routed(CLAUDE_SHELL, plugin, state) == ("publish",)


def test_each_session_and_each_agent_has_its_own_records(plugin: Path, state: Path) -> None:
    other = {**CLAUDE_SHELL, "session_id": "def456"}
    child = {**CLAUDE_SHELL, "agent_id": "agent-1"}
    sibling = {**CLAUDE_SHELL, "agent_id": "agent-2"}
    for event in (CLAUDE_SHELL, other, child, sibling):
        assert routed(event, plugin, state) == ("publish",)
    for event in (CLAUDE_SHELL, other, child, sibling):
        assert routed(event, plugin, state) is Passed.ALREADY_NAMED


def test_of_two_equal_calls_at_once_exactly_one_is_denied(tmp_path: Path) -> None:
    """Many skills match, so two processes without a lock would each create some of the records."""
    plugin = make_plugin(tmp_path / "plugin")
    names = [f"skill-{index:03}" for index in range(200)]
    for name in names:
        write_json(plugin / "skills" / name / "skill.json", facts("COMMAND", "^make$", "make"))
    for attempt in range(8):
        event = {**CLAUDE_SHELL, "session_id": str(attempt), "tool_input": {"command": "make"}}
        processes = [start(plugin, tmp_path) for _ in range(2)]
        for process in processes:
            assert process.stdin is not None
            _ = process.stdin.write(json.dumps(event).encode())
        for process in processes:
            assert process.stdin is not None
            process.stdin.close()
            process.stdin = None
        answers = [process.communicate(timeout=30)[0] for process in processes]
        denied = [answer.decode() for answer in answers if answer]
        assert len(denied) == 1, attempt
        assert [name for name in names if f"/kit:{name}" not in denied[0]] == []


# --- What is searched ----------------------------------------------------------------------------


def test_an_edit_is_searched_from_the_root_of_its_repository(
    plugin: Path, state: Path, tmp_path: Path
) -> None:
    write_json(plugin / "skills/top/skill.json", facts("EDIT", r"^top\.txt$", "top.txt"))
    repository = tmp_path / "repository"
    (repository / ".git").mkdir(parents=True)
    folder = repository / "deep/folder"
    folder.mkdir(parents=True)
    for session, cwd in (("root", repository), ("folder", folder)):
        for name, expected in (("top.txt", ("top",)), ("deep/top.txt", Passed.NO_MATCH)):
            edit = {"tool_name": "Write", "tool_input": {"file_path": str(repository / name)}}
            event: dict[str, object] = {"session_id": session, "cwd": str(cwd), **edit}
            assert routed(event, plugin, state) == expected, (cwd, name)


@pytest.mark.parametrize(
    ("header", "named"),
    [
        ("*** Add File: tests/test_slug.py", ("tests", "typing")),
        ("*** Update File: tests/test_slug.py", ("tests", "typing")),
        ("*** Delete File: tests/test_slug.py", ("tests", "typing")),
        ("*** Update File: a.txt\n*** Move to: tools/a.py", ("typing",)),
        ("*** Update File: a.txt\n*** Move to: tools/a.py \t ", ("typing",)),
        ("*** Update File: a.txt\r\n*** Move to: tools/a.py\r", ("typing",)),
        ("*** Update File: tools/a.py  ", ("typing",)),
        ("*** Update File: tools/a.py\r", ("typing",)),
        ("*** Update File: tools/a.py\n*** Move to: a.txt", ("typing",)),
        ("*** Update File: a.txt\n*** Move to: b.txt", Passed.NO_MATCH),
    ],
)
def test_every_header_of_a_patch_names_an_edited_file(
    header: str, named: object, plugin: Path, state: Path
) -> None:
    patch = f"*** Begin Patch\n{header}\n*** End Patch\n"
    event = {**CODEX_EDIT, "tool_input": {"command": patch}}
    assert routed(event, plugin, state) == named


def test_an_edit_in_another_repository_is_searched_from_the_root_of_that_one(
    plugin: Path, state: Path, tmp_path: Path
) -> None:
    """The name of its directory, or the way to it from the working directory, says nothing."""
    write_json(plugin / "skills/top/skill.json", facts("EDIT", r"^top\.txt$", "top.txt"))
    write_json(plugin / "skills/tool/skill.json", facts("EDIT", "(^|/)tools/", "tools/a"))
    other = tmp_path / "tools"
    (other / ".git").mkdir(parents=True)

    def edit(name: str) -> dict[str, object]:
        return {**CLAUDE_EDIT, "tool_input": {"file_path": str(other / name)}}

    assert routed(edit("setup.txt"), plugin, state) is Passed.NO_MATCH
    assert routed(edit("top.txt"), plugin, state) == ("top",)
    assert routed(edit("tools/setup.txt"), plugin, state) == ("tool",)


def test_an_edit_outside_every_repository_is_not_searched(
    plugin: Path, state: Path, tmp_path: Path
) -> None:
    loose = tmp_path / "loose/report.py"
    event = {**CLAUDE_EDIT, "tool_input": {"file_path": str(loose)}}
    assert routed(event, plugin, state) is Passed.NO_REPOSITORY

    def patch(*names: str) -> dict[str, object]:
        text = "".join(f"*** Update File: {name}\n" for name in names)
        return {**CODEX_EDIT, "tool_input": {"command": text}}

    assert routed(patch(str(loose), "notes.txt"), plugin, state) is Passed.NO_MATCH
    assert routed(patch(str(loose), "src/report.py"), plugin, state) == ("typing",)


def test_a_link_to_a_directory_of_a_repository_is_not_followed(
    plugin: Path, state: Path, tmp_path: Path
) -> None:
    """The guard reads the attributes of the path as written too."""
    (tmp_path / "app/src").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "app/src")
    event = {**CLAUDE_EDIT, "tool_input": {"file_path": str(tmp_path / "link/report.py")}}
    assert routed(event, plugin, state) is Passed.NO_REPOSITORY


def test_a_directory_that_the_hook_cannot_search_has_its_own_outcome(
    plugin: Path, state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Root can search every directory, so the refusal of the system is given here."""
    exists = Path.exists

    def refused(path: Path) -> bool:
        if "locked" in path.parts:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))
        return exists(path)

    monkeypatch.setattr(Path, "exists", refused)
    locked = {**CODEX_EDIT, "cwd": "/work/app/locked/deep"}
    assert routed(locked, plugin, state) is Passed.REPOSITORY_UNREADABLE
    # A file that the hook can place still names its skill.
    patch = "*** Update File: a.py\n*** Update File: /work/app/src/a.py\n"
    both = {**locked, "tool_input": {"command": patch}}
    assert routed(both, plugin, state) == ("typing",)


def test_each_line_of_a_command_is_searched_on_its_own(plugin: Path, state: Path) -> None:
    write_json(plugin / "skills/make/skill.json", facts("COMMAND", "^make$", "make"))

    def shell(command: str) -> dict[str, object]:
        return {**CLAUDE_SHELL, "tool_input": {"command": command}}

    assert routed(shell("cd app &&\ngit\npush"), plugin, state) is Passed.NO_MATCH
    assert routed(shell("cd app\r\nmake\r\nls"), plugin, state) == ("make",)
    assert routed(shell("cd app\ngit push"), plugin, state) == ("publish",)


def test_an_edit_pattern_never_finds_a_command(plugin: Path, state: Path) -> None:
    command = {**CLAUDE_SHELL, "tool_input": {"command": "cat tests/test_slug.py"}}
    assert routed(command, plugin, state) is Passed.NO_MATCH
    edit = {**CLAUDE_EDIT, "tool_input": {"file_path": "/work/app/git push"}}
    assert routed(edit, plugin, state) is Passed.NO_MATCH


# --- Each outcome that lets the call pass --------------------------------------------------------


def _as_is(_plugin: Path, _state: Path) -> None:
    return


def _spend_the_records(plugin: Path, state: Path) -> None:
    assert routed(CLAUDE_SHELL, plugin, state) == ("publish",)


def _without_a_manifest(plugin: Path, _state: Path) -> None:
    (plugin / MANIFESTS["claude"]).unlink()


def _with_two_manifests(plugin: Path, _state: Path) -> None:
    write_json(plugin / MANIFESTS["codex"], {"name": "kit"})


def _with_a_nameless_manifest(plugin: Path, _state: Path) -> None:
    write_json(plugin / MANIFESTS["claude"], {"name": ""})


def _state_is_a_file(_plugin: Path, state: Path) -> None:
    _ = state.write_text("")


def _others_can_write_the_state(_plugin: Path, state: Path) -> None:
    state.mkdir()
    state.chmod(0o777)


def _state_is_a_link(_plugin: Path, state: Path) -> None:
    (behind := state.with_name("behind")).mkdir(mode=0o700)
    state.symlink_to(behind)


def _facts_of(value: object) -> Callable[[Path, Path], None]:
    def change(plugin: Path, _state: Path) -> None:
        write_json(plugin / "skills/typing/skill.json", value)

    return change


def _facts_are_a_directory(plugin: Path, _state: Path) -> None:
    (plugin / "skills/plain/skill.json").mkdir()


def _changed(**fields: object) -> bytes:
    return json.dumps({**CLAUDE_SHELL, **fields}).encode()


def _edited(path: str) -> bytes:
    return _changed(tool_name="Edit", tool_input={"file_path": path})


def _without(field: str) -> bytes:
    return json.dumps({key: value for key, value in CLAUDE_SHELL.items() if key != field}).encode()


SHELL: bytes = json.dumps(CLAUDE_SHELL).encode()
VALID: dict[str, object] = facts("EDIT", "a", "a")
type Case = tuple[str, bytes, Callable[[Path, Path], None]]
PASSING: list[Case] = [
    ("EVENT_MALFORMED", b"", _as_is),
    ("EVENT_MALFORMED", b"not json", _as_is),
    ("EVENT_MALFORMED", b"\xff", _as_is),
    ("EVENT_MALFORMED", b'["an array"]', _as_is),
    ("EVENT_MALFORMED", b"[" * 200_000, _as_is),
    ("NO_SESSION", _without("session_id"), _as_is),
    ("NO_SESSION", _changed(session_id=" "), _as_is),
    ("NO_SESSION", _changed(session_id=7), _as_is),
    ("OTHER_TOOL", _without("tool_name"), _as_is),
    ("OTHER_TOOL", _changed(tool_name="Read"), _as_is),
    ("OTHER_TOOL", _changed(tool_name=["Bash"]), _as_is),
    ("OTHER_TOOL", _changed(tool_input="git push"), _as_is),
    ("OTHER_TOOL", _changed(tool_input={"command": ["git", "push"]}), _as_is),
    ("FACTS_UNREADABLE", SHELL, _facts_of([])),
    ("FACTS_UNREADABLE", SHELL, _facts_of({**VALID, "schemaVersion": 2})),
    ("FACTS_UNREADABLE", SHELL, _facts_of({**VALID, "extra": 1})),
    ("FACTS_UNREADABLE", SHELL, _facts_of(facts("EDIT", "(?=a)", "a"))),
    ("FACTS_UNREADABLE", SHELL, _facts_are_a_directory),
    ("NO_MATCH", _changed(tool_input={"command": "ls"}), _as_is),
    ("UNPROVEN", _changed(tool_input={"command": "x" * 20_000}), _as_is),
    ("UNPROVEN", _changed(tool_name="Edit", tool_input={}), _as_is),
    ("NO_REPOSITORY", _edited("/a.py"), _as_is),
    ("REPOSITORY_UNREADABLE", _edited(f"/{'x' * 300}/a.py"), _as_is),
    ("HOST_UNKNOWN", SHELL, _without_a_manifest),
    ("HOST_UNKNOWN", SHELL, _with_two_manifests),
    ("HOST_UNKNOWN", SHELL, _with_a_nameless_manifest),
    ("ALREADY_NAMED", SHELL, _spend_the_records),
    ("STATE_UNAVAILABLE", SHELL, _state_is_a_file),
    ("STATE_UNAVAILABLE", SHELL, _others_can_write_the_state),
    ("STATE_UNAVAILABLE", SHELL, _state_is_a_link),
]


@pytest.mark.parametrize(
    ("expected", "event", "arrange"),
    PASSING,
    ids=[f"{name}-{index}" for index, (name, _, _) in enumerate(PASSING)],
)
def test_a_call_passes_without_a_record(
    expected: str,
    event: bytes,
    arrange: Callable[[Path, Path], None],
    plugin: Path,
    tmp_path: Path,
) -> None:
    state = tmp_path / STATE
    arrange(plugin, state)
    before = sorted(state.iterdir()) if state.is_dir() else []
    assert hook.route(event, plugin, state) is Passed(expected)
    assert run(event, plugin, tmp_path) == b""
    assert (sorted(state.iterdir()) if state.is_dir() else []) == before


def test_every_passing_outcome_has_a_case() -> None:
    # No event gives these. Each has its own test below.
    elsewhere = {"FAILED", "NO_TEMPORARY_DIRECTORY"}
    assert {name for name, _, _ in PASSING} | elsewhere == set(Passed)


def _standard_input(monkeypatch: pytest.MonkeyPatch, event: bytes) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(event)))


def test_an_unexpected_error_lets_the_call_pass(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Copilot denies a call when the process of the hook fails."""

    calls: list[object] = []

    def defect(*arguments: object) -> None:
        calls.append(arguments[0])
        raise RuntimeError

    monkeypatch.setattr(hook, "route", defect)
    _standard_input(monkeypatch, SHELL)
    assert hook.run() is Passed.FAILED
    _standard_input(monkeypatch, SHELL)
    assert hook.main() == 0
    assert calls == [SHELL, SHELL]
    assert capfd.readouterr() == ("", "")


def test_an_interrupt_is_not_an_outcome(monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupted(*_arguments: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(hook, "route", interrupted)
    _standard_input(monkeypatch, SHELL)
    with pytest.raises(KeyboardInterrupt):
        _ = hook.run()


@pytest.mark.parametrize("name", MODULES[1:])
@pytest.mark.parametrize("content", [None, "not Python"], ids=["missing", "broken"])
def test_a_module_that_cannot_be_imported_lets_the_call_pass(
    name: str, content: str | None, plugin: Path, tmp_path: Path
) -> None:
    module = plugin / "hooks" / name
    module.unlink()
    if content is not None:
        _ = module.write_text(content)
    assert run(SHELL, plugin, tmp_path) == b""
    assert run(sent(CLAUDE_EDIT, plugin), plugin, tmp_path) == b""


def test_a_closed_standard_output_lets_the_call_pass(plugin: Path, tmp_path: Path) -> None:
    """The record of the skill exists by then, so the next call passes too."""
    answer = subprocess.run(
        ("sh", "-c", '"$@" >&-', "sh", sys.executable, plugin / "hooks/skill-route.py"),
        input=SHELL,
        capture_output=True,
        env=environment(tmp_path),
        check=False,
        timeout=30,
    )
    assert (answer.returncode, answer.stdout, answer.stderr) == (0, b"", b"")
    assert len(list((tmp_path / STATE).iterdir())) == 1
    assert run(SHELL, plugin, tmp_path) == b""


def test_a_reader_that_is_gone_lets_the_call_pass(plugin: Path, tmp_path: Path) -> None:
    process = start(plugin, tmp_path)
    assert process.stdout is not None
    process.stdout.close()
    process.stdout = None
    _, stderr = process.communicate(SHELL, timeout=30)
    assert (process.returncode, stderr) == (0, b"")
    assert run(SHELL, plugin, tmp_path) == b""


def test_a_directory_that_cannot_be_created_lets_the_call_pass(
    plugin: Path, tmp_path: Path
) -> None:
    assert routed(CLAUDE_SHELL, plugin, tmp_path / "absent/state") is Passed.STATE_UNAVAILABLE


@pytest.mark.parametrize("mode", [0o777, 0o720, 0o702])
def test_a_state_directory_that_others_can_write_is_not_used(
    mode: int, plugin: Path, state: Path
) -> None:
    """Another user could delete a record there, and the same skill would be named again."""
    state.mkdir()
    state.chmod(mode)
    assert routed(CLAUDE_SHELL, plugin, state) is Passed.STATE_UNAVAILABLE
    assert list(state.iterdir()) == []
    state.chmod(0o755)
    assert routed(CLAUDE_SHELL, plugin, state) == ("publish",)


def test_a_state_directory_of_another_user_is_not_used(
    plugin: Path, state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state.mkdir(mode=0o700)
    other = os.geteuid() + 1
    with monkeypatch.context() as patched:
        patched.setattr(os, "geteuid", lambda: other)
        assert routed(CLAUDE_SHELL, plugin, state) is Passed.STATE_UNAVAILABLE
    assert list(state.iterdir()) == []
    assert routed(CLAUDE_SHELL, plugin, state) == ("publish",)


def test_a_link_in_place_of_the_state_directory_is_not_followed(
    plugin: Path, state: Path, tmp_path: Path
) -> None:
    (behind := tmp_path / "behind").mkdir(mode=0o700)
    state.symlink_to(behind)
    assert routed(CLAUDE_SHELL, plugin, state) is Passed.STATE_UNAVAILABLE
    assert list(behind.iterdir()) == []


def test_a_state_directory_that_is_replaced_gets_no_record(
    plugin: Path, state: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The records go to the directory that was checked, whatever has its name later."""
    (behind := tmp_path / "behind").mkdir()
    marker = hook.marker

    def replacing(agent: object, skill: str) -> str:
        _ = state.rename(tmp_path / "checked")
        state.symlink_to(behind)
        return str(marker(agent, skill))

    monkeypatch.setattr(hook, "marker", replacing)
    assert routed(CLAUDE_SHELL, plugin, state) == ("publish",)
    assert list(behind.iterdir()) == []
    assert len(list((tmp_path / "checked").iterdir())) == 1


def _only_temporary_directories(monkeypatch: pytest.MonkeyPatch, *candidates: Path) -> None:
    """Python tries these, in place of `TMPDIR`, the directories of the system, and its own."""
    monkeypatch.setattr(tempfile, "tempdir", None)
    monkeypatch.setattr(
        tempfile, "_candidate_tempdir_list", lambda: [str(path) for path in candidates]
    )


def test_no_record_is_kept_in_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Python takes the working directory when it can use no temporary directory."""
    (project := tmp_path / "project").mkdir()
    monkeypatch.chdir(project)
    _only_temporary_directories(monkeypatch, tmp_path / "absent", project)
    assert hook.state_directory(os.geteuid(), {}) is Passed.STATE_UNAVAILABLE
    _only_temporary_directories(monkeypatch, tmp_path / "absent", tmp_path, project)
    assert hook.state_directory(os.geteuid(), {}) == tmp_path / STATE


def test_each_user_of_one_temporary_directory_has_a_separate_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _only_temporary_directories(monkeypatch, tmp_path)
    assert hook.state_directory(1000, {}) == tmp_path / "slopsentral-skill-route-1000"
    assert hook.state_directory(1001, {}) == tmp_path / "slopsentral-skill-route-1001"


def test_a_directory_with_the_common_name_does_not_turn_the_hook_off(
    plugin: Path, tmp_path: Path
) -> None:
    """Any user can create that one first. Mode 0777 stands for a directory of somebody else."""
    (common := tmp_path / "slopsentral-skill-route").mkdir()
    common.chmod(0o777)
    assert b"/kit:publish" in run(SHELL, plugin, tmp_path)
    assert list(common.iterdir()) == []


def test_a_private_runtime_directory_has_the_records(
    plugin: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (runtime := tmp_path / "runtime").mkdir(mode=0o700)
    (temporary := tmp_path / "temporary").mkdir()
    _only_temporary_directories(monkeypatch, temporary)
    found = hook.state_directory(os.geteuid(), {"XDG_RUNTIME_DIR": str(runtime)})
    assert found == runtime / STATE
    answer = subprocess.run(
        (sys.executable, plugin / "hooks/skill-route.py"),
        input=SHELL,
        capture_output=True,
        env=environment(temporary, str(runtime)),
        check=True,
    )
    assert b"/kit:publish" in answer.stdout
    assert len(list((runtime / STATE).iterdir())) == 1
    assert list(temporary.iterdir()) == []


def test_a_runtime_directory_that_is_not_private_is_not_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (temporary := tmp_path / "temporary").mkdir()
    _only_temporary_directories(monkeypatch, temporary)
    monkeypatch.chdir(tmp_path)
    (private := tmp_path / "private").mkdir(mode=0o700)
    (tmp_path / "link").symlink_to(private)
    (shared := tmp_path / "shared").mkdir()
    shared.chmod(0o770)
    _ = (tmp_path / "file").write_text("")
    user = os.geteuid()

    def found(runtime: str, user: int = user) -> object:
        return hook.state_directory(user, {"XDG_RUNTIME_DIR": runtime})

    assert found(str(private)) == private / STATE
    for runtime in ("", "private", *(f"{tmp_path}/{name}" for name in ("absent", "link", "link/"))):
        assert found(runtime) == temporary / STATE, runtime
    for name in ("shared", "file"):
        assert found(str(tmp_path / name)) == temporary / STATE, name
    assert found(str(private), user + 1) == temporary / f"slopsentral-skill-route-{user + 1}"


def test_a_system_without_user_identifiers_lets_the_call_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Windows has none."""
    monkeypatch.delattr(os, "geteuid")
    assert hook.run() is Passed.STATE_UNAVAILABLE


def test_the_process_keeps_no_record_in_its_working_directory(
    plugin: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project := tmp_path / "project").mkdir()
    monkeypatch.chdir(project)
    assert run(SHELL, plugin, project) == b""
    assert list(project.iterdir()) == []


def test_a_system_without_a_temporary_directory_has_its_own_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _only_temporary_directories(monkeypatch, tmp_path / "absent")
    assert hook.state_directory(os.geteuid(), {}) is Passed.NO_TEMPORARY_DIRECTORY


def test_a_refused_record_never_denies(
    plugin: Path, state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Root can write to every directory, so a name that is too long stands for the refusal."""

    def too_long(_agent: object, _skill: str) -> str:
        return "x" * 300

    monkeypatch.setattr(hook, "marker", too_long)
    assert routed(CLAUDE_SHELL, plugin, state) is Passed.STATE_UNAVAILABLE


def test_a_host_without_file_locks_lets_the_call_pass(
    plugin: Path, state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "fcntl", None)
    assert routed(CLAUDE_SHELL, plugin, state) is Passed.STATE_UNAVAILABLE


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("git push\n" + "x" * 20_000, ("publish",)),
        ("git push " + "x" * 20_000, ("publish",)),
        ("ls\n" + "git push " + "x" * 20_000, ("publish",)),
        ("x " * 10_000 + "git push", Passed.UNPROVEN),
        ("x" * 16_384, Passed.NO_MATCH),
        ("x" * 16_385, Passed.UNPROVEN),
    ],
    ids=["first line", "one line", "second line", "after the limit", "at the limit", "one over"],
)
def test_the_first_part_of_a_long_command_is_searched(
    command: str, expected: object, plugin: Path, state: Path
) -> None:
    event = {**CLAUDE_SHELL, "tool_input": {"command": command}}
    assert routed(event, plugin, state) == expected
    assert sum(map(len, hook.subject_of(event).texts)) <= hook.MAX_SEARCHED


# --- The published skills ------------------------------------------------------------------------


def test_each_example_in_the_published_skills_names_its_skill(tmp_path: Path) -> None:
    manifest = table(
        json.loads((ROOT / "source/plugins/software-engineering/plugin.json").read_bytes())
    )
    plugin = tmp_path / "plugin"
    write_json(plugin / MANIFESTS["claude"], {"name": manifest["name"]})
    (tmp_path / "app/.git").mkdir(parents=True)
    examples: list[tuple[str, str, str]] = []
    for skill in tables(manifest["skills"]):
        name = str(skill["name"])
        source = ROOT / "source" / str(skill["path"]) / "skill.json"
        write_json(plugin / "skills" / name / "skill.json", json.loads(source.read_bytes()))
        examples += [
            (name, str(item["action"]), str(item["example"]))
            for item in tables(table(json.loads(source.read_bytes()))["governs"])
        ]
    assert {name for name, _, _ in examples} == {
        "git-change-flow",
        "github-ci-operations",
        "portable-scripts",
        "pull-request-lifecycle",
        "tdd",
        "type-driven-design",
    }
    for index, (name, action, example) in enumerate(examples):
        call = (
            {"tool_name": "Bash", "tool_input": {"command": example}}
            if action == "COMMAND"
            else {"tool_name": "Edit", "tool_input": {"file_path": "/work/app/" + example}}
        )
        event: dict[str, object] = {"session_id": str(index), "cwd": "/work/app", **call}
        outcome = hook.route(sent(event, plugin), plugin, tmp_path / "state")
        assert name in outcome.skills, example
