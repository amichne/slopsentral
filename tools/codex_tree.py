"""The verified Codex tree, the only source of a file that the installer writes.

`resolve` selects the tree. The published tree in the checkout serves while two records prove
that it is the projection of this checkout: its lock names the current state of `source/`, and
no tool changed after the commit that published it. That needs no network, no Node.js and no
xchg. In each other state, such as before the publication of a merged change or in a clone
without the publication commit, the pinned xchg projects the tree.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
import tomllib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Final

from source_admission import File, SourceError, read_file, relative, snapshot, source_sha
from xchg_ir import Harness, record, records, string
from xchg_project import Output, XchgError, checkout, git, prepare, project

if TYPE_CHECKING:
    from collections.abc import Mapping

LOCK = ".agents/plugins/xchg-lock.json"
# The digest in the lock covers `source/` alone. The projector and the xchg pin are in `tools`, so
# each tracked file there counts, except the tests. The list cannot miss a new module this way.
PROJECTOR = ("tools", ":(exclude)tools/tests", ":(exclude)tools/python_checks")
AGENT = re.compile(r"agents/(?P<file>[^/]+\.agent\.toml)")
SKILL = re.compile(r"skills/(?P<skill>[^/]+)/SKILL\.md")


class Origin(StrEnum):
    """Where a tree comes from."""

    PUBLISHED = "published"
    PROJECTED = "projected"
    SUPPLIED = "supplied"


class TreeFault(StrEnum):
    """Why no verified tree is available, or why the tree has no single answer."""

    TREE_INVALID = "TREE_INVALID"
    AGENT_MALFORMED = "AGENT_MALFORMED"
    ROLE_DUPLICATED = "ROLE_DUPLICATED"
    SKILL_AMBIGUOUS = "SKILL_AMBIGUOUS"
    PROJECTION_FAILED = "PROJECTION_FAILED"


class TreeError(Exception):
    """The installer has no tree that it can copy from."""

    fault: TreeFault

    def __init__(self, fault: TreeFault, message: str) -> None:
        super().__init__(message)
        self.fault = fault


@dataclass(frozen=True)
class Role:
    """One agent file, and the name that Codex registers for it."""

    name: str
    file: str
    content: File


@dataclass(frozen=True)
class Plugin:
    name: str
    files: Mapping[str, File]
    roles: tuple[Role, ...]


@dataclass(frozen=True)
class Lock:
    """What the lock of a Codex tree records, before a comparison with the files of the tree."""

    source_digest: str
    plugins: list[dict[str, object]]


class CodexTree:
    """A Codex tree whose lock proves every byte, and in which a role name has one file.

    The constructor is the only way to get one. It reads the files that the lock records, so a
    later change on disk, or a file that xchg did not write, cannot reach an installation.
    """

    origin: Final[Origin]
    source_digest: Final[str]
    plugins: Final[tuple[Plugin, ...]]

    def __init__(self, root: Path, origin: Origin) -> None:
        home = root.resolve()
        lock = read_lock(home)
        try:
            plugins = tuple(read_plugin(home, entry) for entry in lock.plugins)
        except (OSError, SourceError, ValueError, KeyError) as error:
            raise not_a_tree(home, error) from error
        self.origin = origin
        self.source_digest = lock.source_digest
        self.plugins = plugins
        _ = distinct(self.roles())

    def roles(self) -> tuple[Role, ...]:
        return tuple(role for plugin in self.plugins for role in plugin.roles)

    def skills(self) -> set[str]:
        found = (SKILL.fullmatch(name) for plugin in self.plugins for name in plugin.files)
        return {match["skill"] for match in found if match}

    def skill(self, name: str) -> Mapping[str, File]:
        """The files of one skill by their path in it, or none when no plugin has the skill."""
        prefix = f"skills/{name}/"
        copies = [
            {
                path.removeprefix(prefix): file
                for path, file in plugin.files.items()
                if path.startswith(prefix)
            }
            for plugin in self.plugins
            if prefix + "SKILL.md" in plugin.files
        ]
        if any(copy != copies[0] for copy in copies):
            message = f"two plugins hold different files for the skill {name}"
            raise TreeError(TreeFault.SKILL_AMBIGUOUS, message)
        return copies[0] if copies else {}


def not_a_tree(home: Path, error: Exception) -> TreeError:
    return TreeError(TreeFault.TREE_INVALID, f"{home} is not a Codex tree: {error!r}")


def read_lock(home: Path) -> Lock:
    try:
        lock = record(json.loads(read_file(home / LOCK).data))
        kind = (lock["type"], lock["schemaVersion"], lock["host"])
        source = string(record(lock["provenance"])["sourceDigest"])
        plugins = records(lock["plugins"])
    except (OSError, SourceError, ValueError, KeyError) as error:
        raise not_a_tree(home, error) from error
    if kind != ("XCHG_LOCK", 1, Harness.CODEX.xchg_host):
        message = f"{LOCK} is not the lock of a Codex tree: {kind}"
        raise TreeError(TreeFault.TREE_INVALID, message)
    return Lock(source, plugins)


def read_plugin(home: Path, entry: dict[str, object]) -> Plugin:
    """Read the files of one plugin that the lock records, and compare each with its digest."""
    base = home / relative(string(entry["path"]))
    files: dict[str, File] = {}
    for name, digest in record(entry["files"]).items():
        path = base / relative(name)
        if path.resolve() != path:
            message = f"{path} is a link or is below one"
            raise TreeError(TreeFault.TREE_INVALID, message)
        file = read_file(path)
        if f"sha256:{hashlib.sha256(file.data).hexdigest()}" != digest:
            message = f"{path} differs from the digest in {LOCK}"
            raise TreeError(TreeFault.TREE_INVALID, message)
        files[name] = file
    found = ((AGENT.fullmatch(name), file) for name, file in files.items())
    roles = tuple(read_role(match["file"], file) for match, file in found if match)
    return Plugin(string(entry["name"]), files, roles)


def read_role(name: str, file: File) -> Role:
    """Admit one agent file. Codex needs each of the three values."""
    try:
        keys = record(tomllib.loads(file.data.decode()))
        values = [string(keys[key]) for key in ("name", "description", "developer_instructions")]
    except (ValueError, KeyError) as error:
        message = f"{name} is not a Codex agent: {error!r}"
        raise TreeError(TreeFault.AGENT_MALFORMED, message) from error
    if not all(value.strip() for value in values):
        message = f"{name} is not a Codex agent: a value is empty"
        raise TreeError(TreeFault.AGENT_MALFORMED, message)
    return Role(values[0].strip(), name, file)


def distinct(roles: tuple[Role, ...]) -> tuple[Role, ...]:
    """The roles without the copies that plugins share, in the order of their files."""
    unique = {role.file: role for role in roles}
    names = {role.name: role for role in roles}
    for role in roles:
        if unique[role.file] != role or names[role.name] != role:
            message = f"two agent files of the tree disagree on the role {role.name}"
            raise TreeError(TreeFault.ROLE_DUPLICATED, message)
    return tuple(unique[file] for file in sorted(unique))


def is_current(repository: Path) -> bool:
    """Whether the published tree is the projection of this checkout.

    Publish Harnesses commits the tree on top of its source commit, and names that commit in a
    `Source-Commit` trailer. So the commit that published the tree also holds the tools that
    made it. This reads no file of the tree except its lock.
    """
    try:
        lock = read_lock(repository)
    except TreeError:
        return False
    if lock.source_digest != source_sha(snapshot(repository)):
        return False
    trees = Path(LOCK).parent.as_posix()
    trailer = "--grep=^Source-Commit: [0-9a-f]\\{40\\}$"
    publication = git(repository, "rev-list", "-1", trailer, "HEAD", "--", trees)
    return bool(publication) and not git(
        repository, "diff", "--name-only", publication, "--", LOCK, *PROJECTOR
    )


def resolve(repository: Path, supplied: Path | None) -> CodexTree:
    """The tree that the caller supplied, or the Codex projection of the source of `repository`."""
    if supplied is not None:
        return CodexTree(supplied, Origin.SUPPLIED)
    try:
        if is_current(repository):
            return CodexTree(repository, Origin.PUBLISHED)
        with tempfile.TemporaryDirectory(prefix="slopsentral-codex-") as temporary:
            scratch = Path(temporary).resolve()
            out = Output(repository, scratch / "codex")
            _ = project(Harness.CODEX, prepare(repository, scratch, checkout()), out)
            return CodexTree(out.path, Origin.PROJECTED)
    except (XchgError, SourceError, OSError, subprocess.SubprocessError) as error:
        message = (
            "nothing proves that the published tree is the projection of this checkout, "
            f"and a new projection failed: {error}"
        )
        raise TreeError(TreeFault.PROJECTION_FAILED, message) from error
