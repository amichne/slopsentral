"""A small package tree of each of the two kinds that the packager accepts."""

from __future__ import annotations

import hashlib
import importlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

_pi: Any = importlib.import_module("package_pi")
AUTHORED = ("AGENTS.md", "marketplace-lock.json", "native-inventory.json")


def sha(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def native(root: Path) -> Path:
    skill = root / "owner/skills/example/SKILL.md"
    skill.parent.mkdir(parents=True)
    _ = skill.write_text("---\nname: example\ndescription: Example.\n---\nUse it.\n")
    _ = (root / "owner/native.ts").write_text("export default function (pi) {}\n")
    (root / "owner/prompts").mkdir()
    _ = (root / "owner/prompts/slopsentral-review.md").write_text("Review.\n")
    selected = {
        "skills": ["./owner/skills/example"],
        "prompts": ["./owner/prompts/slopsentral-review.md"],
        "extensions": ["./owner/native.ts"],
    }
    manifest = {"name": "slopsentral-pi", "version": "0.1.0", "pi": selected}
    _ = (root / "package.json").write_text(json.dumps(manifest))
    _ = (root / "marketplace.json").write_text("{}")
    _ = (root / "marketplace-lock.json").write_text("{}")
    _ = (root / "AGENTS.md").write_text("")
    seal(root)
    return root


def seal(root: Path) -> None:
    (root / "native-inventory.json").unlink(missing_ok=True)
    files = {
        one.relative_to(root).as_posix(): sha(one.read_bytes())
        for one in root.rglob("*")
        if one.is_file()
    }
    value = {"type": "PI_PLUGIN_PACKAGE", "schemaVersion": 1, "files": files}
    _ = (root / "native-inventory.json").write_text(json.dumps(value, indent=2, sort_keys=True))


def xchg(root: Path) -> Path:
    _ = native(root)
    for name in AUTHORED:
        (root / name).unlink()
    (root / "owner/skills/example/SKILL.md").chmod(0o755)
    _ = (root / "owner/reference.md").write_text("Reference.\n")
    catalog = {"name": "slopsentral", "plugins": [{"name": "owner", "path": "owner"}]}
    _ = (root / "marketplace.json").write_text(json.dumps(catalog))
    write_lock(root)
    return root


def record(root: Path) -> dict[str, object]:
    held = {
        one.relative_to(root / "owner").as_posix(): one
        for one in sorted((root / "owner").rglob("*"))
        if one.is_file()
    }
    return {
        "name": "owner",
        "path": ".pi/slopsentral/owner",
        "files": {name: sha(one.read_bytes()) for name, one in held.items()},
        "executables": [name for name, one in held.items() if one.stat().st_mode & 0o111],
        "sources": {"skills/example": "source/skills/example"},
    }


def write_lock(root: Path, **changes: object) -> None:
    lock = {
        "type": "XCHG_LOCK",
        "schemaVersion": 1,
        "host": "pi",
        "marketplace": "slopsentral",
        "provenance": {"sourceDigest": "a" * 40, "generatedAt": "2026-10-10T00:00:00Z"},
        "plugins": [record(root)],
    }
    _ = (root / "xchg-lock.json").write_text(json.dumps(lock | changes))


def _packed(make: Callable[[Path], Path], change: Callable[[Path], object] = lambda _: None) -> Any:  # noqa: ANN401
    """What `package` returns for a tree after `change`, and whether it left an output."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "package"
        root.mkdir()
        _ = make(root)
        _ = change(root)
        result = _pi.package(root, Path(directory) / "output")
        if isinstance(result, _pi.Rejected) and (Path(directory) / "output").exists():
            return None
        return result


def accepted(
    make: Callable[[Path], Path], change: Callable[[Path], object] = lambda _: None
) -> bool:
    return isinstance(_packed(make, change), _pi.Packed)


def rejected(make: Callable[[Path], Path], change: Callable[[Path], object]) -> bool:
    return bool(_packed(make, change) == _pi.Rejected(_pi.Code.INVALID_PACKAGE))
