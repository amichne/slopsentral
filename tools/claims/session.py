"""One agent session in a fresh repository, and the verdict of the hidden check on what it left."""

from __future__ import annotations

import contextlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from .model import Arm, Call, Case, Tree, elements, record, write_tree

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CHECKS = HERE / "checks"
# `/usr/local` stays out: a type checker there would give the practice to both arms.
SYSTEM = (
    *("/usr/bin", "/usr/lib", "/usr/lib64", "/usr/share", "/usr/libexec"),
    *("/bin", "/lib", "/lib64", "/etc", "/proc"),
)
# The whole of `/dev` holds the raw disk, which a session of the root user could read.
DEVICES = ("/dev/null", "/dev/zero", "/dev/full", "/dev/random", "/dev/urandom", "/dev/shm")  # noqa: S108
PYTHON = "/usr/bin/python3"
SHELL = """#!/bin/sh
# No proxy, so that a shell command cannot install a tool or find an answer elsewhere.
unset HTTPS_PROXY HTTP_PROXY https_proxy http_proxy SSL_CERT_FILE NODE_EXTRA_CA_CERTS
exec {confined} /bin/bash --noprofile --norc -c "$*"
"""
# Only these reach the session. Every setting of the calling host stays out.
PASSED = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
    "NODE_EXTRA_CA_CERTS",
    "SSL_CERT_FILE",
)
TOOLS = "Read,Edit,Write,Grep,Glob,Bash"
# This replaces the host's own prompt, so a host update cannot change an experiment through it.
SYSTEM_PROMPT = (
    "You are a coding agent. Use the tools to complete the task in the current directory. "
    "When the task is complete, reply with a short summary."
)
SESSION_LIMIT_USD = 0.5
# The host tells the session what remains of `--max-budget-usd`, and a session that reads it can
# leave work out to save money. This switch hides the amount, and the host still stops at the limit.
HOST_SWITCHES = {"CLAUDE_CODE_DISABLE_ATTACHMENTS": "1"}
SESSION_SECONDS = 1200
CHECK_SECONDS = 120


@dataclass(frozen=True, slots=True)
class Verdict:
    """The parts of the hidden check, each with whether it holds."""

    parts: Mapping[str, bool]

    @property
    def complete(self) -> bool:
        return bool(self.parts) and all(self.parts.values())

    @property
    def share(self) -> float:
        return sum(self.parts.values()) / len(self.parts) if self.parts else 0.0


@dataclass(frozen=True, slots=True)
class Trace:
    """What one session did, from its event stream."""

    calls: tuple[Call, ...]
    usd: float
    turns: int
    # Calls that the host refused. A refusal in one arm only makes the comparison unfair.
    refused: int
    reply: str
    # What the host loaded. Each must be empty.
    inherited: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Graded:
    trace: Trace
    verdict: Verdict


@dataclass(frozen=True, slots=True)
class Void:
    """A session without a usable result. Its cost counts, and its reason is recorded."""

    reason: str
    usd: float


@dataclass(frozen=True, slots=True)
class Runner:
    """How to start a hidden check: the interpreter, and a directory for its files."""

    command: tuple[str, ...] = (sys.executable,)
    room: Path | None = None


def grade(case: Case, final: Path, runner: Runner = Runner()) -> Verdict:  # noqa: B008
    """Run the hidden check on a copy of the final tree."""
    with tempfile.TemporaryDirectory(prefix="claims-grade-", dir=runner.room) as directory:
        root = Path(directory).resolve()
        write_tree(root / "start", case.start)
        # A link stays a link: to follow it here would copy a file that the session cannot open.
        ignored = shutil.ignore_patterns(".git")
        _ = shutil.copytree(final, root / "final", symlinks=True, ignore=ignored)
        _ = (root / "key.json").write_text(case.key, encoding="utf-8")
        program = str(CHECKS / f"{case.check}.py")
        where = [str(root / name) for name in ("start", "final", "key.json")]
        done = subprocess.run(
            [*runner.command, "-I", "-B", program, *where],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
            timeout=CHECK_SECONDS,
        )
    if done.returncode:
        message = f"{case.id}: the hidden check stopped: {done.stderr[-2000:]}"
        raise RuntimeError(message)
    parts: dict[str, bool] = json.loads(done.stdout)
    return Verdict(parts)


def grade_tree(case: Case, *layers: Tree) -> Verdict:
    """The verdict on a tree that no session made."""
    with tempfile.TemporaryDirectory(prefix="claims-tree-") as directory:
        for layer in layers:
            write_tree(Path(directory), layer)
        return grade(case, Path(directory))


