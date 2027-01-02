"""The parts that each experiment shares: a case, its two arms, and a repeatable source of choices."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, TypeGuard

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

type Tree = Mapping[str, str]


class Arm(StrEnum):
    # The practice is absent.
    WITHOUT = "without"
    WITH = "with"


class Stratum(StrEnum):
    TARGET = "target"
    # The mechanism of the practice is absent.
    CONTROL = "control"


class Check(StrEnum):
    """A program under `checks/`. No session can read it."""

    RELATIONS = "relations"
    PLAN = "plan"
    REPORTS = "reports"
    STATEMENTS = "statements"
    MINED = "mined"


@dataclass(frozen=True, slots=True)
class Case:
    """One task. Both arms receive `task`; only the arm `with` the practice receives the rest."""

    id: str
    stratum: Stratum
    task: str
    start: Tree
    # Text and files that only the arm `with` the practice receives.
    guidance: str
    support: Tree
    check: Check
    # What the hidden check needs to know about this case, as JSON.
    key: str
    # Changed files of a correct solution, and of plausible wrong ones.
    reference: Tree
    wrong: Mapping[str, Tree]
    # What the arm `without` has in place of `support`, when both arms need such files.
    replaced: Tree = field(default_factory=dict[str, str])

    def prompt(self, arm: Arm) -> str:
        match arm:
            case Arm.WITHOUT:
                return self.task
            case Arm.WITH:
                return f"{self.task}\n\n{self.guidance}" if self.guidance else self.task

    def tree(self, arm: Arm) -> Tree:
        match arm:
            case Arm.WITHOUT:
                return {**self.start, **self.replaced}
            case Arm.WITH:
                return {**self.start, **self.support}

    def text(self) -> str:
        """Every part that can change a result, in one form for a digest."""
        parts: list[object] = [
            self.id,
            self.stratum,
            self.task,
            dict(self.start),
            self.guidance,
            dict(self.support),
            self.check,
            self.key,
        ]
        if self.replaced:
            parts.append(dict(self.replaced))
        return json.dumps(parts, sort_keys=True)


@dataclass(frozen=True, slots=True)
class Call:
    """One tool call of a session, with the start of its result."""

    tool: str
    given: Mapping[str, object]
    result: str = ""

    def shell(self) -> str:
        command = self.given.get("command")
        return command if self.tool == "Bash" and isinstance(command, str) else ""

    def text(self) -> str:
        return f"{self.tool} {json.dumps(dict(self.given))}"


@dataclass(frozen=True, slots=True)
class Experiment:
    name: str
    build: Callable[[str, Stratum], Case]
    # Whether the practice happened in a session, in either arm.
    happened: Callable[[Arm, Sequence[Call]], bool]


@dataclass(slots=True)
class Draw:
    """Repeatable choices from a seed. The order does not depend on the version of Python."""

    seed: str
    turn: int = field(default=0)

    def below(self, limit: int) -> int:
        self.turn += 1
        digest = hashlib.sha256(f"{self.seed}:{self.turn}".encode()).digest()
        return int.from_bytes(digest[:8], "big") % limit

    def between(self, low: int, high: int) -> int:
        return low + self.below(high - low + 1)

    def one[T](self, items: Sequence[T]) -> T:
        return items[self.below(len(items))]

    def some[T](self, items: Sequence[T], count: int) -> list[T]:
        """`count` different items, in a new order."""
        left = list(items)
        return [left.pop(self.below(len(left))) for _ in range(count)]

    def order[T](self, items: Sequence[T]) -> list[T]:
        return self.some(items, len(items))


def words(text: str) -> tuple[str, ...]:
    return tuple(text.split())


def record(value: object) -> dict[str, object]:
    """The members of a JSON object, or none when the value is not an object."""
    return value if is_record(value) else {}


def is_record(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def elements(value: object) -> list[object]:
    """The elements of a JSON array, or none when the value is not an array."""
    return value if is_elements(value) else []


def is_elements(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def write_tree(directory: Path, tree: Tree) -> None:
    for name, content in tree.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(content, encoding="utf-8")
        if content.startswith("#!"):
            path.chmod(0o755)


def command(name: str) -> str:
    """A command of a generated repository. Its launcher is for the machine that runs the session."""
    fixtures = Path(__file__).resolve().parents[2] / "source/evals/claims/fixtures"
    return f"#!/usr/bin/env python3\n{(fixtures / f'{name}.template').read_text('utf-8')}"
