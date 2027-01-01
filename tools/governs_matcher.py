"""Write the `governs` search of the pinned xchg as modules beside the hook scripts.

A hook of an installed plugin has no xchg checkout, and another search could find another skill
than xchg does. So the hook runs the code of xchg itself: `xchg_governs.py` and each xchg module
that it imports, from the commit that `tools/xchg.json` pins. Only the names of the modules
differ, because a hook script imports the files beside it. The command stops when `XCHG_HOME`
selects another checkout.

    python3 tools/governs_matcher.py
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

from governs_grammar import pinned_home
from xchg_project import XchgError, checkout

OUTPUT = Path(__file__).resolve().parent.parent / "source/hooks"
ENTRY = "governs"
IMPORT = re.compile(r"^(\s*from )xchg\.(\w+)(?= import )", re.MULTILINE)
HEADER = "# Written by tools/governs_matcher.py from src/xchg/{name}.py of the pinned xchg.\n"


class UnsupportedImportError(XchgError):
    """A module imports xchg in a form that the copy beside a hook script cannot keep."""


def renamed(name: str, text: str) -> tuple[str, frozenset[str]]:
    """The copy of one xchg module, and the xchg modules that it imports."""
    copy = IMPORT.sub(r"\1xchg_\2", text)
    for node in ast.walk(ast.parse(copy)):
        match node:
            case ast.Import(names=aliases):
                imported = [alias.name for alias in aliases]
            case ast.ImportFrom(module=module, level=level):
                imported = ["." * level + (module or "")]
            case _:
                continue
        for path in imported:
            if path.startswith(".") or path.partition(".")[0] == "xchg":
                message = (
                    f"UNSUPPORTED_IMPORT: src/xchg/{name}.py line {node.lineno} imports {path}"
                )
                raise UnsupportedImportError(message)
    return HEADER.format(name=name) + copy, frozenset(found[2] for found in IMPORT.finditer(text))


def copies(home: Path) -> dict[str, str]:
    """Each file to write, by its name: `ENTRY` and what it imports, directly or not."""
    written: dict[str, str] = {}
    waiting = [ENTRY]
    while waiting:
        name = waiting.pop()
        if f"xchg_{name}.py" not in written:
            text = (home / "src/xchg" / f"{name}.py").read_text(encoding="utf-8")
            written[f"xchg_{name}.py"], needed = renamed(name, text)
            waiting.extend(sorted(needed))
    return written


def main() -> int:
    try:
        written = copies(pinned_home(checkout()))
    except (XchgError, OSError) as error:
        print(json.dumps({"type": "MATCHER_FAILED", "message": str(error)}), file=sys.stderr)
        return 1
    for name, text in written.items():
        _ = (OUTPUT / name).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
