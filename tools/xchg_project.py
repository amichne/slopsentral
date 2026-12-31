"""Project one harness through xchg from the validated source graph.

xchg publishes the harnesses listed in `XCHG_HARNESSES`; the native Pkl projector
publishes the rest until each one moves. The xchg commit comes from `tools/xchg.json`,
fetched once into the user cache; `XCHG_HOME` selects a local checkout instead.

    python3 tools/xchg_project.py --source . --harness claude --out <new-directory>

The output directory must not exist. The command prints a JSON report with xchg's
findings: values a host cannot hold.
"""

from __future__ import annotations

import json
import os
import shutil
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


def checkout() -> Path:
    """Return an xchg checkout at the pinned commit, fetching it on first use."""
    supplied = os.environ.get("XCHG_HOME")
    if supplied:
        return Path(supplied).resolve(strict=True)
    pin = json.loads(PIN.read_bytes())
    commit, repository = str(pin["commit"]), str(pin["repository"])
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    home = cache / "slopsentral" / "xchg" / commit
    if (home / "launch.py").is_file():
        return home
    stage = home.with_name(commit + ".partial")
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    for command in (
        ["git", "init", "-q"],
        ["git", "fetch", "-q", "--depth", "1", repository, commit],
        ["git", "checkout", "-q", "--detach", "FETCH_HEAD"],
    ):
        _ = subprocess.run(command, cwd=stage, check=True, timeout=120)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=stage, check=True, capture_output=True, text=True
    ).stdout.strip()
    if head != commit:
        message = "The fetched xchg commit differs from the pin"
        raise XchgError(message)
    _ = stage.rename(home)
    return home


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
