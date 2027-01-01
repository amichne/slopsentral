"""Project one harness through xchg from the validated source graph.

xchg publishes the harnesses listed in `XCHG_HARNESSES`; the native Pkl projector
publishes the rest until each one moves. The xchg commit comes from `tools/xchg.json`,
fetched once into the user cache; `XCHG_HOME` selects a local checkout instead.

    python3 tools/xchg_project.py --source . --harness claude --out <new-directory>

The output directory must not exist. Its parent must exist, and it must be outside the source
repository. The command prints a JSON report with xchg's
findings: values a host cannot hold. Its `xchg` field names the pinned commit or the override.

    python3 tools/xchg_project.py --projector-of codex

This form prints the path of the projector that publishes one harness, from the repository root.
"""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

import project_marketplaces as native
from projection.materialize import TREES
from xchg_ir import HOSTS, JsonObject, emit, items, record, string

ROOT = Path(__file__).resolve().parent.parent
PIN = ROOT / "tools/xchg.json"
XCHG_HARNESSES = ("codex", "github-copilot", "amp", "claude")
# Each variable makes Git use another repository than the one in its working directory.
REDIRECTS = frozenset(
    {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY"}
)
USAGE = (
    "Use --source <repo> --harness "
    + "|".join(XCHG_HARNESSES)
    + " --out <new-directory>, or --projector-of <harness>"
)


class XchgError(Exception):
    """A setup or projection step failed."""


class Projector(StrEnum):
    """The command that publishes a harness, as a path from the repository root."""

    NATIVE = "tools/project_marketplaces.py"
    XCHG = "tools/xchg_project.py"


class HarnessOwnerError(Exception):
    """The projector lists name a harness twice, or no list names it."""


def projector_of(harness: str) -> Projector:
    """The one projector whose list names `harness`: `XCHG_HARNESSES`, or the native `TREES`."""
    match (harness in XCHG_HARNESSES, harness in TREES):
        case (True, False):
            return Projector.XCHG
        case (False, True):
            return Projector.NATIVE
        case (True, True):
            message = f"HARNESS_WITH_TWO_PROJECTORS: {harness}"
            raise HarnessOwnerError(message)
        case (False, False):
            message = f"HARNESS_WITHOUT_PROJECTOR: {harness}"
            raise HarnessOwnerError(message)


@dataclass(frozen=True)
class Pin:
    """The xchg commit that this repository uses, and the repository that serves it."""

    repository: str
    commit: str


@dataclass(frozen=True)
class Pinned:
    """The cached checkout of the pin: its HEAD is `commit`, and Git finds no change in it."""

    home: Path
    commit: str


@dataclass(frozen=True)
class OverrideRepository:
    """The repository that `XCHG_HOME` names. Its files can differ from the commit `head`."""

    home: Path
    head: str


@dataclass(frozen=True)
class OverrideDirectory:
    """The directory that `XCHG_HOME` names. It is not a repository, so no commit names it."""

    home: Path


type Override = OverrideRepository | OverrideDirectory
type Checkout = Pinned | Override


def describe(xchg: Checkout) -> dict[str, str]:
    """The `xchg` field of each report: which xchg ran."""
    match xchg:
        case Pinned(commit=commit):
            return {"type": "PINNED", "commit": commit}
        case OverrideRepository(home, head):
            return {"type": "OVERRIDE", "directory": str(home), "head": head}
        case OverrideDirectory(home):
            return {"type": "OVERRIDE_WITHOUT_COMMIT", "directory": str(home)}


def checkout() -> Checkout:
    """Return the override that `XCHG_HOME` names, or else the checkout of `tools/xchg.json`."""
    supplied = os.environ.get("XCHG_HOME")
    return override(directory("XCHG_HOME", supplied)) if supplied else pinned(read_pin())


def directory(name: str, supplied: str) -> Path:
    """The existing directory that the caller supplied as `name`; a link to one is followed."""
    path = Path(supplied)
    if not path.is_dir():
        message = f"NOT_A_DIRECTORY: {name} {supplied}"
        raise XchgError(message)
    return path.resolve()


def read_pin() -> Pin:
    try:
        pin = record(json.loads(PIN.read_bytes()))
        return Pin(string(pin["repository"]), string(pin["commit"]))
    except (KeyError, ValueError) as error:
        message = f"PIN_MALFORMED: {PIN}: {error!r}"
        raise XchgError(message) from error


def override(home: Path) -> Override:
    if (home / ".git").exists():
        return OverrideRepository(home, git(home, "rev-parse", "HEAD"))
    return OverrideDirectory(home)


def pinned(pin: Pin) -> Pinned:
    """Return the cached checkout of `pin`, fetching it on first use.

    Any number of processes can call this at once. Each one stages in its own directory, and
    one rename publishes the whole checkout, so `home` never holds a part of one. A caller never
    deletes another caller's stage. A killed process can leave its stage behind; nothing reads it.

    A cached directory that is not the pin stops the caller. Another process can be running from
    that directory, so replacing it is left to the user.
    """
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    home = cache / "slopsentral" / "xchg" / pin.commit
    if not home.is_dir():
        publish(pin, home)
    difference = unpinned(pin, home)
    if difference is not None:
        message = f"CACHE_NOT_PINNED: {home} {difference}. Remove it to fetch {pin.commit} again"
        raise XchgError(message)
    return Pinned(home, pin.commit)


def publish(pin: Pin, home: Path) -> None:
    """Make `home` a whole checkout of `pin`, from this caller or from one that was faster."""
    home.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home.parent, prefix=pin.commit + ".") as private:
        stage = Path(private) / "checkout"
        stage.mkdir()
        _ = git(stage, "init", "-q")
        _ = git(stage, "fetch", "-q", "--depth", "1", pin.repository, pin.commit)
        _ = git(stage, "checkout", "-q", "--detach", "FETCH_HEAD")
        difference = unpinned(pin, stage)
        if difference is not None:
            message = f"The fetched xchg checkout {difference}"
            raise XchgError(message)
        try:
            _ = stage.rename(home)
        except OSError as error:
            # Another caller published first. Its checkout stays, and this stage is discarded.
            if error.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
                raise


