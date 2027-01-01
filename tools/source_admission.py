"""Admit one state of a source repository: its files, its current evidence, and its source graph.

`freeze` copies the admitted files to a workspace, and a projection reads only that copy. It
refuses a link, a file that is not regular, a graph that `tools/source-admission.mjs` does not
accept, and a repository that changes while it is read.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import selectors
import stat
import subprocess
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from time import gmtime, monotonic, strftime

from xchg_ir import record, records, string, strings

RESOLVER = Path(__file__).resolve().parent / "source-admission.mjs"
IGNORED = {
    ".git",
    ".gradle",
    ".idea",
    "__pycache__",
    ".ruff_cache",
    ".pytest_cache",
    "build",
    "dist",
    "target",
}
UNSUPPORTED_GRAPH = 2
MAX_OUTPUT = 32 * 1024 * 1024


class Refusal(StrEnum):
    UNSAFE_PATH = "UNSAFE_PATH"
    SOURCE_REJECTED = "SOURCE_REJECTED"
    UNSUPPORTED_SOURCE = "UNSUPPORTED_SOURCE"
    INPUT_CHANGED = "INPUT_CHANGED"


class SourceError(Exception):
    """The repository is not a source that a projection can read."""

    refusal: Refusal

    def __init__(self, refusal: Refusal, message: str) -> None:
        super().__init__(f"{refusal}: {message}")
        self.refusal = refusal


@dataclass(frozen=True)
class File:
    data: bytes
    mode: int

    def write(self, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            _ = stream.write(self.data)
        target.chmod(self.mode)


def relative(path: str) -> str:
    if "\\" in path or "\0" in path or any(part in {"", ".", ".."} for part in path.split("/")):
        message = f"unsafe relative path {path!r}"
        raise ValueError(message)
    return path


def read_file(path: Path) -> File:
    mode = path.stat().st_mode
    if not stat.S_ISREG(mode):
        raise SourceError(Refusal.UNSAFE_PATH, "Source contains a non-regular resource")
    return File(path.read_bytes(), mode & 0o777)


def snapshot(repository: Path) -> dict[str, File]:
    source = repository / "source"
    if source.is_symlink() or not source.is_dir():
        raise SourceError(Refusal.UNSAFE_PATH, "A required directory is missing or indirect")
    files: dict[str, File] = {}

    def walk(folder: Path) -> None:
        for child in folder.iterdir():
            if child.is_symlink():
                raise SourceError(Refusal.UNSAFE_PATH, "Source contains a symbolic link")
            if child.is_dir():
                if child.name not in IGNORED:
                    walk(child)
            elif not (child.is_file() and child.suffix == ".pyc"):
                files[child.relative_to(repository).as_posix()] = read_file(child)

    walk(source)
    return files


def source_sha(files: dict[str, File]) -> str:
    """The identity of the source in each lock: every path below `source/` and its bytes."""
    digest = hashlib.sha1(usedforsecurity=False)
    for name in sorted(files):
        digest.update(name.removeprefix("source/").encode() + b"\0")
        digest.update(files[name].data + b"\0")
    return digest.hexdigest()


def capture(command: list[str], timeout: int) -> subprocess.CompletedProcess[bytes]:
    """Drain both pipes with finite time and size limits, including a child that never exits."""
    deadline = monotonic() + timeout
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            if child.stdout is None or child.stderr is None:
                raise subprocess.SubprocessError
            out, err = child.stdout.fileno(), child.stderr.fileno()
            buffers = {out: bytearray(), err: bytearray()}
            with selectors.DefaultSelector() as streams:
                for fd in buffers:
                    _ = streams.register(fd, selectors.EVENT_READ)
                while streams.get_map():
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(command, timeout)
                    for key, _event in streams.select(remaining):
                        chunk = os.read(key.fd, 65_536)
                        if not chunk:
                            _ = streams.unregister(key.fd)
                            continue
                        buf = buffers[key.fd]
                        if len(buf) + len(chunk) > MAX_OUTPUT:
                            raise subprocess.SubprocessError
                        buf.extend(chunk)
            code = child.wait(timeout=max(0, deadline - monotonic()))
        finally:
            if child.poll() is None:
                child.kill()
    return subprocess.CompletedProcess(command, code, bytes(buffers[out]), bytes(buffers[err]))


def resolve(operation: str, frozen: Path, repository: Path) -> object:
    """Run one operation of the resolver: the `evidence` paths, or the source `graph`."""
    result = capture(["node", str(RESOLVER), operation, str(frozen), str(repository)], 60)
    if result.returncode == UNSUPPORTED_GRAPH:
        raise SourceError(
            Refusal.UNSUPPORTED_SOURCE, "Only repository-local source and assets are supported"
        )
    if result.returncode:
        raise SourceError(Refusal.SOURCE_REJECTED, "The authored source did not pass validation")
    return json.loads(result.stdout)


def evidence_at(repository: Path, names: tuple[str, ...]) -> dict[str, File]:
    result: dict[str, File] = {}
    for name in names:
        path = (repository / name).resolve(strict=True)
        if not path.is_relative_to(repository):
            raise SourceError(Refusal.SOURCE_REJECTED, "Current evidence escaped the repository")
        result[name] = read_file(path)
    return result


def imported(script: str, files: dict[str, File]) -> set[str]:
    """The top-level modules that the Python file at `script` imports, wherever a statement is.

    A relative import is left out: a script is in no package, so Python refuses that import.
    """
    try:
        tree = ast.parse(files[script].data, script)
    except (SyntaxError, ValueError) as error:
        raise SourceError(Refusal.SOURCE_REJECTED, f"Cannot parse {script}: {error}") from error
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module is not None:
            names.add(node.module)
    return {name.partition(".")[0] for name in names}


def with_modules(script: str, files: dict[str, File]) -> set[str]:
    """`script` and each module beside it that it imports, directly or through another one."""
    folder = script.rpartition("/")[0]
    found: set[str] = set()
    waiting = [script]
    while waiting:
        path = waiting.pop()
        if path in files and path not in found:
            found.add(path)
            waiting.extend(f"{folder}/{name}.py" for name in imported(path, files))
    return found


def hook_files(ref: dict[str, object], files: dict[str, File]) -> list[str]:
    """The scripts that a hook's commands name, with what each one needs beside it.

    That is its lock, its JSON data, and the modules that a Python script imports.
    """
    events = record(record(record(ref["hook"])["adapter"])["hooks"])
    paths: set[str] = set()
    for groups in events.values():
        for group in records(groups):
            for command in records(group["hooks"]):
                for name in re.findall(r"\bhooks/[A-Za-z0-9_.-]+", string(command["command"])):
                    paths.add(name)
                    if "source/" + name + ".lock" in files:
                        paths.add(name + ".lock")
                    if name.endswith(".py"):
                        modules = with_modules("source/" + name, files)
                        paths.update(module.removeprefix("source/") for module in modules)
                    prefix = "source/" + name.rpartition(".")[0] + "."
                    paths.update(
                        key.removeprefix("source/")
                        for key in files
                        if key.startswith(prefix)
                        and key.endswith(".json")
                        and not key.endswith(".hook.json")
                    )
    return sorted(paths)


@dataclass(frozen=True)
class Frozen:
    files: dict[str, File]
    evidence: dict[str, File]
    model: dict[str, object]

    def confirm(self, repository: Path) -> None:
        try:
            if (
                snapshot(repository) == self.files
                and evidence_at(repository, tuple(self.evidence)) == self.evidence
            ):
                return
        except (OSError, RuntimeError, SourceError):
            pass
        raise SourceError(
            Refusal.INPUT_CHANGED, "Source or current routing evidence changed during admission"
        )


def freeze(repository: Path, workspace: Path) -> Frozen:
    files = snapshot(repository)
    for name, file in files.items():
        file.write(workspace / relative(name))
    paths = strings(resolve("evidence", workspace, repository))
    evidence = evidence_at(repository, tuple(relative(path) for path in paths))
    for name, file in evidence.items():
        file.write(workspace / name)
    model = record(resolve("graph", workspace, repository))
    for plugin in records(model["plugins"]):
        for ref in records(plugin["references"]):
            if ref["type"] == "HOOK":
                ref["supportFiles"] = hook_files(ref, files)
    stamp = subprocess.run(
        ["git", "show", "-s", "--date=raw", "--format=%cd", "HEAD"],
        cwd=repository,
        capture_output=True,
        check=True,
        text=True,
        timeout=10,
    )
    model.update(generatedAt=commit_time(stamp.stdout), sourceSha=source_sha(files))
    result = Frozen(files, evidence, model)
    result.confirm(repository)
    return result


def commit_time(stamp: str) -> str:
    """Format a raw committer date as strict ISO 8601 with `Z` for a zero offset.

    `--date=raw` prints the same epoch and offset on every git version. `%cI` prints a zero offset
    as `Z` on current git but as `+00:00` on older releases, so the lock's bytes would depend on
    the git that projected them.
    """
    found = re.fullmatch(r"(\d+) ([+-])(\d{2})(\d{2})", stamp.strip())
    if found is None:
        raise ValueError(stamp)
    seconds, sign, hours, minutes = found.groups()
    offset = int(hours) * 3600 + int(minutes) * 60
    local = gmtime(int(seconds) + (-offset if sign == "-" else offset))
    zone = "Z" if offset == 0 else f"{sign}{hours}:{minutes}"
    return strftime("%Y-%m-%dT%H:%M:%S", local) + zone
