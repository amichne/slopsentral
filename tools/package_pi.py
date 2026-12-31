#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = []
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Package a projected Pi tree without npm, dependency downloads, or lifecycle scripts."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import tarfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TypeGuard


class Code(StrEnum):
    INVALID_PACKAGE = "INVALID_PACKAGE"
    IO_FAILED = "IO_FAILED"


@dataclass(frozen=True, slots=True)
class Rejected:
    code: Code


@dataclass(frozen=True, slots=True)
class _Package:
    root: Path
    version: str
    files: tuple[Path, ...]


@dataclass(frozen=True, slots=True)
class Packed:
    version: str
    archive: Path
    sha256: str


def mapping(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def sequence(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


@dataclass(frozen=True, slots=True)
class _ContentPaths:
    entries: tuple[str, ...]


def content_paths(value: object, names: set[str]) -> _ContentPaths | Rejected:
    if not sequence(value) or not value:
        return Rejected(Code.INVALID_PACKAGE)
    selected: list[str] = []
    for path in value:
        if not isinstance(path, str) or not re.fullmatch(
            r"\./[a-z][a-z0-9-]*/skills/[a-z][a-z0-9-]*", path
        ):
            return Rejected(Code.INVALID_PACKAGE)
        if path[2:] + "/SKILL.md" not in names:
            return Rejected(Code.INVALID_PACKAGE)
        selected.append(path[2:])
    if len(set(selected)) != len(selected):
        return Rejected(Code.INVALID_PACKAGE)
    return _ContentPaths(tuple(selected))


def content_digest(file: Path) -> str:
    return "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest()


def subagent_selection(manifest: dict[str, object], names: set[str]) -> bool:
    """Only register directories containing inventoried child profiles."""
    directories: set[str] = set()
    for name in names:
        if not re.match(r"^[^/]+/subagents/", name):
            continue
        if not re.fullmatch(r"[a-z][a-z0-9-]*/subagents/[a-z][a-z0-9-]*\.md", name):
            return False
        directories.add("./" + name.rsplit("/", 1)[0])
    if not directories:
        return "pi-subagents" not in manifest
    return manifest.get("pi-subagents") == {"agents": sorted(directories)}


def native_selection(root: Path, manifest: dict[str, object], names: set[str]) -> bool:
    inventory: object = json.loads((root / "native-inventory.json").read_bytes())
    if (
        not mapping(inventory)
        or set(inventory) != {"type", "schemaVersion", "files"}
        or inventory["type"] != "PI_PLUGIN_PACKAGE"
        or type(inventory["schemaVersion"]) is not int
        or inventory["schemaVersion"] != 1
        or not mapping(files := inventory["files"])
        or set(files) != names - {"native-inventory.json"}
        or not subagent_selection(manifest, names)
        or not {"package.json", "marketplace.json", "marketplace-lock.json", "AGENTS.md"}.issubset(
            files
        )
        or any(files[name] != content_digest(root / name) for name in files)
        or manifest.get("peerDependencies")
    ):
        return False
    resources = manifest.get("pi")
    if not mapping(resources) or set(resources) != {"skills", "prompts", "extensions"}:
        return False
    skills = content_paths(resources["skills"], names)
    if isinstance(skills, Rejected) or len(
        {path.rsplit("/", 1)[-1] for path in skills.entries}
    ) != len(skills.entries):
        return False
    for key, pattern in (
        ("prompts", r"\./[a-z][a-z0-9-]*/prompts/slopsentral-[a-z][a-z0-9-]*\.md"),
        ("extensions", r"\./[a-z][a-z0-9-]*/native\.ts"),
    ):
        paths = resources[key]
        if not sequence(paths):
            return False
        selected: set[str] = set()
        for item in paths:
            if (
                not isinstance(item, str)
                or not re.fullmatch(pattern, item)
                or item[2:] not in names
                or item in selected
            ):
                return False
            selected.add(item)
    return (root / "AGENTS.md").read_bytes() == b""


def inspect(root: Path) -> _Package | Rejected:
    if root.is_symlink() or not root.is_dir():
        return Rejected(Code.INVALID_PACKAGE)
    value: object = json.loads((root / "package.json").read_bytes())
    if not mapping(value):
        return Rejected(Code.INVALID_PACKAGE)
    version = value.get("version")
    if (
        value.get("name") != "slopsentral-pi"
        or not isinstance(version, str)
        or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
        or value.get("scripts")
        or value.get("dependencies")
        or value.get("optionalDependencies")
        or value.get("devDependencies")
    ):
        return Rejected(Code.INVALID_PACKAGE)
    entries = tuple(sorted(root.rglob("*")))
    forbidden = {".git", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv"}
    if any(
        entry.is_symlink() or not (entry.is_dir() or entry.is_file()) or entry.name in forbidden
        for entry in entries
    ):
        return Rejected(Code.INVALID_PACKAGE)
    files = tuple(entry for entry in entries if entry.is_file())
    names = {entry.relative_to(root).as_posix() for entry in files}
    if "native-inventory.json" not in names or not native_selection(root, value, names):
        return Rejected(Code.INVALID_PACKAGE)
    return _Package(root, version, files)


def version_payloads(inspected: _Package, version: str | None) -> dict[str, bytes] | Rejected:
    overrides: dict[str, bytes] = {}
    if version is not None:
        manifest: object = json.loads((inspected.root / "package.json").read_bytes())
        if not mapping(manifest):
            return Rejected(Code.INVALID_PACKAGE)
        manifest["version"] = version
        overrides["package.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
        inventory: object = json.loads((inspected.root / "native-inventory.json").read_bytes())
        if not mapping(inventory) or not mapping(records := inventory["files"]):
            return Rejected(Code.INVALID_PACKAGE)
        records["package.json"] = "sha256:" + hashlib.sha256(overrides["package.json"]).hexdigest()
        overrides["native-inventory.json"] = (json.dumps(inventory, indent=2) + "\n").encode()
    return overrides


def package(root: Path, output: Path, *, version: str | None = None) -> Packed | Rejected:
    try:
        inspected = inspect(root)
        if isinstance(inspected, Rejected):
            return inspected
        selected = inspected.version if version is None else version
        if not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", selected):
            return Rejected(Code.INVALID_PACKAGE)
        overrides = version_payloads(inspected, version)
        if isinstance(overrides, Rejected):
            return overrides
        output.mkdir(parents=True, exist_ok=False)
        archive = output / f"slopsentral-pi-{selected}.tgz"
        with (
            archive.open("xb") as stream,
            gzip.GzipFile(fileobj=stream, mode="wb", filename="", mtime=0) as compressed,
            tarfile.open(fileobj=compressed, mode="w") as packed,
        ):
            for file in inspected.files:
                info = packed.gettarinfo(
                    str(file), "package/" + file.relative_to(inspected.root).as_posix()
                )
                info.uid = info.gid = info.mtime = 0
                info.uname = info.gname = ""
                name = file.relative_to(inspected.root).as_posix()
                if name in overrides:
                    data = overrides[name]
                    info.size = len(data)
                    packed.addfile(info, io.BytesIO(data))
                    continue
                with file.open("rb") as payload:
                    packed.addfile(info, payload)
        with archive.open("rb") as payload:
            digest = hashlib.file_digest(payload, "sha256").hexdigest()
        _ = (output / "SHA256SUMS").write_text(f"{digest}  {archive.name}\n")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return Rejected(Code.INVALID_PACKAGE)
    except (OSError, tarfile.TarError):
        return Rejected(Code.IO_FAILED)
    return Packed(selected, archive, digest)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("package", type=Path)
    _ = parser.add_argument("out", type=Path)
    _ = parser.add_argument("--github-output", type=Path)
    _ = parser.add_argument("--version")
    args = parser.parse_args()
    root: Path = args.package
    output: Path = args.out
    github_output: Path | None = args.github_output
    version: str | None = args.version
    result = package(root, output, version=version)
    if isinstance(result, Rejected):
        print(json.dumps({"type": "REJECTED", "code": result.code}))
        return 1
    if github_output is not None:
        try:
            with github_output.open("a") as stream:
                _ = stream.write(f"version={result.version}\narchive={result.archive}\n")
        except OSError:
            print(json.dumps({"type": "REJECTED", "code": Code.IO_FAILED}))
            return 1
    print(
        json.dumps(
            {
                "type": "PACKAGED",
                "version": result.version,
                "archive": str(result.archive),
                "sha256": result.sha256,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
