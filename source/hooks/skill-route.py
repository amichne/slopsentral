#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = []
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""PreToolUse hook: the first governed action of a session names the skill that has its procedure.

Each `skills/<name>/skill.json` of this plugin lists the edits and the commands that the skill
governs. When a call matches, the hook records the skill for this session and agent, and then
denies the call once with the name of the skill. Every later call passes.

The hook fails open. It denies only after it has created the record of a skill, so it cannot
repeat a denial, and each other outcome is a `Passed` without output and with exit status 0.
GitHub Copilot denies a call when a hook exits with another status.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from dataclasses import dataclass
from enum import Enum, StrEnum, auto
from itertools import accumulate
from pathlib import Path
from typing import TYPE_CHECKING, cast

# The modules beside this script, also when `PYTHONSAFEPATH` leaves its directory out. An installed
# plugin stays as its host wrote it.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parent))
from tool_call import (  # noqa: E402
    FileEdit,
    OtherCall,
    ShellCommand,
    denial,
    repository,
    tool_call,
    working_directory,
)
from xchg_governs import Action, decode  # noqa: E402
from xchg_jsonvalue import Rejected, exact, load, obj, text  # noqa: E402

if TYPE_CHECKING:
    from xchg_governs import GovernedAction

STATE = "slopsentral-skill-route"
# The characters that one call can have searched. The time of a search can grow with the square of
# the length of a line; at this limit the patterns of this repository take about 0.15 seconds.
MAX_SEARCHED = 16 * 1024
LINE_BREAK = re.compile(r"\r?\n|\r")


class Passed(StrEnum):
    """Why a call passes."""

    EVENT_MALFORMED = "EVENT_MALFORMED"
    """The input is not one JSON object."""
    NO_SESSION = "NO_SESSION"
    """Nothing tells this session from another one, so no record could end the denials."""
    OTHER_TOOL = "OTHER_TOOL"
    FACTS_UNREADABLE = "FACTS_UNREADABLE"
    """A `skill.json` of the plugin cannot be read or is not valid."""
    NO_MATCH = "NO_MATCH"
    """Every pattern was searched in the whole call, and none was found."""
    UNPROVEN = "UNPROVEN"
    """No pattern was found, but a part of the call is unknown or over `MAX_SEARCHED`."""
    HOST_UNKNOWN = "HOST_UNKNOWN"
    """The plugin does not show how its host names a skill."""
    ALREADY_NAMED = "ALREADY_NAMED"
    NO_TEMPORARY_DIRECTORY = "NO_TEMPORARY_DIRECTORY"
    """The system has no temporary directory that the hook can write to."""
    STATE_UNAVAILABLE = "STATE_UNAVAILABLE"
    """No record could be created in a directory that only this user can change."""
    FAILED = "FAILED"
    """The hook has a defect or met an unexpected error."""


class Host(Enum):
    """The hosts that run this hook. The projected tree of each one has its own manifest."""

    CLAUDE = Path(".claude-plugin/plugin.json")
    CODEX = Path(".codex-plugin/plugin.json")
    COPILOT = Path("plugin.json")


@dataclass(frozen=True, slots=True)
class Plugin:
    host: Host
    name: str

    def address(self, skill: str) -> str:
        match self.host:
            case Host.CLAUDE:
                return f"/{self.name}:{skill}"
            case Host.CODEX:
                return f"${self.name}:{skill}"
            case Host.COPILOT:
                return f"/{skill}"


@dataclass(frozen=True, slots=True)
class Denied:
    """The records of these skills exist since this call, and no other call has created them."""

    plugin: Plugin
    skills: tuple[str, ...]


Outcome = Passed | Denied


@dataclass(frozen=True, slots=True)
class Agent:
    """One agent of a session. A host sends no `agent_id` for the main agent."""

    session: str
    subagent: str | None


@dataclass(frozen=True, slots=True)
class Skill:
    name: str
    governs: tuple[GovernedAction, ...]


@dataclass(frozen=True, slots=True)
class Subject:
    """What the patterns of one action are searched in. `whole` is false when something is left out."""

    action: Action
    texts: tuple[str, ...]
    whole: bool


class Record(Enum):
    CREATED = auto()
    EXISTED = auto()
    REFUSED = auto()


def route(raw: bytes, root: Path, state: Path) -> Outcome:
    """Decide one event for the plugin at `root`, with the records in `state`."""
    event = parsed(raw)
    if isinstance(event, Passed):
        return event
    agent = agent_of(event)
    if isinstance(agent, Passed):
        return agent
    subject = subject_of(event)
    if isinstance(subject, Passed):
        return subject
    matched = matching(root, subject)
    if isinstance(matched, Passed):
        return matched
    plugin = plugin_at(root)
    if isinstance(plugin, Passed):
        return plugin
    claimed = claim(state, agent, matched)
    return claimed if isinstance(claimed, Passed) else Denied(plugin, claimed)


def parsed(raw: bytes) -> dict[str, object] | Passed:
    try:
        event = json.loads(raw)
    except (ValueError, RecursionError):
        return Passed.EVENT_MALFORMED
    return cast("dict[str, object]", event) if isinstance(event, dict) else Passed.EVENT_MALFORMED


def agent_of(event: dict[str, object]) -> Agent | Passed:
    session, subagent = event.get("session_id"), event.get("agent_id")
    if not isinstance(session, str) or not session.strip():
        return Passed.NO_SESSION
    return Agent(session, subagent if isinstance(subagent, str) else None)


def subject_of(event: dict[str, object]) -> Subject | Passed:
    match tool_call(event):
        case FileEdit(paths):
            base = working_directory(event)
            return bounded(Action.EDIT, [relative(path, base) for path in paths])
        case ShellCommand(command):
            return bounded(Action.COMMAND, LINE_BREAK.split(command))
        case OtherCall():
            return Passed.OTHER_TOOL


