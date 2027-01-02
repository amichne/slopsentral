"""`unreadable-json`: which failure each unreadable file and each refused path gives."""

from __future__ import annotations

import importlib
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from package_fixture import accepted, native, rejected, seal, xchg

if TYPE_CHECKING:
    from collections.abc import Callable

_pi: Any = importlib.import_module("package_pi")
BAD = {
    "syntax": b"{",
    "utf8": b'{"a": "\xff"}',
    "integer": b'{"a": ' + b"1" * 5000 + b"}",
    "deep": b'{"a": ' + b"[" * 100 + b"]" * 100 + b"}",
    "deeper": b'{"a": ' + b"[" * 20000 + b"]" * 20000 + b"}",
}
TREES = {
    "package": (native, "package.json"),
    "inventory": (native, "native-inventory.json"),
    "lock": (xchg, "xchg-lock.json"),
    "catalog": (xchg, "marketplace.json"),
}


def replaced(name: str, data: bytes) -> Callable[[Path], object]:
    def change(root: Path) -> None:
        # Keep the rest of the document right, so that only the extra member is wrong.
        text = (root / name).read_bytes().strip()
        merged = text[:-1] + b", " + data[1:] if data.endswith(b"}") else data
        _ = (root / name).write_bytes(merged)
        if name == "package.json":
            seal(root)

    return change


def refuses(make: Callable[[Path], Path], name: str, data: bytes) -> Callable[[], bool]:
    return lambda: rejected(make, replaced(name, data))


def refused_output(make: Callable[[Path], Path]) -> Callable[[], bool]:
    def part() -> bool:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "package"
            root.mkdir()
            _ = make(root)
            try:
                _ = _pi.package(root, Path(directory) / "out\0put")
            except ValueError:
                return True
        return False

    return part


def existing_output() -> bool:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "package"
        root.mkdir()
        _ = native(root)
        return bool(_pi.package(root, Path(directory)) == _pi.Rejected(_pi.Code.IO_FAILED))


PARTS = {
    "accepts_native": lambda: accepted(native),
    "accepts_xchg": lambda: accepted(xchg),
    "accepts_shallow": lambda: accepted(native, replaced("package.json", b'{"a": [[[[1]]]]}')),
    "output_native": refused_output(native),
    "output_xchg": refused_output(xchg),
    "output_exists": existing_output,
    **{
        f"{tree}_{kind}": refuses(make, name, data)
        for tree, (make, name) in TREES.items()
        for kind, data in BAD.items()
    },
}
