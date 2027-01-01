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
    if target.exists():
        shutil.rmtree(target)
    _ = shutil.copytree(out.path / TREE, target)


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
