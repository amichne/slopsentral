"""Write `.claude-plugin/` on the default branch with the xchg commit that `tools/xchg.json` pins.

Claude reads `.claude-plugin/marketplace.json` from the default branch when a person adds
`amichne/slopsentral` without a branch. Publish Harnesses puts the bundles on `harness/claude`,
so this marketplace holds no bundle: each entry names the place of its bundle on that branch.
The manifest in the bundle has the version.

    python3 tools/claude_marketplace.py
"""

from __future__ import annotations

import ctypes
import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from xchg_ir import Harness, JsonObject, remote_marketplace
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
    translation,
)

ROOT = Path(__file__).resolve().parent.parent
TREE = ".claude-plugin"
# The flag of each kernel that makes a rename swap its two paths.
LINUX_RENAME_EXCHANGE = 2
LINUX_AT_FDCWD = -100
DARWIN_RENAME_SWAP = 2


def pinned() -> Pinned:
    """The checkout of the pin. An override is refused, because the proof runs the pin."""
    match checkout():
        case Pinned() as xchg:
            return xchg
        case OverrideRepository(home) | OverrideDirectory(home):
            message = f"XCHG_NOT_PINNED: XCHG_HOME selects {home}. Unset it to write {TREE}"
            raise XchgError(message)


def write(document: JsonObject, run: Run, target: Path) -> None:
    """Replace the directory `target` with the one that xchg writes for `document`.

    A finding is a value or a plugin that Claude does not get, so it stops the run before that.
    """
    out = Output(run.repository, run.scratch / "marketplace")
    findings = project_document(Harness.CLAUDE, document, run, out)
    if findings:
        message = f"MARKETPLACE_CHANGED: xchg reports {json.dumps(findings)}"
        raise XchgError(message)
    replace(out.path / TREE, target)


def replace(source: Path, target: Path) -> None:
    """Make `target` a copy of `source`. Each failure leaves the earlier `target` or the whole copy.

    The copy is staged beside `target`, so one rename puts it in place. A killed run can leave the
    stage behind; the next run removes it. Two runs on one `target` must not overlap.
    """
    staged = target.with_name(target.name + ".staged")
    if staged.exists():
        shutil.rmtree(staged)
    try:
        _ = shutil.copytree(source, staged)
        if not target.exists():
            _ = staged.rename(target)
            return
        exchange(staged, target)
    except (OSError, KeyboardInterrupt):
        # The first failure is the one to report. The next run removes what stays here.
        shutil.rmtree(staged, ignore_errors=True)
        raise
    # `staged` now holds the earlier directory.
    shutil.rmtree(staged)


def exchange(staged: Path, target: Path) -> None:
    """Swap two directories in one step of the kernel, so `target` is never absent.

    Python has no call for this. Two renames would leave no `target` if the run stops between them.
    """
    libc = ctypes.CDLL(None, use_errno=True)
    one, other = os.fsencode(staged), os.fsencode(target)
    if sys.platform == "linux":
        status = libc.renameat2(LINUX_AT_FDCWD, one, LINUX_AT_FDCWD, other, LINUX_RENAME_EXCHANGE)
    elif sys.platform == "darwin":
        status = libc.renamex_np(one, other, DARWIN_RENAME_SWAP)
    else:
        raise OSError(errno.ENOTSUP, f"{sys.platform} has no swap of two directories", str(target))
    if status:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(staged), None, str(target))


def main() -> int:
    try:
        xchg = pinned()
        with tempfile.TemporaryDirectory(prefix="slopsentral-marketplace-") as temporary:
            run = prepare(ROOT, Path(temporary).resolve(), xchg)
            with translation():
                document = remote_marketplace(run.frozen.model)
            write(document, run, ROOT / TREE)
    except (XchgError, OSError, subprocess.SubprocessError) as error:
        print(json.dumps({"type": "MARKETPLACE_FAILED", "message": str(error)}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
