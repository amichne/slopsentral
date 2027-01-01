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
"""Package a projected Pi tree without npm, dependency downloads, or lifecycle scripts.

This command is the author of three root files of the archive: `AGENTS.md`,
`marketplace-lock.json`, and `native-inventory.json`. The `tools/setup-pi.mts` of this repository
requires the first and the last of a package with prompts and extensions. Released copies of older
installers were not read for this statement.

For an xchg tree, a plugin file that was changed, added, or deleted after the projection ends the
run with `INVALID_PACKAGE`. The root `marketplace.json` is checked only for the plugins of the lock,
and the root `package.json` only for its package fields and the resources that it selects.
For a Pkl tree, the inventory binds each digest, and a file mode is not checked.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import stat
import tarfile
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import TypeGuard


class Code(StrEnum):
    INVALID_PACKAGE = "INVALID_PACKAGE"
    IO_FAILED = "IO_FAILED"


@dataclass(frozen=True, slots=True)
class Rejected:
    code: Code


class _Authored(StrEnum):
    """The root files that this packager writes."""

    INSTRUCTIONS = "AGENTS.md"
    LOCK = "marketplace-lock.json"
    INVENTORY = "native-inventory.json"


# The lock that xchg writes for its own tree. The archive does not hold it.
XCHG_LOCK = "xchg-lock.json"
# xchg locks each file of a plugin directory. These two are beside the plugins, so it records
# neither. `agrees` compares the catalog with the lock, and `inspect` and `native_selection` check
# the manifest: each resource that it selects must be in the payload. A resource that it no longer
# selects, or another description, is not found here.
CATALOG = "marketplace.json"
UNLOCKED = frozenset({CATALOG, "package.json"})
EXECUTABLE = 0o111
# The deepest nesting of arrays and objects that a JSON file of a tree may have. The files of a real
# tree have fewer than 10 levels. Python parses deeper values than it can write with an indent, so
# this limit is what makes a parsed value safe to write again.
MAX_JSON_DEPTH = 64


@dataclass(frozen=True, slots=True)
class _File:
    data: bytes
    mode: int


@dataclass(frozen=True, slots=True)
class _PklTree:
    """The Pkl projector wrote a version of all three authored files."""

    lock: bytes
    instructions: bytes
    inventory: bytes


@dataclass(frozen=True, slots=True)
class _XchgTree:
    """xchg wrote its own lock and none of the authored files. This is that lock.

    `plugins` names each plugin directory. The other two fields hold paths from the package root:
    the digest of each file of a plugin, and the files with an executable bit.
    """

    marketplace: str
    plugins: frozenset[str]
    digests: dict[str, str]
    executables: frozenset[str]


type _Projected = _PklTree | _XchgTree


@dataclass(frozen=True, slots=True)
class _Content:
    """The payload of one package, without an authored file or xchg's lock.

    `lock` is the text that the archive records as `marketplace-lock.json`.
    """

    version: str
    manifest: dict[str, object]
    payload: dict[str, _File]
    lock: bytes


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


@dataclass(frozen=True, slots=True)
class _Json:
    """A parsed value whose arrays and objects nest at most `MAX_JSON_DEPTH` levels."""

    value: object


def nests_within(value: object, limit: int) -> bool:
    """Whether arrays and objects nest at most `limit` levels. It walks level by level."""
    level = [value]
    for _ in range(limit + 1):
        children: list[object] = []
        nested = False
        for item in level:
            if mapping(item):
                nested = True
                children.extend(item.values())
            elif sequence(item):
                nested = True
                children.extend(item)
        if not nested:
            return True
        level = children
    return False


def read_json(data: bytes) -> _Json | Rejected:
    """Parse one JSON file of the tree. This is the only reader of JSON in this module."""
    try:
        value: object = json.loads(data)
    except (ValueError, RecursionError):
        # Bad syntax or UTF-8, an integer with too many digits, or nesting that Python cannot parse.
        return Rejected(Code.INVALID_PACKAGE)
    return _Json(value) if nests_within(value, MAX_JSON_DEPTH) else Rejected(Code.INVALID_PACKAGE)


def content_digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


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


def native_selection(manifest: dict[str, object], names: set[str]) -> bool:
    if (
        not {"package.json", "marketplace.json"} <= names
        or not subagent_selection(manifest, names)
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
    return True


def projected_by(files: dict[str, _File]) -> _Projected | Rejected:
    """Each projector writes its own set of root files. Any other set is from neither."""
    present = {name for name in (*_Authored, XCHG_LOCK) if name in files}
    if present == set(_Authored):
        return _PklTree(
            files[_Authored.LOCK].data,
            files[_Authored.INSTRUCTIONS].data,
            files[_Authored.INVENTORY].data,
        )
    if present == {XCHG_LOCK}:
        lock = read_json(files[XCHG_LOCK].data)
        return lock if isinstance(lock, Rejected) else xchg_tree(lock.value)
    return Rejected(Code.INVALID_PACKAGE)


def xchg_tree(lock: object) -> _XchgTree | Rejected:
    """Parse version 1 of the lock that xchg writes for a Pi tree."""
    if (
        not mapping(lock)
        or lock.get("type") != "XCHG_LOCK"
        or type(version := lock.get("schemaVersion")) is not int
        or version != 1
        or lock.get("host") != "pi"
        or not isinstance(marketplace := lock.get("marketplace"), str)
        or not sequence(records := lock.get("plugins"))
        or not records
    ):
        return Rejected(Code.INVALID_PACKAGE)
    plugins: set[str] = set()
    digests: dict[str, str] = {}
    executables: set[str] = set()
    for item in records:
        plugin = locked_plugin(item, marketplace)
        if isinstance(plugin, Rejected) or plugin.name in plugins:
            return Rejected(Code.INVALID_PACKAGE)
        plugins.add(plugin.name)
        digests |= {f"{plugin.name}/{name}": digest for name, digest in plugin.digests.items()}
        executables |= {f"{plugin.name}/{name}" for name in plugin.executables}
    return _XchgTree(marketplace, frozenset(plugins), digests, frozenset(executables))


@dataclass(frozen=True, slots=True)
class _LockedPlugin:
    """One plugin of an xchg lock. Its paths start at the plugin directory."""

    name: str
    digests: dict[str, str]
    executables: frozenset[str]


def locked_plugin(value: object, marketplace: str) -> _LockedPlugin | Rejected:
    """Parse one plugin, whose directory has its name and is directly below the package root."""
    if (
        not mapping(value)
        or not isinstance(name := value.get("name"), str)
        or value.get("path") != f".pi/{marketplace}/{name}"
        or not mapping(files := value.get("files"))
        or not sequence(listed := value.get("executables"))
    ):
        return Rejected(Code.INVALID_PACKAGE)
    digests = {path: digest for path, digest in files.items() if isinstance(digest, str)}
    executables = frozenset(path for path in listed if isinstance(path, str))
    if digests.keys() != files.keys() or len(executables) != len(listed):
        return Rejected(Code.INVALID_PACKAGE)
    return _LockedPlugin(name, digests, executables)


def lock_text(projected: _Projected) -> bytes:
    match projected:
        case _PklTree(lock=lock):
            return lock
        case _XchgTree():
            # `setup-pi.mts` hashes this file as part of the payload and does not interpret it, so
            # the smallest document is enough.
            return b"{}\n"


def authored(content: _Content) -> dict[str, _File]:
    """Write the three root files of the archive that holds this content."""
    instructions, lock = _File(b"", 0o644), _File(content.lock, 0o644)
    bound: dict[str, _File] = {
        **content.payload,
        _Authored.INSTRUCTIONS.value: instructions,
        _Authored.LOCK.value: lock,
    }
    inventory = {
        "type": "PI_PLUGIN_PACKAGE",
        "schemaVersion": 1,
        "files": {name: content_digest(file.data) for name, file in bound.items()},
    }
    return {
        _Authored.INSTRUCTIONS.value: instructions,
        _Authored.LOCK.value: lock,
        _Authored.INVENTORY.value: _File(encode(inventory), 0o644),
    }


def encode(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def agrees(projected: _Projected, content: _Content) -> bool:
    """Whether the payload is the one that the tree's projector recorded.

    A Pkl tree holds the instructions and the inventory that `authored` writes for its payload. The
    comparison of the inventory ignores JSON formatting and key order.

    An xchg tree holds the files, digests, and executable bits of its lock, and the two files of
    `UNLOCKED`. Its catalog lists the plugins of the lock.
    """
    match projected:
        case _PklTree(instructions=instructions, inventory=inventory):
            written = authored(content)
            recorded = read_json(inventory)
            return (
                not isinstance(recorded, Rejected)
                and instructions == written[_Authored.INSTRUCTIONS].data
                and encode(recorded.value) == written[_Authored.INVENTORY].data
            )
        case _XchgTree(digests=digests, executables=executables):
            locked = {name: file for name, file in content.payload.items() if name not in UNLOCKED}
            return (
                {name: content_digest(file.data) for name, file in locked.items()} == digests
                and {name for name, file in locked.items() if file.mode & EXECUTABLE} == executables
                and catalog_agrees(projected, content)
            )


def catalog_agrees(tree: _XchgTree, content: _Content) -> bool:
    """Whether the Pi catalog lists exactly the plugins that the lock records, each at its name."""
    document = read_json(content.payload[CATALOG].data)
    if isinstance(document, Rejected):
        return False
    catalog = document.value
    if not mapping(catalog) or not sequence(listed := catalog.get("plugins")):
        return False
    names = {
        name
        for entry in listed
        if mapping(entry)
        and isinstance(name := entry.get("name"), str)
        and entry.get("path") == name
    }
    return (
        catalog.get("name") == tree.marketplace
        and len(names) == len(listed)
        and names == tree.plugins
    )


def read_files(root: Path) -> dict[str, _File] | Rejected:
    entries = tuple(root.rglob("*"))
    forbidden = {".git", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv"}
    if any(
        entry.is_symlink() or not (entry.is_dir() or entry.is_file()) or entry.name in forbidden
        for entry in entries
    ):
        return Rejected(Code.INVALID_PACKAGE)
    return {
        entry.relative_to(root).as_posix(): _File(
            entry.read_bytes(), stat.S_IMODE(entry.stat().st_mode)
        )
        for entry in entries
        if entry.is_file()
    }


@dataclass(frozen=True, slots=True)
class _Manifest:
    """The root `package.json`: a package without scripts or dependencies, and its version."""

    version: str
    fields: dict[str, object]


def read_manifest(data: bytes) -> _Manifest | Rejected:
    document = read_json(data)
    if isinstance(document, Rejected):
        return document
    fields = document.value
    if (
        not mapping(fields)
        or fields.get("name") != "slopsentral-pi"
        or not isinstance(version := fields.get("version"), str)
        or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
        or fields.get("scripts")
        or fields.get("dependencies")
        or fields.get("optionalDependencies")
        or fields.get("devDependencies")
    ):
        return Rejected(Code.INVALID_PACKAGE)
    return _Manifest(version, fields)


def inspect(root: Path) -> _Content | Rejected:
    """Parse the tree that either projector wrote into the content of one package."""
    if root.is_symlink() or not root.is_dir():
        return Rejected(Code.INVALID_PACKAGE)
    manifest = read_manifest((root / "package.json").read_bytes())
    if isinstance(manifest, Rejected):
        return manifest
    files = read_files(root)
    if isinstance(files, Rejected):
        return files
    projected = projected_by(files)
    if isinstance(projected, Rejected):
        return projected
    payload = {name: file for name, file in files.items() if name not in {*_Authored, XCHG_LOCK}}
    content = _Content(manifest.version, manifest.fields, payload, lock_text(projected))
    if not native_selection(manifest.fields, set(payload)) or not agrees(projected, content):
        return Rejected(Code.INVALID_PACKAGE)
    return content


def with_version(content: _Content, version: str) -> _Content:
    manifest = {**content.manifest, "version": version}
    data = (json.dumps(manifest, indent=2) + "\n").encode()
    file = _File(data, content.payload["package.json"].mode)
    return replace(
        content,
        version=version,
        manifest=manifest,
        payload={**content.payload, "package.json": file},
    )


def package(root: Path, output: Path, *, version: str | None = None) -> Packed | Rejected:
    try:
        inspected = inspect(root)
        if isinstance(inspected, Rejected):
            return inspected
        selected = inspected.version if version is None else version
        if not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", selected):
            return Rejected(Code.INVALID_PACKAGE)
        content = inspected if version is None else with_version(inspected, version)
        members = content.payload | authored(content)
        output.mkdir(parents=True, exist_ok=False)
        archive = output / f"slopsentral-pi-{selected}.tgz"
        with (
            archive.open("xb") as stream,
            gzip.GzipFile(fileobj=stream, mode="wb", filename="", mtime=0) as compressed,
            tarfile.open(fileobj=compressed, mode="w") as packed,
        ):
            for name in sorted(members, key=PurePosixPath):
                info = tarfile.TarInfo("package/" + name)
                info.size = len(members[name].data)
                info.mode = members[name].mode
                packed.addfile(info, io.BytesIO(members[name].data))
        with archive.open("rb") as payload:
            digest = hashlib.file_digest(payload, "sha256").hexdigest()
        _ = (output / "SHA256SUMS").write_text(f"{digest}  {archive.name}\n")
    except UnicodeError:
        # A file name or a recorded value that UTF-8 cannot hold, so the inventory cannot either.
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
