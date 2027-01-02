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
"""Install a skill, or the agents of the plugins, from the Codex tree into a Codex home.

    tools/install_skill.py <skill> [--force | --check]
    tools/install_skill.py --agents [<plugin>] [--force]

Codex registers no agent from a plugin. It registers each role file below `agents` in its home,
so `--agents` puts the files there: those of one plugin, or those of every plugin.
`--check` compares an installed skill with the tree and writes nothing into the Codex home.
"""

from __future__ import annotations

import argparse
import filecmp
import json
import os
import re
import shutil
import stat
import tempfile
import tomllib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, assert_never

from codex_tree import CodexTree, Role, TreeError, TreeFault, distinct, resolve

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from source_admission import File

ROOT = Path(__file__).resolve().parents[1]
FORCE = "tools/install_skill.py --force"


class Status(StrEnum):
    """What the installer did with a skill or with an agent file of the tree."""

    INSTALLED = "installed"
    UNCHANGED = "unchanged"
    REPLACED = "replaced"


class Bystander(StrEnum):
    """Why the report names a file in the destination that the installer left alone."""

    KEPT = "kept"  # It defines a role that the tree does not have.
    NO_ROLE = "no-role"  # It does not parse, or it has no name.


class Refusal(StrEnum):
    SKILL_NAME_INVALID = "SKILL_NAME_INVALID"
    SKILL_NOT_LISTED = "SKILL_NOT_LISTED"
    SKILL_NOT_INSTALLED = "SKILL_NOT_INSTALLED"
    PLUGIN_NOT_LISTED = "PLUGIN_NOT_LISTED"
    SKILL_DIFFERS = "SKILL_DIFFERS"
    AGENT_DIFFERS = "AGENT_DIFFERS"
    AGENT_TARGET_NOT_A_FILE = "AGENT_TARGET_NOT_A_FILE"
    ROLE_NAME_CONFLICT = "ROLE_NAME_CONFLICT"
    FILE_SYSTEM = "FILE_SYSTEM"


@dataclass(frozen=True)
class Reason:
    code: Refusal | TreeFault
    message: str


@dataclass(frozen=True)
class Done:
    """The requested files are in place. Each line is one fact of the report."""

    report: tuple[str, ...]


@dataclass(frozen=True)
class Refused:
    """Nothing in the destination changed."""

    reasons: tuple[Reason, ...]


@dataclass(frozen=True)
class DoneWithLeftover:
    """The requested files are in place, and the staging directory could not be removed."""

    report: tuple[str, ...]
    leftover: Path


@dataclass(frozen=True)
class NotRestored:
    """A write failed, and so did the restore of each `changed` path.

    `recovery` holds the previous content of each path that the run replaced.
    """

    cause: str
    changed: tuple[Path, ...]
    recovery: Path


type Outcome = Done | DoneWithLeftover | Refused | NotRestored


class RestoreError(Exception):
    """Carries `NotRestored` past the cleanup, which must not remove the recovery directory."""

    outcome: NotRestored

    def __init__(self, outcome: NotRestored) -> None:
        super().__init__(outcome.cause)
        self.outcome = outcome


@dataclass(frozen=True)
class AllPlugins:
    pass


@dataclass(frozen=True)
class OnePlugin:
    name: str


type Scope = AllPlugins | OnePlugin


class Arguments(argparse.Namespace):
    """The parsed command line. A value here would hide the default of its option."""

    skill: str | None
    agents: Scope | None
    codex_home: Path
    tree: Path | None
    force: bool
    check: bool


def refused(code: Refusal, message: str) -> Refused:
    return Refused((Reason(code, message),))


def done(report: tuple[str, ...], leftover: Path | None) -> Outcome:
    return Done(report) if leftover is None else DoneWithLeftover(report, leftover)


def staged[T](parent: Path, prefix: str, work: Callable[[Path], T]) -> tuple[T, Path | None]:
    """Run `work` with a new directory below `parent`, and return the directory if it stays."""
    parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
    try:
        result = work(staging)
    except RestoreError:
        raise
    except BaseException as error:
        leftover = discard(staging)
        if leftover is not None and isinstance(error, OSError):
            message = f"{error}. Remove the staging directory {leftover}"
            raise OSError(message) from error
        raise
    return result, discard(staging)


