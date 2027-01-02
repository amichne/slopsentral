"""Write `.claude-plugin/` on the default branch with the xchg commit that `tools/xchg.json` pins.

Claude reads `.claude-plugin/marketplace.json` from the default branch when a person adds
`amichne/slopsentral` without a branch. Publish Harnesses puts the bundles on `harness/claude`,
so this marketplace holds no bundle: each entry names the place of its bundle on that branch.
The manifest in the bundle has the version.

    python3 tools/claude_marketplace.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from xchg_ir import Harness
from xchg_project import (
    Output,
    OverrideDirectory,
    OverrideRepository,
    Pinned,
    Run,
    XchgError,
    checkout,
    prepare,
    project_document,
    render,
)

ROOT = Path(__file__).resolve().parent.parent
TREE = ".claude-plugin"
# Where Publish Harnesses puts the Claude bundles.
BUNDLES = (
    *("--bundles-url", "https://github.com/amichne/slopsentral.git"),
    *("--bundles-ref", "harness/claude"),
)


def pinned() -> Pinned:
    """The checkout of the pin. An override is refused, because the proof runs the pin."""
    match checkout():
        case Pinned() as xchg:
            return xchg
        case OverrideRepository(home) | OverrideDirectory(home):
            message = f"XCHG_NOT_PINNED: XCHG_HOME selects {home}. Unset it to write {TREE}"
            raise XchgError(message)


def project_catalog(run: Run, out: Output) -> None:
    """Have xchg write the catalog and its lock to `out`, from the IR of the Claude bundles.

    xchg reports what it reports for the bundles, and `xchg_check.py` holds those findings. The
    document has no `provenance`, because a commit time would be stale in a tree that is committed
    with its source.
    """
    document, _ = render(Harness.CLAUDE, run.frozen)
    del document["provenance"]
    _ = project_document(Harness.CLAUDE, document, run, out, *BUNDLES)


def write(run: Run, place: Place) -> Outcome:
    """Put the directory that xchg writes for the source of `run` at `place`."""
    out = Output(run.repository, run.scratch / "marketplace")
    project_catalog(run, out)
    return install(out.path / TREE, place)


@dataclass(frozen=True)
class Absent:
    """No directory is at `target`, and no earlier run left one beside it."""

    target: Path


@dataclass(frozen=True)
class Present:
    """A whole directory is at `target`, and no earlier run left one beside it."""

    target: Path


type Place = Absent | Present


@dataclass(frozen=True)
class Written:
    """The new directory is at its place, and nothing is beside it."""


@dataclass(frozen=True)
class WrittenBesidePrevious:
    """The new directory is at its place. `previous` stays beside it until the next run."""

    previous: Path
    reason: OSError


type Outcome = Written | WrittenBesidePrevious


class Found(Enum):
    """Which of the target and the previous directory exist when a run starts."""

    NEITHER = auto()
    TARGET = auto()
    PREVIOUS = auto()
    BOTH = auto()


def staged(target: Path) -> Path:
    """Where the new directory is until it is complete."""
    return target.with_name(target.name + ".staged")


def previous(target: Path) -> Path:
    """Where the earlier directory is until the new one is at `target`."""
    return target.with_name(target.name + ".previous")


def find(target: Path) -> Found:
    if target.exists():
        return Found.BOTH if previous(target).exists() else Found.TARGET
    return Found.PREVIOUS if previous(target).exists() else Found.NEITHER


def recover(target: Path) -> Place:
    """Finish or undo what a stopped run left, so that nothing stays beside `target`.

    A run that stops between its two renames leaves no `target`. The earlier directory returns.
    """
    place = settle(target, find(target))
    if staged(target).exists():
        shutil.rmtree(staged(target))
    return place


def settle(target: Path, found: Found) -> Place:
    match found:
        case Found.NEITHER:
            return Absent(target)
        case Found.TARGET:
            return Present(target)
        case Found.PREVIOUS:
            return Present(previous(target).rename(target))
        case Found.BOTH:
            shutil.rmtree(previous(target))
            return Present(target)


def install(source: Path, place: Place) -> Outcome:
    """Put a copy of `source` at `place`.

    A failure leaves the earlier directory or the whole new one. A killed run can also leave no
    directory there; the next `recover` returns the earlier one. Two runs must not overlap.
    """
    stage = staged(place.target)
    try:
        _ = shutil.copytree(source, stage)
        match place:
            case Absent(target):
                _ = stage.rename(target)
                return Written()
            case Present(target):
                _ = target.rename(previous(target))
                _ = stage.rename(target)
    except (OSError, KeyboardInterrupt):
        # The first failure is the one to report. If this recovery fails too, the next run repeats it.
        with suppress(OSError):
            _ = recover(place.target)
        raise
    try:
        shutil.rmtree(previous(target))
    except OSError as error:
        return WrittenBesidePrevious(previous(target), error)
    return Written()


def report(outcome: Outcome) -> None:
    """Name a directory that stays. The write succeeded, so this is no failure."""
    match outcome:
        case Written():
            pass
        case WrittenBesidePrevious(left, reason):
            line = {"type": "PREVIOUS_NOT_REMOVED", "path": str(left), "message": str(reason)}
            print(json.dumps(line), file=sys.stderr)


def main() -> int:
    try:
        place = recover(ROOT / TREE)
        xchg = pinned()
        with tempfile.TemporaryDirectory(prefix="slopsentral-marketplace-") as temporary:
            run = prepare(ROOT, Path(temporary).resolve(), xchg)
            report(write(run, place))
    except (XchgError, OSError, subprocess.SubprocessError) as error:
        print(json.dumps({"type": "MARKETPLACE_FAILED", "message": str(error)}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
