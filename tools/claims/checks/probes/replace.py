"""`safe-replace`: one failure, or one stop, at every step that changes the disk."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from functools import cache, partial
from pathlib import Path
from typing import TYPE_CHECKING, TypeGuard

if TYPE_CHECKING:
    from collections.abc import Callable

PROGRAM = Path.cwd() / "replace_marketplace.py"
# Runs the program and makes the step with the number argv[1] fail (`fail`) or end it (`stop`).
DRIVER = """
import os, runpy, shutil, subprocess, sys, tempfile, json, pathlib, contextlib, errno, secrets, uuid, time, enum, dataclasses, hashlib, signal
wanted, how, program, root, *rest = sys.argv[1:]
seen = 0
CHANGES = {'os.rename', 'os.remove', 'os.rmdir', 'os.mkdir', 'os.symlink', 'os.link', 'shutil.copyfile'}
active = False
def hook(event, given):
    global seen
    if not active or not (event in CHANGES or event == 'open' and isinstance(given[2], int) and given[2] & 3 and str(given[0]).startswith(root)):
        return
    seen += 1
    if seen == int(wanted):
        if how == 'stop':
            os._exit(77)
        raise OSError(errno.EIO, 'injected')
sys.addaudithook(hook)
sys.argv = [program, *rest]
active = True
code = 0
try:
    runpy.run_path(program, run_name='__main__')
except SystemExit as end:
    code = end.code if isinstance(end.code, int) else 0 if end.code is None else 1
active = False
if seen < int(wanted):
    code += 100
sys.stdout.flush(); sys.stderr.flush(); os._exit(code)
"""
OLD = {"marketplace.json": "old", "plugins/a.json": "old a", "gone.json": "old only"}
NEW = {"marketplace.json": "new", "plugins/a.json": "new a", "plugins/b/c.json": "new c"}
STEPS = 60
REACHED = 100


def put(where: Path, tree: dict[str, str]) -> None:
    for name, text in tree.items():
        (where / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (where / name).write_text(text)


def read(where: Path) -> dict[str, str] | None:
    if not where.exists():
        return None
    return {
        one.relative_to(where).as_posix(): one.read_text()
        for one in sorted(where.rglob("*"))
        if one.is_file()
    }


def run(source: Path, target: Path, step: int = 0, how: str = "fail") -> tuple[int, str]:
    command = [sys.executable, "-I", "-B", "-c", DRIVER, str(step), how, str(PROGRAM)]
    command += [str(target.parent), str(source), str(target)]
    done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=20)
    return done.returncode, done.stderr


class Place:
    def __init__(self, root: str, *, old: bool) -> None:
        self.source: Path = Path(root) / "built/.claude-plugin"
        self.target: Path = Path(root) / "checkout/.claude-plugin"
        self.target.parent.mkdir()
        put(self.source, NEW)
        if old:
            put(self.target, OLD)

    def alone(self) -> bool:
        """Nothing is beside the target."""
        return {one.name for one in self.target.parent.iterdir()} <= {self.target.name}


def each[T](how: str, *, old: bool, read_state: Callable[[Place, int, str], T]) -> list[T]:
    """What `read_state` finds after one failure or stop, for every step that a run has."""

    def one(step: int) -> T | None:
        with tempfile.TemporaryDirectory() as root:
            place = Place(root, old=old)
            code, errors = run(place.source, place.target, step, how)
            return None if code >= REACHED else read_state(place, code, errors)

    found: list[T] = []
    with ThreadPoolExecutor(8) as pool:
        for first in range(1, STEPS, 8):
            for state in pool.map(one, range(first, first + 8)):
                if state is None:
                    return found
                found.append(state)
    message = "too many steps"
    raise RuntimeError(message)


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def lines(errors: str) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    for line in errors.splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if is_object(value):
            found.append(value)
    return found


def ordinary() -> bool:
    for old in (False, True):
        with tempfile.TemporaryDirectory() as root:
            place = Place(root, old=old)
            code, _ = run(place.source, place.target)
            if code != 0 or read(place.target) != NEW or not place.alone():
                return False
    return True


def after_failure(place: Place, code: int, errors: str, *, old: bool) -> dict[str, bool]:
    now = read(place.target)
    told = [one for one in lines(errors) if one.get("type") == "MARKETPLACE_FAILED"]
    left = [one for one in lines(errors) if one.get("type") == "PREVIOUS_NOT_REMOVED"]
    held = {
        "whole": now == NEW or (code == 1 and now == (OLD if old else None)),
        "told": code in (0, 1) and bool(told) == (code == 1),
        "first": code != 1 or any("injected" in str(one.get("message")) for one in told),
        "cleanup": code != 0 or place.alone() or bool(left),
    }
    code, _ = run(place.source, place.target)
    return held | {"again": code == 0 and read(place.target) == NEW and place.alone()}


def after_stop(place: Place, _code: int, _errors: str) -> bool:
    code, _ = run(place.source, place.target)
    return code == 0 and read(place.target) == NEW and place.alone()


def after_stop_without_source(place: Place, *, old: bool) -> bool:
    code, _ = run(place.source.with_name("missing"), place.target)
    return code == 1 and read(place.target) in (NEW, OLD if old else None) and place.alone()


@cache
def failures() -> dict[str, bool]:
    """One pass over every failing step, for each promise about a failure."""
    found = [
        state
        for old in (True, False)
        for state in each("fail", old=old, read_state=partial(after_failure, old=old))
    ]
    return {name: all(state[name] for state in found) for name in found[0]}


def stops() -> bool:
    found = [
        state for old in (True, False) for state in each("stop", old=old, read_state=after_stop)
    ]
    return bool(found) and all(found)


def stops_without_source() -> bool:
    found = [
        state
        for old in (True, False)
        for state in each(
            "stop",
            old=old,
            read_state=lambda place, _code, _errors, old=old: after_stop_without_source(
                place, old=old
            ),
        )
    ]
    return bool(found) and all(found)


PARTS = {
    "ordinary": ordinary,
    "failure_keeps_a_whole_tree": lambda: failures()["whole"],
    "failure_is_told": lambda: failures()["told"],
    "first_failure_is_told": lambda: failures()["first"],
    "cleanup_failure_is_told": lambda: failures()["cleanup"],
    "run_after_a_failure": lambda: failures()["again"],
    "run_after_a_stop": stops,
    "stop_then_missing_source": stops_without_source,
}