def relative(path: Path, base: Path | None) -> str:
    """The path from the repository of the working directory; `..` leads to a file outside it."""
    if base is None:
        return path.as_posix()
    return Path(os.path.relpath(path, repository(base / "file") or base)).as_posix()


def bounded(action: Action, texts: list[str]) -> Subject:
    lengths = accumulate(len(text) + 1 for text in texts)
    kept = tuple(
        text for text, length in zip(texts, lengths, strict=True) if length <= MAX_SEARCHED
    )
    return Subject(action, kept, whole=bool(texts) and len(kept) == len(texts))


def matching(root: Path, subject: Subject) -> tuple[str, ...] | Passed:
    """The names of the skills that govern the call. There is at least one."""
    skills = skills_of(root)
    if isinstance(skills, Passed):
        return skills
    matched = tuple(skill.name for skill in skills if governs(skill, subject))
    if matched:
        return matched
    return Passed.NO_MATCH if subject.whole else Passed.UNPROVEN


def skills_of(root: Path) -> tuple[Skill, ...] | Passed:
    try:
        return tuple(skill_at(path) for path in sorted(root.glob("skills/*/skill.json")))
    except (OSError, Rejected):
        return Passed.FACTS_UNREADABLE


def skill_at(path: Path) -> Skill:
    where = str(path)
    raw = exact(
        obj(load(path.read_bytes(), where), where),
        {"type", "schemaVersion", "invocation", "governs"},
        where,
    )
    if (raw.get("type"), raw.get("schemaVersion")) != ("SKILL_FACTS", 1):
        code = "UNSUPPORTED_SKILL_FACTS"
        raise Rejected(code, where)
    return Skill(path.parent.name, decode(raw.get("governs"), where))


def governs(skill: Skill, subject: Subject) -> bool:
    return any(
        item.action is subject.action and item.pattern.found_in(line)
        for item in skill.governs
        for line in subject.texts
    )


def plugin_at(root: Path) -> Plugin | Passed:
    """The host and the name of the plugin. An environment variable can come from another host."""
    hosts = [host for host in Host if (root / host.value).is_file()]
    if len(hosts) != 1:
        return Passed.HOST_UNKNOWN
    path = root / hosts[0].value
    where = str(path)
    try:
        return Plugin(hosts[0], text(obj(load(path.read_bytes(), where), where).get("name"), where))
    except (OSError, Rejected):
        return Passed.HOST_UNKNOWN


def state_directory() -> Path | Passed:
    """Where the records are. Python falls back to the working directory, which is the project."""
    try:
        temporary = Path(tempfile.gettempdir())
        fallback = temporary.samefile(os.curdir)
    except FileNotFoundError:
        return Passed.NO_TEMPORARY_DIRECTORY
    except OSError:
        return Passed.STATE_UNAVAILABLE
    return Passed.STATE_UNAVAILABLE if fallback else temporary / STATE


def claim(state: Path, agent: Agent, skills: tuple[str, ...]) -> tuple[str, ...] | Passed:
    """Record the skills, and return those without an earlier record.

    The lock makes the records of one call one step. Without it, two calls at once that match the
    same two skills could each create one record, and both would deny.

    The records go to the directory that was checked, also when another one gets its name.
    """
    try:
        import fcntl  # noqa: PLC0415 - Windows has no such module.

        state.mkdir(mode=0o700, exist_ok=True)
        directory = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except (ImportError, OSError):
        return Passed.STATE_UNAVAILABLE
    try:
        if not private(os.fstat(directory)):
            return Passed.STATE_UNAVAILABLE
        fcntl.flock(directory, fcntl.LOCK_EX)
        records = {skill: record(directory, marker(agent, skill)) for skill in skills}
    except OSError:
        return Passed.STATE_UNAVAILABLE
    finally:
        os.close(directory)
    created = tuple(skill for skill, result in records.items() if result is Record.CREATED)
    if created:
        return created
    refused = Record.REFUSED in records.values()
    return Passed.STATE_UNAVAILABLE if refused else Passed.ALREADY_NAMED


def private(found: os.stat_result) -> bool:
    """Only this user can change the directory, so no other user can remove a record."""
    return found.st_uid == os.geteuid() and not found.st_mode & (stat.S_IWGRP | stat.S_IWOTH)


def marker(agent: Agent, skill: str) -> str:
    """The file name of one record. It does not show the identifiers."""
    subagent = "main" if agent.subagent is None else digest(agent.subagent)
    return f"{digest(agent.session)}-{subagent}-{skill}"


def digest(identifier: str) -> str:
    return hashlib.sha256(identifier.encode("utf-8", "surrogatepass")).hexdigest()


def record(directory: int, name: str) -> Record:
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    try:
        os.close(os.open(name, flags, 0o600, dir_fd=directory))
    except FileExistsError:
        return Record.EXISTED
    except OSError:
        return Record.REFUSED
    return Record.CREATED


def reason(denied: Denied) -> str:
    named = ", ".join(denied.plugin.address(skill) for skill in denied.skills)
    return (
        f"The procedure for this call is in: {named}. Read each skill in this list, then repeat "
        "the call. If you have already read them, repeat the call now. This hook names each skill "
        "once, so the repeated call passes."
    )


def main() -> int:
    try:
        root = Path(__file__).absolute().parents[1]
        state = state_directory()
        outcome = (
            state if isinstance(state, Passed) else route(sys.stdin.buffer.read(), root, state)
        )
    except Exception:  # noqa: BLE001 - Copilot denies the call when this process fails.
        outcome = Passed.FAILED
    match outcome:
        case Denied():
            json.dump(denial(reason(outcome)), sys.stdout)
        case Passed():
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