def discard(staging: Path) -> Path | None:
    try:
        shutil.rmtree(staging)
    except OSError:
        return staging
    return None


def same(left: Path, right: Path) -> bool:
    if right.is_symlink() or not right.is_dir():
        return False
    comparison = filecmp.dircmp(left, right)
    if comparison.left_only or comparison.right_only:
        return False
    # A file on one side can be a directory on the other side.
    if comparison.common_funny or comparison.funny_files:
        return False
    for name in comparison.common_files:
        if not filecmp.cmp(left / name, right / name, shallow=False):
            return False
    return all(same(left / name, right / name) for name in comparison.common_dirs)


def unlisted(name: str) -> Refused:
    return refused(Refusal.SKILL_NOT_LISTED, f"skill is not listed in the marketplace: {name}")


def different(destination: Path) -> str:
    return f"destination already contains a different skill: {destination}"


def skill_report(tree: CodexTree, name: str, destination: Path, status: Status) -> tuple[str, ...]:
    return (
        f"skill: {json.dumps(name)}",
        f"tree: {tree.origin}",
        f"destination: {json.dumps(str(destination))}",
        f"status: {status}",
    )


def installed_files(folder: Path) -> Iterator[str]:
    """Every entry below `folder` that is no directory, except what Python caches there."""
    for entry in folder.iterdir():
        if entry.is_symlink() or not entry.is_dir():
            yield entry.name
        elif entry.name != "__pycache__":
            yield from (f"{entry.name}/{name}" for name in installed_files(entry))


def equal(path: Path, file: File) -> bool:
    """The same bytes, and executable or not as in the tree. The umask decides the other modes."""
    if path.is_symlink() or not path.is_file():
        return False
    executable = bool(path.stat().st_mode & stat.S_IXUSR)
    return executable == bool(file.mode & stat.S_IXUSR) and path.read_bytes() == file.data


def holds(folder: Path, files: Mapping[str, File]) -> bool:
    """The folder has these files and no other one. A file that cannot be read raises."""
    if folder.is_symlink() or not folder.is_dir():
        return False
    return set(installed_files(folder)) == files.keys() and all(
        equal(folder / name, file) for name, file in files.items()
    )


def check_skill(tree: CodexTree, name: str, codex_home: Path) -> Outcome:
    """Compare the installed skill with the tree, and write nothing."""
    files = tree.skill(name)
    if not files:
        return unlisted(name)
    destination = codex_home / "skills" / name
    if not (destination.exists() or destination.is_symlink()):
        return refused(Refusal.SKILL_NOT_INSTALLED, f"no skill is installed at {destination}")
    if not holds(destination, files):
        return refused(Refusal.SKILL_DIFFERS, different(destination))
    return Done(skill_report(tree, name, destination, Status.UNCHANGED))


def place_skill(tree: CodexTree, name: str, codex_home: Path, *, force: bool) -> Outcome:
    files = tree.skill(name)
    if not files:
        return unlisted(name)
    destination = codex_home / "skills" / name

    def work(staging: Path) -> Status | None:
        new = staging / name
        for path, file in files.items():
            file.write(new / path)
        if not (destination.exists() or destination.is_symlink()):
            _ = new.rename(destination)
            return Status.INSTALLED
        if same(new, destination):
            return Status.UNCHANGED
        if not force:
            return None
        replace_skill(new, destination, staging / "previous")
        return Status.REPLACED

    status, leftover = staged(destination.parent, ".install-skill.", work)
    if status is None:
        reasons = [Reason(Refusal.SKILL_DIFFERS, different(destination))]
        if leftover is not None:
            message = f"could not remove the staging directory {leftover}"
            reasons.append(Reason(Refusal.FILE_SYSTEM, message))
        return Refused(tuple(reasons))
    return done(skill_report(tree, name, destination, status), leftover)


def replace_skill(new: Path, destination: Path, previous: Path) -> None:
    _ = destination.rename(previous)
    try:
        _ = new.rename(destination)
    except BaseException as error:
        try:
            _ = previous.rename(destination)
        except OSError:
            failed = NotRestored(str(error), (destination,), previous.parent)
            raise RestoreError(failed) from error
        raise


@dataclass(frozen=True)
class Planned:
    role: Role
    target: Path
    status: Status