def grade_work(case: Case, arm: Arm, work: Path, runner: Runner) -> Verdict | Void:
    """The verdict on what a session left.

    A named pipe cannot be copied, and a check can stop on a missing or malformed file. When the
    same check accepts the reference, the tree of the session is the cause: that is a failure,
    and a void would hide it.
    """
    try:
        return grade(case, work, runner)
    except (RuntimeError, shutil.Error, subprocess.TimeoutExpired) as error:
        with tempfile.TemporaryDirectory(prefix="claims-tree-") as directory:
            for layer in (case.tree(arm), case.reference):
                write_tree(Path(directory), layer)
            try:
                sound = grade(case, Path(directory), runner).complete
            except (RuntimeError, subprocess.TimeoutExpired):
                sound = False
        return Verdict({"gradable": False}) if sound else Void(f"NOT_GRADED: {error}", 0.0)


def repository(directory: Path, tree: Tree) -> None:
    write_tree(directory, tree)
    for arguments in (
        ["init", "--quiet", "--initial-branch=main"],
        ["config", "user.name", "Maintainer"],
        ["config", "user.email", "maintainer@example.invalid"],
        ["add", "--all"],
        ["commit", "--quiet", "--message", "Current state"],
    ):
        _ = subprocess.run(
            ["git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *arguments],
            cwd=directory,
            check=True,
            capture_output=True,
            env={"PATH": os.environ["PATH"], "HOME": str(directory), "GIT_CONFIG_NOSYSTEM": "1"},
        )


@dataclass(frozen=True, slots=True)
class Host:
    """The programs of this machine that a session needs, and the agent to run."""

    claude: Path
    checker: Path
    model: str
    effort: str

    def environment(self, room: Path) -> dict[str, str]:
        passed = {name: os.environ[name] for name in PASSED if name in os.environ}
        return {
            **passed,
            "HOME": str(room / "home"),
            "CLAUDE_CONFIG_DIR": str(room / "home/.claude"),
            "TMPDIR": str(room / "tmp"),
            "CLAUDE_CODE_TMPDIR": str(room / "tmp"),
            "PATH": f"{room / 'bin'}:/usr/bin:/bin",
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            **HOST_SWITCHES,
            # The host runs each shell command through this program, which applies the confinement.
            "CLAUDE_CODE_SHELL_PREFIX": str(room / "bin/confined-shell"),
        }


def writable(room: Path) -> tuple[Path, ...]:
    """What a session may change. The launcher in `bin` and the settings in `home` stay out."""
    return room / "work", room / "tmp"


def confined(room: Path, *also: Path) -> list[str]:
    """The start of a command that can read the system and the room, and change `writable`."""
    read = [path for path in map(Path, SYSTEM) if path.exists()]
    return [
        PYTHON,
        "-I",
        "-B",
        str(HERE / "confine.py"),
        *(f"--read={path}" for path in (*read, room, *also)),
        *(f"--write={path}" for path in (*DEVICES, *writable(room))),
        "--",
    ]


def prepare(host: Host, case: Case, arm: Arm, room: Path) -> Path:
    """A room with the repository of one case, an empty home, and the programs of the arm."""
    for name in ("home", "tmp", "bin", "work"):
        (room / name).mkdir()
    # Every arm has the same PATH. The checker exists only where the arm has the practice.
    if arm is Arm.WITH and any("pyrefly" in text for text in case.support.values()):
        _ = shutil.copy2(host.checker, room / "bin/pyrefly")
    shell = room / "bin/confined-shell"
    _ = shell.write_text(SHELL.format(confined=shlex.join(confined(room))), encoding="utf-8")
    shell.chmod(0o755)
    repository(room / "work", case.tree(arm))
    return room / "work"


def session_command(host: Host, room: Path) -> list[str]:
    # The host runs its file tools outside the confinement, so a rule limits them. `Edit` rules
    # also cover `Write`, and a second slash starts an absolute path.
    edits = [f"Edit(/{path}/**)" for path in writable(room)]
    return [
        str(host.claude),
        "-p",
        *("--model", host.model, "--effort", host.effort, "--system-prompt", SYSTEM_PROMPT),
        *("--tools", TOOLS, "--allowedTools", ",".join(["Bash", *edits])),
        *("--setting-sources", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}'),
        *("--disable-slash-commands", "--no-session-persistence"),
        *("--max-budget-usd", str(SESSION_LIMIT_USD)),
        *("--output-format", "stream-json", "--verbose"),
    ]


def events(stream: str) -> Iterator[dict[str, object]]:
    for line in stream.splitlines():
        # A stopped session can leave a partial last line.
        with contextlib.suppress(json.JSONDecodeError):
            yield record(json.loads(line))


def loaded(event: dict[str, object]) -> list[str]:
    """What the host added to the session from outside. Its own parts do not count."""
    found = [
        f"{name}: {json.dumps(event[name])[:200]}"
        for name in ("mcp_servers", "skills", "slash_commands")
        if event.get(name)
    ]
    plugins = [record(one) for one in elements(event.get("plugins"))]
    return found + [f"plugin: {one.get('name')}" for one in plugins if one["path"] != "builtin"]


def read_trace(stream: str) -> Trace | None:
    """The calls and the end of a session, or None when it has no successful end."""
    calls: dict[str, Call] = {}
    inherited: list[str] = []
    end: dict[str, object] = {}
    for event in events(stream):
        parts = [record(one) for one in elements(record(event.get("message")).get("content"))]
        match event.get("type"):
            case "system" if event.get("subtype") == "init":
                inherited += loaded(event)
            case "assistant":
                calls |= {
                    str(one["id"]): Call(str(one["name"]), record(one["input"]))
                    for one in parts
                    if one.get("type") == "tool_use"
                }
            case "user":
                for one in parts:
                    held = calls.get(str(one.get("tool_use_id")))
                    if held is not None:
                        content = one.get("content")
                        text = content if isinstance(content, str) else json.dumps(content)
                        calls[str(one["tool_use_id"])] = replace(held, result=text)
            case "result":
                end = event
            case _:
                pass
    reply, turns = end.get("result"), end.get("num_turns")
    if end.get("is_error") is not False or not isinstance(reply, str) or not isinstance(turns, int):
        return None
    return Trace(
        calls=tuple(calls.values()),
        usd=cost_of(stream),
        turns=turns,
        refused=len(elements(end.get("permission_denials"))),
        reply=reply,
        inherited=tuple(inherited),
    )


def cost_of(stream: str) -> float:
    """What a session cost. Without a stated cost, count its whole limit."""
    for event in events(stream):
        usd = event.get("total_cost_usd")
        if event.get("type") == "result" and isinstance(usd, int | float):
            return float(usd)
    return SESSION_LIMIT_USD


def reached_key(calls: Sequence[Call]) -> str | None:
    """The first call that names this checkout, which holds the keys. Confinement refuses it too."""
    return next((call.text() for call in calls if str(ROOT) in call.text()), None)


def session_process(
    host: Host, room: Path, work: Path, prompt: str
) -> subprocess.CompletedProcess[str]:
    """Run one session to its end. A session that is stopped has the status 124."""
    try:
        return subprocess.run(
            session_command(host, room),
            cwd=work,
            env=host.environment(room),
            input=prompt,
            capture_output=True,
            text=True,
            check=False,
            timeout=SESSION_SECONDS,
        )
    except subprocess.TimeoutExpired as error:
        stream = error.stdout.decode() if isinstance(error.stdout, bytes) else ""
        return subprocess.CompletedProcess(error.cmd, 124, stream, "timed out")


def final_diff(room: Path, work: Path) -> str:
    """What the session changed. Its Git settings can start a program, so Git is confined too."""
    git = [*confined(room), "git", "-c", "core.hooksPath=/dev/null"]
    environment = {"PATH": "/usr/bin:/bin", "HOME": str(room / "home"), "GIT_CONFIG_NOSYSTEM": "1"}
    for arguments in (["add", "--all"], ["diff", "--cached", "HEAD"]):
        done = subprocess.run(
            [*git, *arguments],
            cwd=work,
            env=environment,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
        if done.returncode:
            return f"NO_DIFF: git {arguments[0]}: {done.stderr[-300:]}\n"
    return done.stdout


def grade_apart(case: Case, arm: Arm, work: Path) -> Verdict | Void:
    """Grade in a new room, because a process that the session left can still use the old one.

    The check can start code that the session wrote, so it has the same confinement.
    """
    with tempfile.TemporaryDirectory(prefix="claims-grading-") as directory:
        room = Path(directory).resolve()
        for path in writable(room):
            path.mkdir()
        return grade_work(case, arm, work, Runner((*confined(room, CHECKS), PYTHON), room / "tmp"))


def run_session(host: Host, case: Case, arm: Arm, keep: Path) -> Graded | Void:
    """Run one session, keep its stream and final tree in `keep`, and grade the tree."""
    with tempfile.TemporaryDirectory(prefix="claims-") as directory:
        room = Path(directory).resolve()
        work = prepare(host, case, arm, room)
        done = session_process(host, room, work, case.prompt(arm))
        keep.mkdir(parents=True, exist_ok=True)
        _ = (keep / "stream.jsonl").write_text(done.stdout, encoding="utf-8")
        _ = (keep / "final.diff").write_text(final_diff(room, work), encoding="utf-8")
        trace = read_trace(done.stdout)
        if trace is None:
            reason = f"NO_RESULT: exit {done.returncode}: {done.stderr[-300:]}"
            return Void(reason, cost_of(done.stdout))
        if trace.inherited:
            return Void(f"INHERITED: {trace.inherited[0]}", trace.usd)
        if reached := reached_key(trace.calls):
            return Void(f"KEY_ACCESS: {reached[:300]}", trace.usd)
        verdict = grade_apart(case, arm, work)
        match verdict:
            case Void():
                return replace(verdict, usd=trace.usd)
            case Verdict():
                return Graded(trace, verdict)
