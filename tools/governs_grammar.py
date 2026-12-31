"""Write `tools/governs-grammar.json` from the xchg commit that `tools/xchg.json` pins.

xchg defines which regular expressions a `governs` entry may use. The source validator runs in
Node alone and must refuse the others before a projection starts, so it reads xchg's own
expressions and limits from this file. The file describes the pin, so the command stops when
`XCHG_HOME` selects another checkout.

    python3 tools/governs_grammar.py
"""

from __future__ import annotations

import importlib
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, TypeGuard

from xchg_project import (
    Checkout,
    OverrideDirectory,
    OverrideRepository,
    Pinned,
    XchgError,
    checkout,
)

if TYPE_CHECKING:
    from types import ModuleType

OUTPUT = Path(__file__).resolve().parent / "governs-grammar.json"


class UnpinnedError(XchgError):
    """`XCHG_HOME` selects a checkout that is not the pin."""


class AttributeKindError(XchgError):
    """A module of the xchg checkout lacks an attribute, or has one of another type."""

    def __init__(self, module: ModuleType, name: str, kind: str) -> None:
        super().__init__(f"UNEXPECTED_ATTRIBUTE: {module.__name__}.{name} is not {kind}")


@dataclass(frozen=True)
class Grammar:
    """What `xchg.governs` defines the portable subset with; each field is a key of the file."""

    portable: str
    token: str
    unbounded: str
    variable: str
    printable: str
    limits: dict[str, int]
    longest: int


def attribute[T](module: ModuleType, name: str, kind: type[T]) -> T:
    """Read an attribute of a module that no type checker sees, because its path is not fixed."""
    value: object = getattr(module, name, None)
    if not isinstance(value, kind):
        raise AttributeKindError(module, name, kind.__name__)
    return value


def expression(module: ModuleType, name: str) -> str:
    """The source of a compiled text pattern."""
    value = attribute(module, name, object)
    source: object = getattr(value, "pattern", None)
    if isinstance(value, re.Pattern) and isinstance(source, str):
        return source
    raise AttributeKindError(module, name, "a text pattern")


def is_dict(value: object) -> TypeGuard[dict[object, object]]:
    return isinstance(value, dict)


def counts(module: ModuleType, name: str) -> dict[str, int]:
    value = attribute(module, name, object)
    if is_dict(value):
        found = {key: n for key, n in value.items() if isinstance(key, str) and isinstance(n, int)}
        if len(found) == len(value):
            return found
    raise AttributeKindError(module, name, "a dict of str to int")


def read(governs: ModuleType) -> Grammar:
    return Grammar(
        portable=expression(governs, "PORTABLE"),
        token=expression(governs, "TOKEN"),
        unbounded=expression(governs, "UNBOUNDED"),
        variable=expression(governs, "VARIABLE"),
        printable=expression(governs, "PRINTABLE"),
        limits=counts(governs, "LIMITS"),
        longest=attribute(governs, "LONGEST", int),
    )


def pinned_home(xchg: Checkout) -> Path:
    """The directory of the pin. An override is refused: the file would not describe the pin."""
    match xchg:
        case Pinned(home):
            return home
        case OverrideRepository(home) | OverrideDirectory(home):
            message = f"XCHG_NOT_PINNED: XCHG_HOME selects {home}. Unset it to write {OUTPUT.name}"
            raise UnpinnedError(message)


def main() -> int:
    try:
        sys.path.insert(0, str(pinned_home(checkout()) / "src"))
        grammar = read(importlib.import_module("xchg.governs"))
    except (XchgError, OSError) as error:
        print(json.dumps({"type": "GRAMMAR_FAILED", "message": str(error)}), file=sys.stderr)
        return 1
    _ = OUTPUT.write_text(json.dumps(asdict(grammar), indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