def plan(role: Role, agents: Path, *, force: bool) -> Planned | Reason:
    """Compare one role with the file in its place."""
    target = agents / role.file
    try:
        mode = target.lstat().st_mode
    except FileNotFoundError:
        return Planned(role, target, Status.INSTALLED)
    if stat.S_ISREG(mode) and target.read_bytes() == role.content.data:
        return Planned(role, target, Status.UNCHANGED)
    if not (stat.S_ISREG(mode) or stat.S_ISLNK(mode)):
        return Reason(Refusal.AGENT_TARGET_NOT_A_FILE, f"destination is not a file: {target}")
    if not force:
        message = f"destination already contains a different agent: {target}"
        return Reason(Refusal.AGENT_DIFFERS, message)
    return Planned(role, target, Status.REPLACED)


def role_name(path: Path) -> str | None:
    """The role that a file of the user defines, or `None` when it defines no role."""
    try:
        name: object = tomllib.loads(path.read_bytes().decode()).get("name")
    except ValueError:
        return None
    return name.strip() or None if isinstance(name, str) else None


def bystanders(agents: Path, targets: set[Path]) -> Iterator[tuple[str, str | None]]:
    """Each other file below `agents` that Codex reads, with the role that it defines."""
    for path in sorted(agents.rglob("*.toml")):
        if path not in targets and path.is_file():
            yield path.relative_to(agents).as_posix(), role_name(path)


def place_agents(tree: CodexTree, scope: Scope, codex_home: Path, *, force: bool) -> Outcome:
    """Put every selected role in place, or change nothing and give each reason."""
    match scope:
        case AllPlugins():
            plugins = tree.plugins
        case OnePlugin(name):
            plugins = tuple(plugin for plugin in tree.plugins if plugin.name == name)
            if not plugins:
                message = f"plugin is not listed in the marketplace: {name}"
                return refused(Refusal.PLUGIN_NOT_LISTED, message)
    roles = distinct(tuple(role for plugin in plugins for role in plugin.roles))
    agents = (codex_home / "agents").resolve()
    plans = [plan(role, agents, force=force) for role in roles]
    reasons = [item for item in plans if isinstance(item, Reason)]
    planned = [item for item in plans if isinstance(item, Planned)]
    selected = {role.name for role in roles}
    known = {role.name for role in tree.roles()}
    others: list[str] = []
    for file, role in bystanders(agents, {agents / item.file for item in roles}):
        if role is None:
            others.append(f"{Bystander.NO_ROLE}: {json.dumps(file)}")
        elif role in selected:
            message = f"{agents / file} already defines the role {role}"
            reasons.append(Reason(Refusal.ROLE_NAME_CONFLICT, message))
        elif role not in known:
            others.append(f"{Bystander.KEPT}: {json.dumps(file)}")
    if reasons:
        return Refused(tuple(reasons))
    report = (
        f"agents: {len(planned)}",
        f"tree: {tree.origin}",
        f"destination: {json.dumps(str(agents))}",
        *(f"{item.status}: {json.dumps(item.role.file)}" for item in planned),
        *others,
    )
    changes = [item for item in planned if item.status is not Status.UNCHANGED]
    if not changes:
        return Done(report)
    _, leftover = staged(agents, ".install-agents.", lambda staging: write(staging, changes))
    return done(report, leftover)


def write(staging: Path, changes: list[Planned]) -> None:
    """Stage each file and a copy of each file that it replaces, then move all or none in place.

    No staged name ends in `.toml`, so a Codex that starts during the run does not read one.
    Only one installer can run on a home at a time: a file that another program writes after
    `plan` is overwritten here without `--force`.
    """
    for change in changes:
        change.role.content.write(staging / f"{change.role.file}.new")
        if change.status is Status.REPLACED:
            old = staging / f"{change.role.file}.old"
            _ = shutil.copy2(change.target, old, follow_symlinks=False)
    try:
        for change in changes:
            _ = (staging / f"{change.role.file}.new").replace(change.target)
    except BaseException as error:
        changed = tuple(item.target for item in reversed(changes) if not restore(staging, item))
        if changed:
            raise RestoreError(NotRestored(str(error), changed, staging)) from error
        raise


