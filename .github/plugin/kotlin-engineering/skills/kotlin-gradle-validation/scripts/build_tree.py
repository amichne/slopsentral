"""Search a Gradle project for report files, and name every directory that was not searched.

`.git`, `.gradle`, and `node_modules` never hold a module's own reports and are not searched.
Linked directories are never followed. A link is harmless when it resolves inside the searched
directory, because its target is searched under its real path. A link is an obstacle when it
resolves outside that directory, or when it stands for `build` or for a part of the report path,
because files at the real path would then not look like reports. A broken link holds no report.
"""

import os
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

NOT_SEARCHED = frozenset({".git", ".gradle", "node_modules"})


class ObstacleKind(StrEnum):
    UNREADABLE = "unreadable-directory"
    LINKED = "unsearched-link"
    MISSING = "missing-directory"


@dataclass(frozen=True, slots=True)
class Obstacle:
    kind: ObstacleKind
    path: Path


@dataclass(frozen=True, slots=True)
class Search:
    files: tuple[Path, ...]
    obstacles: tuple[Obstacle, ...]


def holds_report(path: Path, root: Path, route: tuple[str, ...]) -> bool:
    """Tell whether a file lies at or below a directory such as `build/test-results`."""
    parents = path.relative_to(root).parts[:-1]
    return any(parents[i : i + len(route)] == route for i in range(len(parents)))


def stands_on_route(link: Path, root: Path, route: tuple[str, ...]) -> bool:
    parts = link.relative_to(root).parts
    return any(
        all(part == step for part, step in zip(parts[i:], route, strict=False))
        for i, name in enumerate(parts)
        if name == route[0]
    )


def module_build(root: Path, module: str) -> Path | None:
    names = module.removeprefix(":").split(":") if module != ":" else []
    if not module.startswith(":") or any(
        name in {"", ".", ".."} or Path(name).name != name for name in names
    ):
        return None
    return root.joinpath(*names, "build")


def search(root: Path, module: str | None, route: tuple[str, ...]) -> Search:
    """Find the files below `route` in a resolved root, or in the `build` of one module."""
    top = root if module is None else module_build(root, module)
    if top is None or not os.path.lexists(top):
        return Search((), ())
    try:
        real = os.path.realpath(top, strict=True)
    except OSError:
        return Search((), (Obstacle(ObstacleKind.UNREADABLE, top),))
    if real != str(top):
        return Search((), (Obstacle(ObstacleKind.LINKED, top),))
    found = list(walk(top, root, route))
    return Search(
        tuple(sorted(path for path in found if isinstance(path, Path))),
        tuple(sorted((o for o in found if isinstance(o, Obstacle)), key=lambda o: o.path)),
    )


def walk(top: Path, root: Path, route: tuple[str, ...]) -> Iterator[Path | Obstacle]:
    pending = [top]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as listing:
                entries = [entry for entry in listing if entry.name not in NOT_SEARCHED]
        except OSError:
            yield Obstacle(ObstacleKind.UNREADABLE, directory)
            continue
        for entry in entries:
            path = Path(entry.path)
            try:
                if entry.is_symlink() or entry.is_junction():
                    if leads_to_directory(path):
                        if not is_harmless(path, top, root, route):
                            yield Obstacle(ObstacleKind.LINKED, path)
                        continue
                elif entry.is_dir(follow_symlinks=False):
                    pending.append(path)
                    continue
            except OSError:
                yield Obstacle(ObstacleKind.UNREADABLE, path)
                continue
            if holds_report(path, root, route):
                yield path


def leads_to_directory(link: Path) -> bool:
    try:
        return stat.S_ISDIR(link.stat().st_mode)
    except FileNotFoundError:
        return False


def is_harmless(link: Path, top: Path, root: Path, route: tuple[str, ...]) -> bool:
    target = Path(os.path.realpath(link, strict=True))
    return target.is_relative_to(top) and not stands_on_route(link, root, route)
