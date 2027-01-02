"""Facts that Git alone supplies: why a head replaced another one, and which changes conflict.

These facts need no CI provider and no agent transcript. A rebase keeps the author time of a commit
and moves its commit time, so the two times together show work that waited for a landing.
"""

from __future__ import annotations

import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING

from load_record import PushKind, RecordError

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

FETCH = 100
PROCESSES = 4


@dataclass(frozen=True, slots=True)
class Head:
    """One pushed head, measured from its merge base with the default branch."""

    base: str
    patch: str
    files: frozenset[str]
    authored: int
    committed: int


@dataclass(frozen=True, slots=True)
class Commit:
    identity: str
    at: int


class Repository:
    """A bare clone that the command owns."""

    def __init__(self, directory: Path, url: str, trunk: str) -> None:
        self.directory: Path = directory
        self.trunk: str = trunk
        if directory.is_dir():
            _ = self._must("fetch", "-q", "origin", f"+refs/heads/{trunk}:refs/heads/{trunk}")
        else:
            done = subprocess.run(
                ["git", "clone", "-q", "--bare", "--", url, str(directory)],
                capture_output=True,
                text=True,
                check=False,
            )
            if done.returncode:
                msg = f"git clone {url}: {done.stderr.strip()}"
                raise RecordError(msg)
        # The newest commit first. Each landing is one commit on the first-parent line.
        self.landings: tuple[Commit, ...] = tuple(
            Commit(line.split()[0], int(line.split()[1]))
            for line in self._must("log", trunk, "--first-parent", "--format=%H %ct")
            .decode()
            .splitlines()
        )

    def _run(
        self, *arguments: str, given: bytes | None = None
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            ["git", "-C", str(self.directory), *arguments],
            input=given,
            capture_output=True,
            check=False,
        )

    def _must(self, *arguments: str, given: bytes | None = None) -> bytes:
        done = self._run(*arguments, given=given)
        if done.returncode:
            msg = f"git {arguments[0]}: {done.stderr.decode(errors='replace').strip()}"
            raise RecordError(msg)
        return done.stdout

    def heads(self, pushed: Mapping[str, float]) -> dict[str, Head]:
        """The heads that Git still has, from the time of each push.

        A missing head, or one from before a rewrite, is absent.
        """
        identities = list(pushed)
        for at in range(0, len(identities), FETCH):
            several = identities[at : at + FETCH]
            if self._run("fetch", "-q", "origin", *several).returncode:
                # One head that the server no longer has stops the fetch of all.
                for one in several:
                    _ = self._run("fetch", "-q", "origin", one)
        with ThreadPoolExecutor(PROCESSES) as pool:
            found = list(pool.map(self._head, identities, pushed.values()))
        return {
            identity: head
            for identity, head in zip(identities, found, strict=True)
            if head is not None
        }

    def _start(self, trunk: str, identity: str) -> str | None:
        base = self._run("merge-base", trunk, identity)
        return None if base.returncode else base.stdout.decode().strip()

    def _head(self, identity: str, at: float) -> Head | None:
        start = self._start(self.trunk, identity)
        if start == identity:
            # A merge commit landed this head, so only the branch at the push shows where it began.
            trunk = self.trunk_at(at)
            start = None if trunk is None else self._start(trunk, identity)
        if start is None:
            return None
        times = [
            line.split()
            for line in self._must("log", "--format=%at %ct", f"{start}..{identity}")
            .decode()
            .splitlines()
        ]
        if not times:
            return None
        patch = (
            self._must("patch-id", "--stable", given=self._must("diff", start, identity))
            .decode()
            .split(" ")[0]
        )
        return Head(
            start,
            patch,
            self.files(start, identity),
            max(int(one[0]) for one in times),
            max(int(one[1]) for one in times),
        )

    def files(self, before: str, after: str) -> frozenset[str]:
        return frozenset(
            self._must("diff", "--name-only", "-z", before, after)
            .decode(errors="replace")
            .split("\0")
        ) - {""}

    def tree(self, commit: str) -> str:
        return self._must("rev-parse", "--verify", f"{commit}^{{tree}}").decode().strip()

    def landing(self, identity: str) -> Commit | None:
        return next((one for one in self.landings if one.identity == identity), None)

    def trunk_at(self, at: float) -> str | None:
        return next((one.identity for one in self.landings if one.at <= at), None)

    def conflict(self, one: str, other: str) -> bool:
        """`git merge-tree` answers 0 for a clean merge and 1 for a conflict."""
        done = self._run("merge-tree", "--write-tree", one, other)
        if done.returncode not in {0, 1}:
            msg = f"git merge-tree: {done.stderr.decode(errors='replace').strip()}"
            raise RecordError(msg)
        return done.returncode == 1

    def kind(self, before: tuple[str, Head | None] | None, now: Head | None, at: float) -> PushKind:
        if before is None:
            return PushKind.FIRST
        identity, old = before
        if old is None or now is None:
            return PushKind.UNKNOWN
        if old.patch != now.patch:
            return PushKind.CONTENT if old.base == now.base else PushKind.CONTENT_AND_BASE
        if old.base == now.base:
            return PushKind.SAME_DIFF
        trunk = self.trunk_at(at)
        return (
            PushKind.CONFLICT
            if trunk is not None and self.conflict(identity, trunk)
            else PushKind.BASE_ONLY
        )
