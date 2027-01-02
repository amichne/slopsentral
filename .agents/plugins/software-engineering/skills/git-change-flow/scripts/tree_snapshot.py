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
"""Record the changed paths of a Git worktree, then list what changed since that record.

The script reads Git and the files. It never writes the index, the worktree, or a ref.
It does not establish who made a change or whether a change is correct. It does not cover
files that Git ignored at the capture or ignores now, work on other branches, or a change that
was undone before the comparison. On a path that matched HEAD, it also misses what Git's own
configuration calls equal: line endings that `text` or `eol` normalizes, content that a clean
filter removes, a mode with `core.fileMode=false`, and a new name that differs only in case with
`core.ignoreCase=true`. A permitted path is a literal prefix, not proof of authorization.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import NoReturn, TypeGuard, assert_never, override

SCHEMA_VERSION = 1
SNAPSHOT_TYPE = "TREE_SNAPSHOT"
HIDDEN = "HIDDEN"
# These variables point Git at another repository or index, for example inside a hook.
LOCATION_VARIABLES = frozenset(
    {
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
        "GIT_DIR",
        "GIT_INDEX_FILE",
        "GIT_NAMESPACE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_PREFIX",
        "GIT_WORK_TREE",
    }
)


class Outcome(StrEnum):
    CAPTURED = "CAPTURED"
    UNCHANGED = "UNCHANGED"
    WITHIN_GRANT = "WITHIN_GRANT"
    OUTSIDE_GRANT = "OUTSIDE_GRANT"
    HISTORY_REWRITTEN = "HISTORY_REWRITTEN"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"
    NOT_A_WORKTREE_ROOT = "NOT_A_WORKTREE_ROOT"
    UNBORN_HEAD = "UNBORN_HEAD"
    OUTPUT_INSIDE_REPOSITORY = "OUTPUT_INSIDE_REPOSITORY"
    OUTPUT_UNAVAILABLE = "OUTPUT_UNAVAILABLE"
    SNAPSHOT_UNREADABLE = "SNAPSHOT_UNREADABLE"
    SNAPSHOT_INVALID = "SNAPSHOT_INVALID"
    SNAPSHOT_FOREIGN = "SNAPSHOT_FOREIGN"
    CAPTURED_COMMIT_MISSING = "CAPTURED_COMMIT_MISSING"
    PATH_UNREADABLE = "PATH_UNREADABLE"
    GIT_UNAVAILABLE = "GIT_UNAVAILABLE"
    GIT_FAILED = "GIT_FAILED"


class ChangeKind(StrEnum):
    ADDED = "ADDED"
    REMOVED = "REMOVED"
    MODIFIED = "MODIFIED"
    RECORDED_ONLY = "RECORDED_ONLY"
    """The staged or committed content changed, but the worktree file did not."""
    HIDDEN_FROM_GIT = "HIDDEN_FROM_GIT"
    """An index flag set since the capture stops Git from reporting the path."""


class EvidenceError(Exception):
    """Evidence is missing or unusable. `run` is the only handler."""

    def __init__(self, outcome: Outcome, detail: str) -> None:
        super().__init__(outcome, detail)
        self.outcome: Outcome = outcome
        self.detail: str = detail


@dataclass(frozen=True, slots=True)
class Item:
    """A Git mode with a content identity.

    HEAD and index items carry a Git object ID. Worktree items carry a SHA-256 of the raw
    bytes, the link target, or the state of a nested repository. Never compare the two kinds.
    """

    mode: str
    digest: str


@dataclass(frozen=True, slots=True)
class Entry:
    """One path that differs from HEAD. None means that the path is absent from that layer."""

    status: str
    head: Item | None
    index: Item | None
    worktree: Item | None

    @property
    def index_is_worktree(self) -> bool:
        return self.status.endswith(".")


type Entries = Mapping[str, Entry]
type Commits = Mapping[str, tuple[Item | None, Item | None]]


@dataclass(frozen=True, slots=True)
class Observation:
    commit: str | None
    """None is an unborn HEAD."""
    branch: str | None
    """None is a detached HEAD."""
    entries: Entries


@dataclass(frozen=True, slots=True)
class Snapshot:
    root: str
    commit: str
    branch: str | None
    entries: Entries


@dataclass(frozen=True, slots=True)
class Change:
    path: str
    change: ChangeKind
    before_mode: str | None
    after_mode: str | None
    permitted: bool


@dataclass(frozen=True, slots=True)
class Difference:
    changes: tuple[Change, ...]
    recorded_since: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CaptureRequest:
    root: Path
    out: Path


@dataclass(frozen=True, slots=True)
class CompareRequest:
    root: Path
    before: Path
    permit: tuple[PurePosixPath, ...]


type Request = CaptureRequest | CompareRequest


# Git adapter


def git(root: Path, *arguments: str, accept: tuple[int, ...] = (0,)) -> tuple[int, str]:
    environment = {key: value for key, value in os.environ.items() if key not in LOCATION_VARIABLES}
    # A replacement object would show another commit than the one that the ID names.
    environment |= {"GIT_OPTIONAL_LOCKS": "0", "GIT_NO_REPLACE_OBJECTS": "1", "LC_ALL": "C"}
    try:
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", *arguments],
            cwd=root,
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
        )
    except OSError as error:
        raise EvidenceError(Outcome.GIT_UNAVAILABLE, str(error)) from error
    diagnostics = result.stderr.decode("utf-8", "replace").strip()
    if result.returncode not in accept:
        detail = f"git {arguments[0]} exited {result.returncode}: {diagnostics}"
        raise EvidenceError(Outcome.GIT_FAILED, detail)
    # Git exits 0 after it skips a directory that it cannot read.
    if "could not open directory" in diagnostics:
        raise EvidenceError(Outcome.PATH_UNREADABLE, diagnostics)
    return result.returncode, result.stdout.decode("utf-8", "surrogateescape")


def worktree_root(raw: Path) -> Path:
    """Reject a subdirectory: Git would answer for the repository around it."""
    try:
        root = raw.resolve(strict=True)
    except OSError as error:
        raise EvidenceError(Outcome.NOT_A_WORKTREE_ROOT, str(error)) from error
    if not root.is_dir():
        raise EvidenceError(Outcome.NOT_A_WORKTREE_ROOT, f"{root} is not a directory")
    code, output = git(root, "rev-parse", "--show-toplevel", accept=(0, 128))
    if code or Path(output.removesuffix("\n")).resolve() != root:
        raise EvidenceError(Outcome.NOT_A_WORKTREE_ROOT, f"{root} is not the top of a worktree")
    return root


def item(mode: str, digest: str) -> Item | None:
    return None if mode == "000000" else Item(mode, digest)


def nested_digest(root: Path) -> str:
    nested = observe(root)
    state = {"commit": nested.commit, "entries": encode_entries(nested.entries)}
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def worktree_item(root: Path, name: str) -> Item | None:
    path = root / name
    parents = [root / parent for parent in PurePosixPath(name).parents]
    try:
        if any(parent.is_symlink() for parent in parents if parent != root):
            return None
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            return Item("120000", hashlib.sha256(os.fsencode(path.readlink())).hexdigest())
        if stat.S_ISDIR(mode):
            # Without .git, Git would answer for the outer repository.
            return Item("160000", nested_digest(path)) if (path / ".git").exists() else None
        if not stat.S_ISREG(mode):
            raise EvidenceError(Outcome.PATH_UNREADABLE, f"{name} is not a regular file")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise EvidenceError(Outcome.PATH_UNREADABLE, f"{name}: {error.strerror}") from error
    return Item("100755" if mode & stat.S_IXUSR else "100644", digest)


def status_entry(root: Path, record: str) -> tuple[str, Entry]:
    """Parse one `git status --porcelain=v2 -z` record."""
    match record[:2]:
        case "1 ":
            _, status, _, head_mode, index_mode, _, head, index, path = record.split(" ", 8)
            return path, Entry(
                status, item(head_mode, head), item(index_mode, index), worktree_item(root, path)
            )
        case "u ":
            _, status, _, *stages, path = record.split(" ", 10)
            index_item = Item("unmerged", " ".join(stages))
            return path, Entry(status, None, index_item, worktree_item(root, path))
        case "? ":
            # A nested repository ends with a slash.
            path = record[2:].removesuffix("/")
            return path, Entry("??", None, None, worktree_item(root, path))
        case _:
            raise EvidenceError(Outcome.GIT_FAILED, f"unrecognized status record {record!r}")


def hidden_paths(root: Path) -> list[str]:
    """Find paths that assume-unchanged or skip-worktree removes from `git status`."""
    _, output = git(root, "ls-files", "-v", "-z")
    records = [record for record in output.split("\0") if record]
    return [
        record[2:]
        for record in records
        # A sparse checkout legitimately omits a skip-worktree file.
        if record[0].islower() or (record[0] == "S" and os.path.lexists(root / record[2:]))
    ]


def directory_item(root: Path) -> Item | None:
    """Identify the files below a directory that no repository describes. Empty is None."""

    def refuse(error: OSError) -> NoReturn:
        raise EvidenceError(Outcome.PATH_UNREADABLE, str(error)) from error

    if root.is_symlink() or not root.is_dir():
        return None
    names = sorted(
        (directory / name).relative_to(root).as_posix()
        for directory, _, files in root.walk(on_error=refuse)
        for name in files
    )
    if not names:
        return None
    state = [
        (name, asdict(found) if (found := worktree_item(root, name)) else None) for name in names
    ]
    return Item("040000", hashlib.sha256(json.dumps(state).encode()).hexdigest())


def concealed_submodules(root: Path) -> dict[str, Item]:
    """Find submodules whose changes `git status` of the outer repository cannot show.

    Git says nothing about a submodule directory without a repository, or about a path that an
    index flag hides at any depth inside a submodule.
    """
    _, output = git(root, "ls-files", "-s", "-z")
    links = {line.split("\t", 1)[1] for line in output.split("\0") if line.startswith("160000 ")}
    found: dict[str, Item] = {}
    for name in sorted(links):
        path = root / name
        if not (path / ".git").exists():
            state = directory_item(path)
        elif any(entry.status == HIDDEN for entry in observe(path).entries.values()):
            state = worktree_item(root, name)
        else:
            state = None
        if state is not None:
            found[name] = state
    return found


def observe(root: Path) -> Observation:
    _, output = git(
        root,
        "status",
        "--porcelain=v2",
        "-z",
        "--branch",
        "--untracked-files=all",
        "--ignore-submodules=none",
        "--no-renames",
    )
    records = [record for record in output.split("\0") if record]
    headers = dict(record[2:].split(" ", 1) for record in records if record.startswith("# branch."))
    if not {"branch.oid", "branch.head"} <= headers.keys():
        raise EvidenceError(Outcome.GIT_FAILED, "git status did not report HEAD")
    hidden = {
        path: Entry(HIDDEN, None, None, worktree_item(root, path)) for path in hidden_paths(root)
    }
    changed: dict[str, Entry] = {}
    for record in records:
        if record.startswith("# "):
            continue
        path, entry = status_entry(root, record)
        staged = changed.get(path)
        # A staged deletion that left its file behind has a tracked and an untracked record.
        changed[path] = replace(staged, status=f"{staged.status[0]}?") if staged else entry
    for path, state in concealed_submodules(root).items():
        reported = changed.get(path)
        if reported is None:
            hidden[path] = Entry(HIDDEN, None, None, state)
        else:
            changed[path] = replace(reported, worktree=state)
    commit, branch = headers["branch.oid"], headers["branch.head"]
    return Observation(
        None if commit == "(initial)" else commit,
        None if branch == "(detached)" else branch,
        hidden | changed,
    )


def committed_since(root: Path, before: str, after: str) -> Commits:
    _, output = git(
        root,
        "diff-tree",
        "-r",
        "-z",
        "--raw",
        "--no-abbrev",
        "--no-renames",
        "--ignore-submodules=none",
        before,
        after,
    )
    fields = output.split("\0")[:-1]
    commits: dict[str, tuple[Item | None, Item | None]] = {}
    for record, path in zip(fields[::2], fields[1::2], strict=True):
        old_mode, new_mode, old, new, _ = record.removeprefix(":").split(" ")
        commits[path] = (item(old_mode, old), item(new_mode, new))
    return commits


# Decision


def permitted(grant: tuple[PurePosixPath, ...], path: str) -> bool:
    return any(PurePosixPath(path).is_relative_to(root) for root in grant)


def change_kind(before: Item | None, after: Item | None) -> ChangeKind:
    match before, after:
        case None, None:
            return ChangeKind.RECORDED_ONLY
        case None, Item():
            return ChangeKind.ADDED
        case Item(), None:
            return ChangeKind.REMOVED
        case Item(), Item():
            return ChangeKind.MODIFIED


def records_new_content(
    captured: Entry, current: Entry | None, head: Item | None, index: Item | None
) -> bool:
    """Decide whether the index or HEAD gained or lost bytes while the worktree file did not."""
    index_is_worktree = current is None or current.index_is_worktree
    head_is_worktree = current is None
    known = (captured.head, captured.index)
    gained = (index not in known and not index_is_worktree) or (
        head not in known and not head_is_worktree
    )
    lost = (
        captured.index not in (None, captured.head, index, head) and not captured.index_is_worktree
    )
    return gained or lost


def difference(
    before: Snapshot,
    now: Observation,
    commits: Commits,
    files: Mapping[str, Item | None],
    grant: tuple[PurePosixPath, ...],
) -> Difference:
    """Compare every candidate path. `files` holds the present state of each captured path."""
    changes: list[Change] = []
    recorded: list[str] = []

    def add(path: str, kind: ChangeKind, old: Item | None, new: Item | None) -> None:
        modes = (old.mode if old else None, new.mode if new else None)
        changes.append(Change(path, kind, *modes, permitted(grant, path)))

    for path in sorted({*before.entries, *now.entries, *commits}):
        captured, current = before.entries.get(path), now.entries.get(path)
        if captured is None:
            # The path matched the captured HEAD, so each difference from it is new.
            old, committed = commits.get(path, (current.head if current else None, None))
            new = current.worktree if current else committed
            is_hidden = current is not None and current.status == HIDDEN
            kind = ChangeKind.HIDDEN_FROM_GIT if is_hidden else change_kind(old, new)
            add(path, kind, old, new)
            continue
        old, new = captured.worktree, files[path]
        if old != new:
            add(path, change_kind(old, new), old, new)
            continue
        head = commits[path][1] if path in commits else captured.head
        index = current.index if current else head
        if records_new_content(captured, current, head, index):
            add(path, ChangeKind.RECORDED_ONLY, old, new)
        elif (head, index) != (captured.head, captured.index):
            recorded.append(path)
    return Difference(tuple(changes), tuple(recorded))


def verdict(changes: tuple[Change, ...]) -> Outcome:
    if not changes:
        return Outcome.UNCHANGED
    if all(change.permitted for change in changes):
        return Outcome.WITHIN_GRANT
    return Outcome.OUTSIDE_GRANT


def exit_code(outcome: Outcome) -> int:
    match outcome:
        # The caller asks whether only permitted paths changed. No change also satisfies that.
        case Outcome.CAPTURED | Outcome.UNCHANGED | Outcome.WITHIN_GRANT:
            return 0
        case Outcome.OUTSIDE_GRANT | Outcome.HISTORY_REWRITTEN:
            return 1
        case (
            Outcome.INVALID_ARGUMENTS
            | Outcome.NOT_A_WORKTREE_ROOT
            | Outcome.UNBORN_HEAD
            | Outcome.OUTPUT_INSIDE_REPOSITORY
            | Outcome.OUTPUT_UNAVAILABLE
            | Outcome.SNAPSHOT_UNREADABLE
            | Outcome.SNAPSHOT_INVALID
            | Outcome.SNAPSHOT_FOREIGN
            | Outcome.CAPTURED_COMMIT_MISSING
            | Outcome.PATH_UNREADABLE
            | Outcome.GIT_UNAVAILABLE
            | Outcome.GIT_FAILED
        ):
            return 2
    assert_never(outcome)


# Snapshot file


def encode_entries(entries: Entries) -> dict[str, object]:
    return {path: asdict(entry) for path, entry in sorted(entries.items())}


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    """Accept a parsed JSON object. JSON permits only string keys."""
    return isinstance(value, dict)


def record(value: object, *keys: str) -> dict[str, object]:
    if not is_object(value) or value.keys() != set(keys):
        raise EvidenceError(Outcome.SNAPSHOT_INVALID, f"expected an object with {', '.join(keys)}")
    return value


def text(value: object, pattern: str = r"(?s).+") -> str:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise EvidenceError(Outcome.SNAPSHOT_INVALID, f"unexpected value {value!r}")
    return value


def parse_item(value: object, mode: str) -> Item | None:
    if value is None:
        return None
    fields = record(value, "mode", "digest")
    return Item(text(fields["mode"], mode), text(fields["digest"]))


def parse_entry(value: object) -> Entry:
    fields = record(value, "status", "head", "index", "worktree")
    mode = r"[0-7]{6}"
    return Entry(
        text(fields["status"], rf"[.MTADU?]{{2}}|{HIDDEN}"),
        parse_item(fields["head"], mode),
        parse_item(fields["index"], rf"{mode}|unmerged"),
        parse_item(fields["worktree"], mode),
    )


def parse_snapshot(raw: bytes) -> Snapshot:
    try:
        document: object = json.loads(raw)
    except ValueError as error:
        raise EvidenceError(Outcome.SNAPSHOT_INVALID, str(error)) from error
    keys = ("schema_version", "type", "root", "commit", "branch", "entries")
    fields = record(document, *keys)
    if (fields["schema_version"], fields["type"]) != (SCHEMA_VERSION, SNAPSHOT_TYPE):
        raise EvidenceError(Outcome.SNAPSHOT_INVALID, "unsupported snapshot type or version")
    entries = fields["entries"]
    if not is_object(entries):
        raise EvidenceError(Outcome.SNAPSHOT_INVALID, "entries is not an object")
    return Snapshot(
        text(fields["root"]),
        text(fields["commit"], r"[0-9a-f]{40}|[0-9a-f]{64}"),
        None if fields["branch"] is None else text(fields["branch"]),
        {path: parse_entry(entry) for path, entry in entries.items()},
    )


# Commands


def refuse_inside_repository(root: Path, out: Path) -> Path:
    """Refuse this worktree, its Git directory, and each linked worktree."""
    try:
        parent = out.parent.resolve(strict=True)
    except OSError as error:
        raise EvidenceError(Outcome.OUTPUT_UNAVAILABLE, str(error)) from error
    if not parent.is_dir():
        raise EvidenceError(Outcome.OUTPUT_UNAVAILABLE, f"{parent} is not a directory")
    query = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    _, own = git(root, *query)
    code, other = git(parent, *query, accept=(0, 128))
    if parent.is_relative_to(root) or (code == 0 and own == other):
        raise EvidenceError(Outcome.OUTPUT_INSIDE_REPOSITORY, str(parent / out.name))
    return parent / out.name


def write_new(path: Path, text: str) -> None:
    """Create a file. A failed write leaves no part of it, because that part would block a retry."""
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        try:
            _ = stream.write(text)
            stream.flush()
        except OSError:
            path.unlink()
            raise


def capture(request: CaptureRequest) -> dict[str, object]:
    root = worktree_root(request.root)
    out = refuse_inside_repository(root, request.out)
    now = observe(root)
    if now.commit is None:
        raise EvidenceError(Outcome.UNBORN_HEAD, "HEAD has no commit to compare with")
    evidence: dict[str, object] = {"commit": now.commit, "branch": now.branch}
    document = {
        "schema_version": SCHEMA_VERSION,
        "type": SNAPSHOT_TYPE,
        "root": str(root),
        **evidence,
        "entries": encode_entries(now.entries),
    }
    try:
        # A second capture would replace the only record of the starting state.
        write_new(out, json.dumps(document, indent=1) + "\n")
    except OSError as error:
        raise EvidenceError(Outcome.OUTPUT_UNAVAILABLE, str(error)) from error
    return {
        "type": Outcome.CAPTURED,
        "snapshot": str(out),
        **evidence,
        "changed_paths": sorted(now.entries),
    }


def compare(request: CompareRequest) -> dict[str, object]:
    root = worktree_root(request.root)
    try:
        raw = request.before.read_bytes()
    except OSError as error:
        raise EvidenceError(Outcome.SNAPSHOT_UNREADABLE, str(error)) from error
    before = parse_snapshot(raw)
    if before.root != str(root):
        raise EvidenceError(Outcome.SNAPSHOT_FOREIGN, f"the snapshot describes {before.root}")
    commit = f"{before.commit}^{{commit}}"
    if git(root, "cat-file", "-e", commit, accept=(0, 1, 128))[0]:
        raise EvidenceError(Outcome.CAPTURED_COMMIT_MISSING, before.commit)
    now = observe(root)
    if now.commit is None:
        raise EvidenceError(Outcome.UNBORN_HEAD, "HEAD has no commit to compare with")
    evidence: dict[str, object] = {
        "captured": {"commit": before.commit, "branch": before.branch},
        "current": {"commit": now.commit, "branch": now.branch},
    }
    ancestry = ("merge-base", "--is-ancestor", before.commit, now.commit)
    if git(root, *ancestry, accept=(0, 1))[0]:
        return {"type": Outcome.HISTORY_REWRITTEN, **evidence}
    files = {
        path: now.entries[path].worktree if path in now.entries else worktree_item(root, path)
        for path in before.entries
    }
    commits = committed_since(root, before.commit, now.commit)
    found = difference(before, now, commits, files, request.permit)
    return {
        "type": verdict(found.changes),
        **evidence,
        "permit": [str(path) for path in request.permit],
        "changes": [asdict(change) for change in found.changes],
        "recorded_since": list(found.recorded_since),
    }


class Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> NoReturn:
        raise EvidenceError(Outcome.INVALID_ARGUMENTS, message)


def permit_path(raw: str) -> PurePosixPath:
    parts = raw.removesuffix("/").split("/")
    if PureWindowsPath(raw).is_absolute() or any(part in {"", ".", ".."} for part in parts):
        message = f"{raw!r} is not a literal path relative to the worktree root"
        raise EvidenceError(Outcome.INVALID_ARGUMENTS, message)
    return PurePosixPath(*parts)


def parse_request(arguments: list[str]) -> Request:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    capturing = commands.add_parser("capture", help="record HEAD and every changed path")
    _ = capturing.add_argument("--root", type=Path, required=True, help="top of the worktree")
    _ = capturing.add_argument("--out", type=Path, required=True, help="new file outside Git")
    comparing = commands.add_parser("compare", help="list what changed since a capture")
    _ = comparing.add_argument("--root", type=Path, required=True, help="top of the worktree")
    _ = comparing.add_argument("--before", type=Path, required=True, help="file from capture")
    _ = comparing.add_argument(
        "--permit",
        nargs="+",
        action="extend",
        default=[],
        metavar="PATH",
        help="file or directory subtree that may change; without it, nothing may change",
    )
    args = parser.parse_args(arguments)
    if args.command == "capture":
        return CaptureRequest(args.root, args.out)
    permits: list[str] = args.permit
    return CompareRequest(args.root, args.before, tuple(permit_path(raw) for raw in permits))


def perform(request: Request) -> dict[str, object]:
    match request:
        case CaptureRequest():
            return capture(request)
        case CompareRequest():
            return compare(request)
    assert_never(request)


def run(arguments: list[str]) -> tuple[dict[str, object], int]:
    try:
        report = perform(parse_request(arguments))
    except EvidenceError as error:
        print(f"{error.outcome}: {error.detail}", file=sys.stderr)
        report = {"type": error.outcome, "detail": error.detail}
    outcome = Outcome(str(report["type"]))
    return {"schema_version": SCHEMA_VERSION, **report}, exit_code(outcome)


def main() -> int:
    report, code = run(sys.argv[1:])
    print(json.dumps(report))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