def unpinned(pin: Pin, home: Path) -> str | None:
    """How the checkout at `home` differs from `pin`, or `None` when it does not."""
    if not (home / ".git").exists():
        return "is not a Git repository"
    head = git(home, "rev-parse", "HEAD")
    if head != pin.commit:
        return f"is at commit {head}"
    changed = git(home, "status", "--porcelain", "--untracked-files=all")
    return "has changed files: " + ", ".join(changed.splitlines()) if changed else None


def git(home: Path, *arguments: str) -> str:
    """Run Git on the repository at `home`, and never on one that a variable or a parent names.

    Git can print a path with bytes that are not UTF-8; they stay in the output as escapes.
    """
    environment = {name: value for name, value in os.environ.items() if name not in REDIRECTS}
    environment["GIT_CEILING_DIRECTORIES"] = str(home.parent.resolve())
    environment["GIT_OPTIONAL_LOCKS"] = "0"
    result = subprocess.run(
        ["git", *arguments],
        cwd=home,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        errors="backslashreplace",
        check=False,
        timeout=120,
    )
    if result.returncode:
        message = f"git {arguments[0]} failed in {home}: {result.stderr.strip()}"
        raise XchgError(message)
    return result.stdout.rstrip()


@dataclass(frozen=True)
class Run:
    """One source repository and its frozen workspace, the xchg checkout, and a scratch directory."""

    repository: Path
    frozen: native.Frozen
    workspace: Path
    xchg: Checkout
    scratch: Path


def prepare(repository: Path, scratch: Path, xchg: Checkout) -> Run:
    workspace = scratch / "workspace"
    workspace.mkdir()
    return Run(repository, freeze(repository, workspace), workspace, xchg, scratch)


def freeze(repository: Path, workspace: Path) -> native.Frozen:
    """Freeze the source graph. The failures are those that the native `project` expects of it."""
    try:
        return native.freeze(repository, workspace)
    except native.ProjectionError as error:
        _, code = error.failure.value
        message = f"{code}: {error.message}"
        raise XchgError(message) from error
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        message = f"SOURCE_REJECTED: {error!r}"
        raise XchgError(message) from error