def restore(staging: Path, change: Planned) -> bool:
    """Undo one move, and tell whether the target is again as it was."""
    if (staging / f"{change.role.file}.new").exists():
        return True  # The move did not occur.
    try:
        if change.status is Status.REPLACED:
            _ = (staging / f"{change.role.file}.old").replace(change.target)
        else:
            change.target.unlink(missing_ok=True)
    except OSError:
        return False
    return True


def install(arguments: Arguments) -> Outcome:
    name = arguments.skill
    if name is not None and not re.fullmatch(r"[a-z0-9-]+", name):
        return refused(Refusal.SKILL_NAME_INVALID, "invalid skill name")
    home, force = arguments.codex_home, arguments.force
    try:
        tree = resolve(ROOT, arguments.tree)
        if name is not None:
            return (
                check_skill(tree, name, home)
                if arguments.check
                else place_skill(tree, name, home, force=force)
            )
        return place_agents(tree, arguments.agents or AllPlugins(), home, force=force)
    except TreeError as error:
        return Refused((Reason(error.fault, str(error)),))
    except RestoreError as error:
        return error.outcome
    except OSError as error:
        return refused(Refusal.FILE_SYSTEM, str(error))


def reason_exit_code(code: Refusal | TreeFault) -> int:
    """2 for a name that the command cannot use, and 1 for a state that stops it."""
    match code:
        case Refusal.SKILL_NAME_INVALID | Refusal.SKILL_NOT_LISTED | Refusal.PLUGIN_NOT_LISTED:
            return 2
        case (
            Refusal.SKILL_DIFFERS
            | Refusal.SKILL_NOT_INSTALLED
            | Refusal.AGENT_DIFFERS
            | Refusal.AGENT_TARGET_NOT_A_FILE
            | Refusal.ROLE_NAME_CONFLICT
            | Refusal.FILE_SYSTEM
        ):
            return 1
        case TreeFault():
            return 1
    assert_never(code)


def exit_code(outcome: Outcome) -> int:
    match outcome:
        case Done() | DoneWithLeftover():
            return 0
        case NotRestored():
            return 1
        case Refused(reasons):
            return max(reason_exit_code(reason.code) for reason in reasons)


def describe(outcome: Outcome) -> Iterator[str]:
    match outcome:
        case Done(report):
            yield from report
        case DoneWithLeftover(report, leftover):
            yield from report
            yield f"leftover: {json.dumps(str(leftover))}"
        case NotRestored(cause, changed, recovery):
            yield f"error: {cause}. The previous state could not be restored"
            yield "code: ROLLBACK_INCOMPLETE"
            yield from (f"changed: {json.dumps(str(path))}" for path in changed)
            yield f"recovery: {json.dumps(str(recovery))}"
        case Refused(reasons):
            for reason in reasons:
                yield f"error: {reason.message}"
                yield f"code: {reason.code}"
                if reason.code in {Refusal.SKILL_DIFFERS, Refusal.AGENT_DIFFERS}:
                    yield f"help: {FORCE}"
                elif reason.code is TreeFault.PROJECTION_FAILED:
                    yield f"help: npm ci --ignore-scripts, or --tree {ROOT} for the published tree"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    what = parser.add_mutually_exclusive_group(required=True)
    _ = what.add_argument("skill", nargs="?", help="the skill to install")
    _ = what.add_argument(
        "--agents",
        nargs="?",
        type=OnePlugin,
        const=AllPlugins(),
        metavar="PLUGIN",
        help="install the agents of one plugin, or of every plugin",
    )
    _ = parser.add_argument(
        "--codex-home",
        type=Path,
        default=Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"),
    )
    _ = parser.add_argument(
        "--tree", type=Path, help="read this output of tools/xchg_project.py --harness codex"
    )
    different_files = parser.add_mutually_exclusive_group()
    _ = different_files.add_argument("--force", action="store_true", help="replace different files")
    _ = different_files.add_argument(
        "--check", action="store_true", help="compare an installed skill, and write nothing"
    )
    arguments = parser.parse_args(argv, namespace=Arguments())
    if arguments.check and arguments.skill is None:
        parser.error("--check needs a skill")
    outcome = install(arguments)
    print("\n".join(describe(outcome)))
    return exit_code(outcome)


if __name__ == "__main__":
    raise SystemExit(main())
