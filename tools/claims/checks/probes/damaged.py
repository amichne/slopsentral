"""`damaged-tree`: a tree that changed after its lock was written is not a package."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from package_fixture import accepted, native, record, rejected, write_lock, xchg

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def write(name: str, text: str) -> Callable[[Path], object]:
    def change(root: Path) -> None:
        (root / name).parent.mkdir(exist_ok=True)
        _ = (root / name).write_text(text)

    return change


def mode(name: str, bits: int) -> Callable[[Path], object]:
    return lambda root: (root / name).chmod(bits)


def catalog(**changes: object) -> Callable[[Path], object]:
    value = {"name": "slopsentral", "plugins": [{"name": "owner", "path": "owner"}]}
    return write("marketplace.json", json.dumps(value | changes))


def locked(**changes: object) -> Callable[[Path], object]:
    return lambda root: write_lock(root, **changes)


def plugin(**changes: object) -> Callable[[Path], object]:
    return lambda root: write_lock(root, plugins=[record(root) | changes])


CHANGES: dict[str, Callable[[Path], object]] = {
    "changed_file": write("owner/native.ts", "export default 1\n"),
    "deleted_file": lambda root: (root / "owner/reference.md").unlink(),
    "added_file": write("owner/extra.md", "Extra.\n"),
    "added_root_file": write("extra.md", "Extra.\n"),
    "added_plugin": write("other/native.ts", "export default 1\n"),
    "dropped_bit": mode("owner/skills/example/SKILL.md", 0o644),
    "added_bit": mode("owner/native.ts", 0o755),
    "catalog_without_plugin": catalog(plugins=[]),
    "catalog_name": catalog(name="other"),
    "catalog_repeats": catalog(plugins=[{"name": "owner", "path": "owner"}] * 2),
    "catalog_path": catalog(plugins=[{"name": "owner", "path": "other"}]),
    "lock_type": locked(type="OTHER"),
    "lock_version": locked(schemaVersion=2),
    "lock_host": locked(host="codex"),
    "lock_no_plugins": locked(plugins=[]),
    "plugin_path": plugin(path="owner"),
    "plugin_files": plugin(files=[]),
    "plugin_executables": plugin(executables=None),
    "absent_executable": plugin(executables=["absent"]),
    "text_lock": write("xchg-lock.json", "not JSON"),
}


def refuses(change: Callable[[Path], object]) -> Callable[[], bool]:
    return lambda: rejected(xchg, change)


PARTS = {
    "accepts_xchg": lambda: accepted(xchg),
    "accepts_native": lambda: accepted(native),
    **{f"rejects_{name}": refuses(change) for name, change in CHANGES.items()},
}
