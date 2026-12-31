"""Write `tools/governs-grammar.json` from the xchg commit that `tools/xchg.json` pins.

xchg defines which regular expressions a `governs` entry may use. The source validator runs in
Node alone and must refuse the others before a projection starts, so it reads xchg's own
expressions and limits from this file. `XCHG_HOME` selects a local checkout instead of the pin.

    python3 tools/governs_grammar.py
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

from xchg_project import checkout

if TYPE_CHECKING:
    import re

OUTPUT = Path(__file__).resolve().parent / "governs-grammar.json"


class Governs(Protocol):
    """What `xchg.governs` defines the portable subset with."""

    PORTABLE: re.Pattern[str]
    TOKEN: re.Pattern[str]
    UNBOUNDED: re.Pattern[str]
    VARIABLE: re.Pattern[str]
    PRINTABLE: re.Pattern[str]
    LIMITS: dict[str, int]
    LONGEST: int


def main() -> int:
    sys.path.insert(0, str(checkout() / "src"))
    governs = cast("Governs", cast("object", importlib.import_module("xchg.governs")))
    grammar = {
        "portable": governs.PORTABLE.pattern,
        "token": governs.TOKEN.pattern,
        "unbounded": governs.UNBOUNDED.pattern,
        "variable": governs.VARIABLE.pattern,
        "printable": governs.PRINTABLE.pattern,
        "limits": governs.LIMITS,
        "longest": governs.LONGEST,
    }
    _ = OUTPUT.write_text(json.dumps(grammar, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
