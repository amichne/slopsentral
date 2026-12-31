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
"""Prove that `.gitattributes` names exactly the files each generator writes, and that they are current.

Git attributes are the only record of generated files. A generated file carries
`linguist-generated generator=<artifact>`; nothing else marks one. For each artifact, the proof
runs in a disposable worktree of the current tree. It deletes every file attributed to the
artifact, stamps every other tracked file, and runs the generator. The artifact is proven only if
the generator writes back exactly its attributed files, byte for byte, and writes, deletes, or
creates nothing else. `--write` runs the generators in place.

`generator=recorded` marks a capture that a tool wrote and no generator reproduces from the tree,
such as a dependency lock or `knowledge.lock`. Only the tool that captured it replaces it.

The `marketplaces` trees are published after merge, so the generator replays the publication
that the last `Source-Commit` trailer records: it projects that commit with its own projectors.
That commit's `XCHG_HARNESSES` names the harnesses that xchg published; Pkl published the others.

Untracked files are not part of the proof: commit or stage what the proof should see.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import collections.abc
    from collections.abc import Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
REJECTED = "GENERATED_REJECTED"
MARK = "linguist-generated"
OWNER = "generator"
# A capture that a tool wrote and no generator reproduces from the tree; never edited by hand.
RECORDED = "recorded"
# Every tracked file outside the artifact gets this time before the generator runs.
STAMP = 946684800
TRAILER = "Source-Commit"
COMMIT = re.compile(r"[0-9a-f]{40}")

type Command = tuple[str, ...]

TOOLCHAIN: Command = ("python3", "tools/toolchain.py", "run", "--")
NODE_PACKAGES: Command = (
    *TOOLCHAIN,
    "npm",
    "ci",
    "--omit=dev",
    "--ignore-scripts",
    "--no-audit",
    "--no-fund",
)
GLOSSARY = "source/skills/controlled-technical-writing/scripts/check_glossary.py"
# Each published tree and the harness that projects it.
PUBLISHED: tuple[tuple[str, str], ...] = (
    ("codex", ".agents/plugins"),
    ("github-copilot", ".github/plugin"),
)
XCHG_PROJECTOR = "tools/xchg_project.py"
PKL_PROJECTOR = "tools/project_marketplaces.py"
# The tuple in `XCHG_PROJECTOR` that names the harnesses it publishes.
XCHG_HARNESSES = "XCHG_HARNESSES"
# Each variable replaces a pinned tool of a projector, so a replay runs without it.
PIN_OVERRIDES = ("PKL_BIN", "XCHG_HOME")
WITHOUT_OVERRIDES: Command = (
    "env",
    *(word for variable in PIN_OVERRIDES for word in ("-u", variable)),
)


class Artifact(StrEnum):
    CATALOGS = "catalogs"
    DOCS_SITE = "docs-site"
    GLOSSARY = "glossary"
    GOVERNS_GRAMMAR = "governs-grammar"
    MARKETPLACES = "marketplaces"
    XCHG_SHADOW = "xchg-shadow"


@dataclass(frozen=True, slots=True)
class Generator:
    sources: tuple[str, ...]  # what a person edits to change the outputs
    tools: tuple[str, ...]  # host executables outside the pinned toolchain
    # Readies the disposable worktree before its outputs are removed; `--write` skips it.
    prepare: tuple[Command, ...]
    write: tuple[Command, ...]
    note: str = ""


def generator(artifact: Artifact) -> Generator:
    match artifact:
        case Artifact.CATALOGS:
            return Generator(
                ("source/adaptable.marketplace.json", "source/plugins", "source/skills"),
                ("node", "npm"),
                (NODE_PACKAGES,),
                ((*TOOLCHAIN, "node", "tools/catalog.mjs", "--write"),),
            )
        case Artifact.DOCS_SITE:
            # Mintlify publishes `docs/public` from `main`; the projector judges cited claims.
            return Generator(
                ("docs/site.json", "docs/site", "tools/public_docs.py"),
                (),
                (),
                (
                    (
                        *TOOLCHAIN,
                        *("uv", "run", "--locked", "--script", "tools/public_docs.py", "sync"),
                    ),
                ),
                "Edit a page that `docs/site.json` maps, or the claims it cites, never `docs/public`.",
            )
        case Artifact.GLOSSARY:
            return Generator(
                ("docs/glossary.json",),
                (),
                (),
                (
                    (
                        *TOOLCHAIN,
                        *("uv", "run", "--locked", "--script", GLOSSARY),
                        *("docs/glossary.json", "--render", "docs/GLOSSARY.md"),
                    ),
                ),
            )
        case Artifact.GOVERNS_GRAMMAR:
            return Generator(
                ("tools/xchg.json", "tools/governs_grammar.py"),
                (),
                (),
                (
                    (
                        *TOOLCHAIN,
                        *("uv", "run", "--locked", "--no-dev", "python"),
                        "tools/governs_grammar.py",
                    ),
                ),
            )
        case Artifact.MARKETPLACES:
            # Publish Harnesses republishes both trees after each merge to main.
            return Generator(
                (
                    "source",
                    "tools/projection",
                    "tools/project_marketplaces.py",
                    "tools/xchg_project.py",
                ),
                ("node", "npm"),
                (),
                (("python3", "tools/generated.py", "--replay-publication"),),
                "The trees replay their last publication; Publish Harnesses republishes them from "
                "the merged source.",
            )
        case Artifact.XCHG_SHADOW:
            return Generator(
                ("tools/xchg.json", "tools/xchg_project.py", "tools/xchg_ir.py"),
                ("node", "npm"),
                (NODE_PACKAGES,),
                (
                    (
                        *TOOLCHAIN,
                        *("uv", "run", "--locked", "--no-dev", "python"),
                        *("tools/xchg_shadow.py", "--update-baseline"),
                    ),
                ),
            )


class Executor(Protocol):
    def __call__(self, command: Command, *, cwd: Path) -> int: ...


def execute(command: Command, *, cwd: Path) -> int:
    try:
        return subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, check=False).returncode
    except OSError as error:
        print(f"generated: cannot start {command[0]}: {error}", file=sys.stderr, flush=True)
        return 127


# --- Attributes ---------------------------------------------------------------------------------


class Violation(StrEnum):
    NO_GENERATOR = "NO_GENERATOR"  # linguist-generated without generator=
    NOT_MARKED = "NOT_MARKED"  # generator= without linguist-generated
    UNKNOWN_GENERATOR = "UNKNOWN_GENERATOR"  # generator= names no artifact and is not recorded
    UNREADABLE_MARK = "UNREADABLE_MARK"  # a linguist-generated value Git does not define


@dataclass(frozen=True, slots=True)
class AttributeViolation:
    violation: Violation
    path: str
    value: str


@dataclass(frozen=True, slots=True)
class Inventory:
    outputs: Mapping[str, frozenset[str]]
    violations: tuple[AttributeViolation, ...]


class Mark(StrEnum):
    ON = "ON"
    OFF = "OFF"


# Git reports `set`, `unset`, `unspecified`, or the given value; linguist reads `true` and `false`.
MARK_VALUES: Mapping[str, Mark] = {
    "set": Mark.ON,
    "true": Mark.ON,
    "unset": Mark.OFF,
    "unspecified": Mark.OFF,
    "false": Mark.OFF,
}


def inventory(check_attr: bytes, names: frozenset[str]) -> Inventory:
    """Read `git check-attr -z linguist-generated generator` output: path, attribute, value triples."""
    fields = check_attr.split(b"\0")
    values: dict[str, dict[str, str]] = {}
    for index in range(0, len(fields) - 2, 3):
        path, attribute, value = (field.decode() for field in fields[index : index + 3])
        values.setdefault(path, {})[attribute] = value
    outputs: dict[str, set[str]] = {name: set() for name in names}
    violations: list[AttributeViolation] = []
    for path, attributes in sorted(values.items()):
        owner = attributes.get(OWNER, "unspecified")
        owned = owner not in {"unspecified", "unset"}
        match MARK_VALUES.get(attributes.get(MARK, "unspecified")):
            case None:
                violations.append(
                    AttributeViolation(Violation.UNREADABLE_MARK, path, attributes[MARK])
                )
            case Mark.ON if not owned:
                violations.append(AttributeViolation(Violation.NO_GENERATOR, path, ""))
            case Mark.ON if owner not in names:
                violations.append(AttributeViolation(Violation.UNKNOWN_GENERATOR, path, owner))
            case Mark.ON:
                outputs[owner].add(path)
            case Mark.OFF if owned:
                violations.append(AttributeViolation(Violation.NOT_MARKED, path, owner))
            case Mark.OFF:
                pass
    return Inventory({name: frozenset(paths) for name, paths in outputs.items()}, tuple(violations))


# --- Git ----------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GitFailed:
    command: Command
    detail: str


def git(directory: Path, *arguments: str, stdin: bytes | None = None) -> bytes | GitFailed:
    command = ("git", *arguments)
    try:
        result = subprocess.run(
            command, cwd=directory, input=stdin, capture_output=True, check=False
        )
    except OSError as error:
        return GitFailed(command, str(error))
    if result.returncode:
        return GitFailed(command, result.stderr.decode(errors="replace").strip())
    return result.stdout


def read_inventory(tree: Path, names: frozenset[str]) -> Inventory | GitFailed:
    tracked = git(tree, "ls-files", "-z")
    if isinstance(tracked, GitFailed):
        return tracked
    attributes = git(tree, "check-attr", "-z", "--stdin", MARK, OWNER, stdin=tracked)
    if isinstance(attributes, GitFailed):
        return attributes
    return inventory(attributes, names)


@contextmanager
def scratch(root: Path) -> collections.abc.Generator[Path | GitFailed]:
    """A detached worktree of the tracked tree, including staged and unstaged changes."""
    # The dangling stash commit needs an identity, which a CI checkout may lack.
    identity = ("-c", "user.name=generated", "-c", "user.email=generated@localhost")
    pending = git(root, *identity, "stash", "create")
    if isinstance(pending, GitFailed):
        yield pending
        return
    commit = pending.decode().strip() or "HEAD"
    with tempfile.TemporaryDirectory(prefix="slopsentral-generated-") as directory:
        tree = Path(directory) / "tree"
        added = git(root, "worktree", "add", "-q", "--detach", str(tree), commit)
        if isinstance(added, GitFailed):
            yield added
            return
        try:
            yield tree
        finally:
            _ = git(root, "worktree", "remove", "--force", str(tree))


# --- Publication --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Publication:
    source: str


@dataclass(frozen=True, slots=True)
class NoPublication:
    detail: str


def publication(tree: Path) -> Publication | NoPublication | GitFailed:
    """The source commit of the last publication of the trees, from its `Source-Commit` trailer."""
    found = git(
        tree,
        "log",
        "-1",
        f"--grep=^{TRAILER}: ",
        f"--format=%(trailers:key={TRAILER},valueonly)",
        "--",
        *(root for _, root in PUBLISHED),
    )
    if isinstance(found, GitFailed):
        return found
    source = found.decode().strip()
    if COMMIT.fullmatch(source) is None:
        return NoPublication(
            f"no commit that touches {', '.join(root for _, root in PUBLISHED)} carries a "
            f"`{TRAILER}` trailer; fetch the full history"
        )
    return Publication(source)


class Lack(StrEnum):
    """What the source commit lacks, so that no projector can be chosen for its trees."""

    UNREADABLE = "UNREADABLE"  # the file is absent, or it is not Python
    NO_DECLARATION = "NO_DECLARATION"  # the file does not assign the name
    NOT_STRING_LITERALS = "NOT_STRING_LITERALS"  # the value is not a tuple of string literals


@dataclass(frozen=True, slots=True)
class UnknownProjectors:
    lack: Lack
    detail: str


def xchg_harnesses(source: Path) -> frozenset[str] | UnknownProjectors:
    """The harnesses that the commit checked out at `source` publishes through xchg."""
    try:
        module = ast.parse((source / XCHG_PROJECTOR).read_bytes())
    except (OSError, SyntaxError, ValueError) as error:
        return UnknownProjectors(Lack.UNREADABLE, f"{XCHG_PROJECTOR} is not readable: {error}")
    declared = [
        statement.value
        for statement in module.body
        if isinstance(statement, ast.Assign)
        and [ast.unparse(target) for target in statement.targets] == [XCHG_HARNESSES]
    ]
    if not declared:
        return UnknownProjectors(
            Lack.NO_DECLARATION, f"{XCHG_PROJECTOR} does not assign {XCHG_HARNESSES}"
        )
    names = strings(declared[-1])
    if names is None:
        return UnknownProjectors(
            Lack.NOT_STRING_LITERALS,
            f"{XCHG_HARNESSES} in {XCHG_PROJECTOR} is not a tuple of string literals",
        )
    return names


def strings(value: ast.expr) -> frozenset[str] | None:
    """The items of a tuple of string literals, or `None` for any other expression."""
    if not isinstance(value, ast.Tuple):
        return None
    names = [
        item.value
        for item in value.elts
        if isinstance(item, ast.Constant) and isinstance(item.value, str)
    ]
    return frozenset(names) if len(names) == len(value.elts) else None


def replay(
    tree: Path, executor: Executor
) -> Written | CommandFailed | NoPublication | UnknownProjectors | GitFailed:
    """Write both published trees by projecting their recorded source commit with its projectors."""
    found = publication(tree)
    if not isinstance(found, Publication):
        return found
    artifact = Artifact.MARKETPLACES.value
    with tempfile.TemporaryDirectory(prefix="slopsentral-publication-") as directory:
        projections = Path(directory)
        source = projections / "source"
        added = git(tree, "worktree", "add", "-q", "--detach", str(source), found.source)
        if isinstance(added, GitFailed):
            return added
        try:
            xchg = xchg_harnesses(source)
            if isinstance(xchg, UnknownProjectors):
                return xchg
            # The toolchain keeps an inherited override; unset each so the commit's own pin applies.
            projectors = tuple(
                (
                    *WITHOUT_OVERRIDES,
                    *TOOLCHAIN,
                    *("python3", XCHG_PROJECTOR if harness in xchg else PKL_PROJECTOR),
                    *("--source", "."),
                    *("--harness", harness, "--out", str(projections / harness)),
                )
                for harness, _ in PUBLISHED
            )
            for command in (NODE_PACKAGES, *projectors):
                if code := executor(command, cwd=source):
                    return CommandFailed(artifact, command, code)
            for harness, root in PUBLISHED:
                shutil.rmtree(tree / root, ignore_errors=True)
                _ = shutil.copytree(projections / harness / root, tree / root)
        finally:
            _ = git(tree, "worktree", "remove", "--force", str(source))
    return Written(f"{artifact} from {TRAILER} {found.source}")


# --- Proof --------------------------------------------------------------------------------------


class Finding(StrEnum):
    NOT_WRITTEN = "NOT_WRITTEN"  # attributed to the generator, which did not write it
    STALE = "STALE"  # written with different bytes than the tree holds
    WROTE_UNATTRIBUTED = "WROTE_UNATTRIBUTED"  # a tracked file without this artifact's attribute
    DELETED_UNATTRIBUTED = "DELETED_UNATTRIBUTED"
    CREATED_UNTRACKED = "CREATED_UNTRACKED"  # a new file Git does not ignore
    UNRECOGNIZED_STATUS = "UNRECOGNIZED_STATUS"  # a status code the proof does not expect


class Change(StrEnum):
    """The worktree status codes an unstaged generator run can produce."""

    MODIFIED = " M"
    TYPE_CHANGED = " T"
    DELETED = " D"
    UNTRACKED = "??"


CHANGES: Mapping[str, Change] = {change.value: change for change in Change}


@dataclass(frozen=True, slots=True)
class Discrepancy:
    finding: Finding
    path: str
    # The tracked-to-written byte diff of a STALE output, so the log shows what differs.
    diff: str = field(default="", compare=False)


@dataclass(frozen=True, slots=True)
class Proven:
    artifact: str
    outputs: int


@dataclass(frozen=True, slots=True)
class Disproven:
    artifact: str
    discrepancies: tuple[Discrepancy, ...]


@dataclass(frozen=True, slots=True)
class CommandFailed:
    artifact: str
    command: Command
    exit_code: int


@dataclass(frozen=True, slots=True)
class ToolMissing:
    artifact: str
    tool: str


@dataclass(frozen=True, slots=True)
class Written:
    artifact: str


type Outcome = (
    Proven
    | Disproven
    | CommandFailed
    | ToolMissing
    | GitFailed
    | NoPublication
    | UnknownProjectors
    | Written
)


def classify(
    status: bytes, rewritten: frozenset[str], outputs: frozenset[str]
) -> tuple[Discrepancy, ...]:
    """Compare `git status --porcelain=v1 -z` and rewritten tracked files with the attributed outputs."""
    found: list[Discrepancy] = []
    changed: set[str] = set()
    for entry in filter(None, status.split(b"\0")):
        code, path = entry[:2].decode(), entry[3:].decode()
        changed.add(path)
        owned = path in outputs
        match CHANGES.get(code):
            case None:
                found.append(Discrepancy(Finding.UNRECOGNIZED_STATUS, f"{code!r} {path}"))
            case Change.UNTRACKED:
                found.append(Discrepancy(Finding.CREATED_UNTRACKED, path))
            case Change.DELETED:
                found.append(
                    Discrepancy(
                        Finding.NOT_WRITTEN if owned else Finding.DELETED_UNATTRIBUTED, path
                    )
                )
            case Change.MODIFIED | Change.TYPE_CHANGED:
                found.append(
                    Discrepancy(Finding.STALE if owned else Finding.WROTE_UNATTRIBUTED, path)
                )
    found.extend(
        Discrepancy(Finding.WROTE_UNATTRIBUTED, path)
        for path in sorted(rewritten - outputs - changed)
    )
    return tuple(found)


def regular(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


def stamp(tree: Path, tracked: Sequence[str]) -> None:
    for path in tracked:
        if regular(tree / path):
            os.utime(tree / path, (STAMP, STAMP))


def rewritten(tree: Path, tracked: Sequence[str], outputs: frozenset[str]) -> frozenset[str]:
    return frozenset(
        path
        for path in tracked
        if path not in outputs and regular(tree / path) and (tree / path).stat().st_mtime != STAMP
    )


def remove_outputs(tree: Path, outputs: frozenset[str]) -> None:
    for path in outputs:
        target = tree / path
        target.unlink(missing_ok=True)
        parent = target.parent
        while parent != tree and parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
            parent = parent.parent


def restore(tree: Path) -> GitFailed | None:
    for arguments in (("reset", "-q", "--hard"), ("clean", "-q", "-fd")):
        result = git(tree, *arguments)
        if isinstance(result, GitFailed):
            return result
    return None


def missing(name: str, selected: Generator) -> ToolMissing | None:
    absent = next((tool for tool in selected.tools if shutil.which(tool) is None), None)
    return None if absent is None else ToolMissing(name, absent)


def prove(
    tree: Path, name: str, selected: Generator, outputs: frozenset[str], executor: Executor
) -> Outcome:
    blocked = missing(name, selected) or restore(tree)
    if blocked is not None:
        return blocked
    listed = git(tree, "ls-files", "-z")
    if isinstance(listed, GitFailed):
        return listed
    tracked = [path for path in listed.decode().split("\0") if path]
    for command in selected.prepare:
        if code := executor(command, cwd=tree):
            return CommandFailed(name, command, code)
    remove_outputs(tree, outputs)
    stamp(tree, tracked)
    for command in selected.write:
        if code := executor(command, cwd=tree):
            return CommandFailed(name, command, code)
    status = git(tree, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if isinstance(status, GitFailed):
        return status
    found = tuple(
        with_diff(tree, item) if item.finding is Finding.STALE else item
        for item in classify(status, rewritten(tree, tracked, outputs), outputs)
    )
    return Disproven(name, found) if found else Proven(name, len(outputs))


DIFF_LIMIT = 8000


def with_diff(tree: Path, item: Discrepancy) -> Discrepancy:
    shown = git(tree, "diff", "--no-color", "--no-ext-diff", "--", item.path)
    text = (
        f"diff unavailable: {shown.detail}"
        if isinstance(shown, GitFailed)
        else shown.decode(errors="replace")
    )
    if len(text) > DIFF_LIMIT:
        text = text[:DIFF_LIMIT] + f"\n[diff truncated at {DIFF_LIMIT} characters]"
    return replace(item, diff=text)


def regenerate(artifact: str) -> str:
    return (
        f"`python3 tools/toolchain.py run -- uv run --locked tools/generated.py --write {artifact}`"
    )


def describe(outcome: Outcome, generators: Mapping[str, Generator]) -> str:
    match outcome:
        case Proven(artifact, count):
            text = f"{artifact} proven: it writes exactly its {count} attributed files, all current"
        case Written(artifact):
            text = f"wrote {artifact}"
        case Disproven(artifact, discrepancies):
            chosen = generators[artifact]
            text = "\n".join(
                (
                    f"{REJECTED} {artifact}: edit {', '.join(chosen.sources)}, never an output; "
                    f"regenerate with {regenerate(artifact)}. Attribute each output in "
                    f"`.gitattributes` as `{MARK} {OWNER}={artifact}`. {chosen.note}".rstrip(),
                    *(line for item in discrepancies for line in discrepancy_lines(item)),
                )
            )
        case CommandFailed(artifact, command, code):
            text = f"{REJECTED} {artifact}: `{' '.join(command)}` exited {code}"
        case ToolMissing(artifact, tool):
            text = f"{REJECTED} {artifact}: `{tool}` is not on PATH"
        case NoPublication(detail):
            text = f"{REJECTED} {Artifact.MARKETPLACES.value}: {detail}"
        case UnknownProjectors(lack, detail):
            text = f"{REJECTED} {Artifact.MARKETPLACES.value}: source commit {lack.value}: {detail}"
        case GitFailed(command, detail):
            text = f"{REJECTED} `{' '.join(command)}` failed: {detail}"
    return f"generated: {text}"


def discrepancy_lines(item: Discrepancy) -> list[str]:
    return [
        f"  {item.finding.value} {item.path}",
        *(f"    {line}" for line in item.diff.splitlines()),
    ]


def describe_violation(item: AttributeViolation) -> str:
    detail = f" ({item.value})" if item.value else ""
    return f"generated: {REJECTED} attribute {item.violation.value} {item.path}{detail}"


def registry() -> dict[str, Generator]:
    return {artifact.value: generator(artifact) for artifact in Artifact}


def run_checks(
    root: Path, selected: Sequence[Artifact], executor: Executor
) -> tuple[list[str], bool]:
    names = frozenset({*(artifact.value for artifact in Artifact), RECORDED})
    with scratch(root) as tree:
        if isinstance(tree, GitFailed):
            return [describe(tree, registry())], False
        found = read_inventory(tree, names)
        if isinstance(found, GitFailed):
            return [describe(found, registry())], False
        lines = [describe_violation(item) for item in found.violations]
        lines.append(
            f"generated: {RECORDED}: {len(found.outputs[RECORDED])} files are kept as captured; "
            "no generator reproduces them"
        )
        passed = not found.violations
        for artifact in selected:
            outcome = prove(
                tree, artifact.value, generator(artifact), found.outputs[artifact.value], executor
            )
            lines.append(describe(outcome, registry()))
            passed = passed and isinstance(outcome, Proven)
        return lines, passed


def run_writes(
    root: Path, selected: Sequence[Artifact], executor: Executor
) -> tuple[list[str], bool]:
    lines: list[str] = []
    for artifact in selected:
        chosen = generator(artifact)
        outcome: Outcome = missing(artifact.value, chosen) or Written(artifact.value)
        # `prepare` readies a disposable worktree; the checkout keeps its own environment.
        for command in chosen.write if isinstance(outcome, Written) else ():
            if code := executor(command, cwd=root):
                outcome = CommandFailed(artifact.value, command, code)
                break
        lines.append(describe(outcome, registry()))
        if not isinstance(outcome, Written):
            return lines, False
    return lines, True


def main(
    arguments: Sequence[str] | None = None, root: Path = ROOT, executor: Executor = execute
) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    mode = parser.add_mutually_exclusive_group()
    _ = mode.add_argument(
        "--write", action="store_true", help="run the generators in place instead of proving them"
    )
    _ = mode.add_argument(
        "--replay-publication",
        action="store_true",
        help="the marketplaces generator: write both published trees from their Source-Commit",
    )
    _ = parser.add_argument(
        "artifacts",
        nargs="*",
        choices=[artifact.value for artifact in Artifact],
        metavar="ARTIFACT",
        help=f"any of: {', '.join(artifact.value for artifact in Artifact)}; default all",
    )
    args = parser.parse_args(arguments)
    names: list[str] = args.artifacts
    selected = tuple(Artifact(name) for name in names) or tuple(Artifact)
    if shutil.which("git") is None:
        print(f"generated: {REJECTED} git is not on PATH", flush=True)
        return 1
    if args.replay_publication:
        outcome = replay(root, executor)
        print(describe(outcome, registry()), flush=True)
        return 0 if isinstance(outcome, Written) else 1
    lines, passed = (run_writes if args.write else run_checks)(root, selected, executor)
    for line in lines:
        print(line, flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
