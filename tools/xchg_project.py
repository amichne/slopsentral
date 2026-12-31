"""Project one harness through xchg from the validated source graph.

xchg publishes the harnesses listed in `XCHG_HARNESSES`; the native Pkl projector
publishes the rest until each one moves. The xchg commit comes from `tools/xchg.json`,
fetched once into the user cache; `XCHG_HOME` selects a local checkout instead.

    python3 tools/xchg_project.py --source . --harness claude --out <new-directory>

The output directory must not exist. The command prints a JSON report with xchg's
findings: values a host cannot hold.
"""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import project_marketplaces as native
from xchg_ir import HOSTS, ModelError, emit

ROOT = Path(__file__).resolve().parent.parent
PIN = ROOT / "tools/xchg.json"
XCHG_HARNESSES = ("claude",)
USAGE = "Use --source <repo> --harness " + "|".join(XCHG_HARNESSES) + " --out <new-directory>"


class XchgError(Exception):
    """A setup or projection step failed."""


@dataclass(frozen=True)
class Pin:
    """The xchg commit that this repository uses, and the repository that serves it."""

    repository: str
    commit: str


def checkout() -> Path:
    """Return the directory that `XCHG_HOME` names, or else the checkout of `tools/xchg.json`."""
    supplied = os.environ.get("XCHG_HOME")
    if supplied:
        return Path(supplied).resolve(strict=True)
    pin = json.loads(PIN.read_bytes())
    return pinned(Pin(str(pin["repository"]), str(pin["commit"])))


def pinned(pin: Pin) -> Path:
    """Return the cached checkout of `pin`, fetching it on first use.

    Any number of processes can call this at once. Each one stages in its own directory, and
    one rename publishes the whole checkout, so `home` never holds a part of one. A caller never
    deletes another caller's stage. A killed process can leave its stage behind; nothing reads it.
    """
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    home = cache / "slopsentral" / "xchg" / pin.commit
    if home.is_dir():
        return home
    home.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home.parent, prefix=pin.commit + ".") as private:
        stage = Path(private) / "checkout"
        fetch(pin, stage)
        try:
            _ = stage.rename(home)
        except OSError as error:
            # Another caller published first. Its checkout stays, and this stage is discarded.
            if error.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
                raise
    return home


def fetch(pin: Pin, stage: Path) -> None:
    """Create a checkout of `pin` at `stage`, which must not exist."""
    stage.mkdir()
    for command in (
        ["git", "init", "-q"],
        ["git", "fetch", "-q", "--depth", "1", pin.repository, pin.commit],
        ["git", "checkout", "-q", "--detach", "FETCH_HEAD"],
    ):
        _ = subprocess.run(command, cwd=stage, check=True, timeout=120)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=stage, check=True, capture_output=True, text=True
    ).stdout.strip()
    if head != pin.commit:
        message = "The fetched xchg commit differs from the pin"
        raise XchgError(message)


@dataclass(frozen=True)
class Run:
    """One frozen source workspace, the xchg checkout, and a scratch directory."""

    frozen: native.Frozen
    workspace: Path
    home: Path
    scratch: Path


def prepare(repository: Path, scratch: Path) -> Run:
    workspace = scratch / "workspace"
    workspace.mkdir()
    return Run(native.freeze(repository, workspace), workspace, checkout(), scratch)


def launch(home: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """Run one xchg command from the checkout at `home`."""
    return subprocess.run(
        [sys.executable, "-I", str(home / "launch.py"), *arguments],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )


def project(harness: str, run: Run, out: Path) -> list[object]:
    """Write the harness tree to `out` and return xchg's findings."""
    sources = {name: file.data for name, file in run.frozen.files.items()}
    document, generated = emit(harness, run.frozen.model, sources)
    for name, data in generated.items():
        path = run.workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_bytes(data)
    ir_path = run.scratch / (harness + ".ir.json")
    _ = ir_path.write_text(json.dumps(document, indent=2) + "\n")
    result = launch(
        run.home,
        *("project", "--to", HOSTS[harness], "--ir", str(ir_path)),
        *("--source", str(run.workspace), "--out", str(out)),
    )
    if result.returncode:
        message = f"xchg rejected {harness}: {result.stderr.strip()}"
        raise XchgError(message)
    findings: list[object] = json.loads(result.stdout)["findings"]
    return findings


def main(argv: list[str]) -> int:
    options = dict(zip(argv[::2], argv[1::2], strict=False))
    if (
        len(argv) % 2
        or set(options) != {"--source", "--harness", "--out"}
        or options["--harness"] not in XCHG_HARNESSES
    ):
        print(USAGE, file=sys.stderr)
        return 2
    repository = Path(options["--source"]).resolve(strict=True)
    out = Path(options["--out"]).absolute()
    if out.exists():
        print(json.dumps({"type": "XCHG_FAILED", "message": f"{out} exists"}), file=sys.stderr)
        return 1
    try:
        with tempfile.TemporaryDirectory(prefix="slopsentral-xchg-") as temporary:
            run = prepare(repository, Path(temporary).resolve())
            findings = project(options["--harness"], run, out)
    except (
        XchgError,
        ModelError,
        native.ProjectionError,
        OSError,
        subprocess.SubprocessError,
    ) as error:
        print(json.dumps({"type": "XCHG_FAILED", "message": str(error)}), file=sys.stderr)
        return 1
    report = {"type": "XCHG_PROJECTED", "harness": options["--harness"], "findings": findings}
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