def render(harness: str, frozen: native.Frozen) -> tuple[JsonObject, dict[str, bytes]]:
    """Emit the IR of one harness. A graph that the emitter cannot read is a rejected source."""
    sources = {name: file.data for name, file in frozen.files.items()}
    try:
        return emit(harness, frozen.model, sources)
    except KeyError as error:
        message = f"SOURCE_REJECTED: the source graph has no {error}"
        raise XchgError(message) from error
    except ValueError as error:
        message = f"SOURCE_REJECTED: {error}"
        raise XchgError(message) from error


def launch(home: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """Run one xchg command from the checkout at `home`.

    A byte that is not UTF-8 stays in the output as an escape that JSON does not have.
    """
    return subprocess.run(
        [sys.executable, "-I", str(home / "launch.py"), *arguments],
        capture_output=True,
        encoding="utf-8",
        errors="backslashreplace",
        check=False,
        timeout=300,
    )


class Output:
    """A path that a run may create: nothing is there, and it is outside the source repository.

    The constructor is the only way to get one, and it refuses every other path by name.
    `path` has no link and no `..` in it, so the path that it checks is the path that xchg writes.
    """

    path: Final[Path]

    def __init__(self, repository: Path, requested: Path) -> None:
        absolute = requested.absolute()
        target = directory("the parent of --out", str(absolute.parent)) / absolute.name
        if target.is_relative_to(repository.resolve()):
            message = f"OUTPUT_INSIDE_SOURCE: {requested} is in the source repository {repository}"
            raise XchgError(message)
        if target.exists() or target.is_symlink():
            message = f"OUTPUT_EXISTS: {requested}"
            raise XchgError(message)
        self.path = target


def project(harness: str, run: Run, out: Path) -> list[object]:
    """Parse `out` as an `Output`, write the harness tree there, and return xchg's findings."""
    return write(harness, run, Output(run.repository, out))


def write(harness: str, run: Run, out: Output) -> list[object]:
    """Write the harness tree to `out` and return xchg's findings."""
    document, generated = render(harness, run.frozen)
    for name, data in generated.items():
        path = run.workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_bytes(data)
    ir_path = run.scratch / (harness + ".ir.json")
    _ = ir_path.write_text(json.dumps(document, indent=2) + "\n")
    result = launch(
        run.xchg.home,
        *("project", "--to", HOSTS[harness], "--ir", str(ir_path)),
        *("--source", str(run.workspace), "--out", str(out.path)),
    )
    if result.returncode:
        message = f"xchg rejected {harness}: {result.stderr.strip()}"
        raise XchgError(message)
    return read_findings(result.stdout)


def read_findings(report: str) -> list[object]:
    """The findings in the report that xchg prints after it writes a tree."""
    try:
        return items(record(json.loads(report))["findings"])
    except (KeyError, ValueError) as error:
        message = f"XCHG_REPORT_MALFORMED: {error!r}"
        raise XchgError(message) from error


def failed(ran: dict[str, object], error: Exception) -> int:
    print(json.dumps({"type": "XCHG_FAILED", **ran, "message": str(error)}), file=sys.stderr)
    return 1


def answer(harness: str) -> int:
    """Print the projector of `harness` for a caller that is not written in Python."""
    try:
        projector = projector_of(harness)
    except HarnessOwnerError as error:
        return failed({}, error)
    print(projector)
    return 0


def main(argv: list[str]) -> int:
    options = dict(zip(argv[::2], argv[1::2], strict=False))
    if len(argv) % 2 == 0 and options.keys() == {"--projector-of"}:
        return answer(options["--projector-of"])
    if (
        len(argv) % 2
        or set(options) != {"--source", "--harness", "--out"}
        or options["--harness"] not in XCHG_HARNESSES
    ):
        print(USAGE, file=sys.stderr)
        return 2
    ran: dict[str, object] = {}
    try:
        repository = directory("--source", options["--source"])
        out = Output(repository, Path(options["--out"]))
        xchg = checkout()
        ran = {"xchg": describe(xchg)}
        with tempfile.TemporaryDirectory(prefix="slopsentral-xchg-") as temporary:
            run = prepare(repository, Path(temporary).resolve(), xchg)
            findings = write(options["--harness"], run, out)
    except (XchgError, OSError, subprocess.SubprocessError) as error:
        return failed(ran, error)
    report = {
        "type": "XCHG_PROJECTED",
        **ran,
        "harness": options["--harness"],
        "findings": findings,
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
