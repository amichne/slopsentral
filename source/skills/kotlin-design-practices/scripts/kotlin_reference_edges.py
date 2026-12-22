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
"""Ask Kast whether a project holds each reference edge that it forbids.

A rule file names the edges: declarations in one directory that code in another must not use.
HELD means that Kast resolved the whole question and found no static reference. An answer that
Kast could not complete is NOT_ESTABLISHED, never HELD.

This does not see reflection, dependency injection, or code outside the imported Gradle model.
Kast runs the Gradle build code of the workspace, so run this only on code that you trust to build.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Never, TypeGuard, assert_never, override

if TYPE_CHECKING:
    from collections.abc import Sequence

SCHEMA_VERSION = 1
KAST_CONTRACT = 24
EDGE_KEYS = frozenset({"id", "reason", "declared_in", "used_in", "source_set"})


class Outcome(StrEnum):
    HELD = "HELD"
    VIOLATED = "VIOLATED"
    NOT_ESTABLISHED = "NOT_ESTABLISHED"
    KAST_UNAVAILABLE = "KAST_UNAVAILABLE"
    UNSUPPORTED_CONTRACT = "UNSUPPORTED_CONTRACT"
    INVALID_RULES = "INVALID_RULES"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"


class UnusableError(Exception):
    """No edge can get a verdict; `outcome` names the reason."""

    def __init__(self, outcome: Outcome, detail: str) -> None:
        super().__init__(detail)
        self.outcome: Outcome = outcome
        self.detail: str = detail


@dataclass(frozen=True, slots=True)
class Edge:
    id: str
    reason: str
    declared_in: str
    used_in: str
    source_set: str


@dataclass(frozen=True, slots=True)
class Use:
    target: str
    file: str
    context: str
    owner: str | None


@dataclass(frozen=True, slots=True)
class Held:
    """A complete answer with no use."""


@dataclass(frozen=True, slots=True)
class AllUses:
    """A complete answer: these are all of the uses."""

    uses: tuple[Use, ...]


@dataclass(frozen=True, slots=True)
class SomeUses:
    """Kast proved this many uses, and could not finish. More can exist."""

    confirmed: int
    cause: str


@dataclass(frozen=True, slots=True)
class NotEstablished:
    cause: str


type Verdict = Held | AllUses | SomeUses | NotEstablished


@dataclass(frozen=True, slots=True)
class Reply:
    code: int
    document: object


@dataclass(frozen=True, slots=True)
class TimedOut:
    seconds: int


@dataclass(frozen=True, slots=True)
class Kast:
    executable: str
    workspace: Path
    timeout: int

    def ask(self, *arguments: str) -> Reply | TimedOut:
        try:
            result = subprocess.run(
                [self.executable, *arguments],
                cwd=self.workspace,
                capture_output=True,
                check=False,
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            return TimedOut(self.timeout)
        except OSError as error:
            raise UnusableError(Outcome.KAST_UNAVAILABLE, f"cannot start kast: {error}") from error
        try:
            document: object = json.loads(result.stdout)
        except ValueError:
            # No known answer is a null document, so this cannot become a pass.
            document = None
        return Reply(result.returncode, document)


def mapping(value: object) -> TypeGuard[dict[object, object]]:
    return isinstance(value, dict)


def sequence(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def at(document: object, *keys: str) -> object:
    for key in keys:
        document = document.get(key) if mapping(document) else None
    return document


def invalid(detail: str) -> Never:
    raise UnusableError(Outcome.INVALID_RULES, detail)


def text(entry: dict[object, object], key: str, where: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip() or value.startswith("-"):
        invalid(f"{where}: `{key}` must be text that does not start with `-`")
    return value


def directory(entry: dict[object, object], key: str, where: str) -> str:
    value = text(entry, key, where)
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        invalid(f"{where}: `{key}` must be a directory below the workspace root")
    return str(path)


def parse_edge(entry: object, position: int) -> Edge:
    where = f"forbidden_references[{position}]"
    if not mapping(entry):
        invalid(f"{where}: not an object")
    unknown = {str(key) for key in entry} - EDGE_KEYS
    if unknown:
        invalid(f"{where}: unsupported keys {sorted(unknown)}")
    return Edge(
        id=text(entry, "id", where),
        reason=text(entry, "reason", where),
        declared_in=directory(entry, "declared_in", where),
        used_in=directory(entry, "used_in", where),
        source_set=text(entry, "source_set", where),
    )


def unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    # `json.loads` keeps the last duplicate, so an earlier rule would vanish without a verdict.
    document = dict(pairs)
    if len(document) != len(pairs):
        message = f"duplicate key in an object with keys {sorted(document)}"
        raise ValueError(message)
    return document


def load_edges(path: Path) -> tuple[Edge, ...]:
    try:
        document: object = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys
        )
    except (OSError, ValueError) as error:
        invalid(f"{path}: {error}")
    if not mapping(document) or set(document) != {"schema_version", "forbidden_references"}:
        invalid(f"{path}: give exactly `schema_version` and `forbidden_references`")
    if count(document["schema_version"]) != SCHEMA_VERSION:
        invalid(f"{path}: `schema_version` must be {SCHEMA_VERSION}")
    entries = document["forbidden_references"]
    if not sequence(entries) or not entries:
        invalid(f"{path}: `forbidden_references` must name at least one edge")
    edges = tuple(parse_edge(entry, position) for position, entry in enumerate(entries))
    if len({edge.id for edge in edges}) != len(edges):
        invalid(f"{path}: each `id` must be unique")
    return edges


def parse_use(item: object) -> Use | None:
    target, file, context, owner = (at(item, key) for key in ("target", "file", "context", "owner"))
    if not (isinstance(target, str) and isinstance(file, str) and isinstance(context, str)):
        return None
    return Use(target, file, context, owner if isinstance(owner, str) else None)


def complete_answer(document: object) -> Verdict:
    items, total = at(document, "items"), count(at(document, "completeness", "total"))
    if not sequence(items) or at(document, "completeness", "gaps") != []:
        return NotEstablished("UNRECOGNIZED_ANSWER")
    uses = [use for use in map(parse_use, items) if use is not None]
    # A dropped or unread row would make a complete answer look smaller than it is.
    if len(uses) != len(items) or total != len(items):
        return NotEstablished("UNRECOGNIZED_ANSWER")
    return AllUses(tuple(uses)) if uses else Held()


def rejection_cause(document: object) -> str:
    rejection = at(document, "document", "rejection")
    summary = at(rejection, "detail", "evidence", "original_evidence_summary_state", "summary")
    details = [
        reason
        for key in ("omission_reasons", "relation_reasons")
        if sequence(reasons := at(summary, key))
        for reason in reasons
        if isinstance(reason, str)
    ]
    named = (at(rejection, "reason"), at(rejection, "type"), at(document, "failure"))
    cause = next((name for name in named if isinstance(name, str)), "UNRECOGNIZED_ANSWER")
    return f"{cause}: {', '.join(details)}" if details else cause


def partial_answer(document: object) -> Verdict:
    items = at(document, "items")
    header = at(document, "document", "rejection", "detail", "header")
    retained = count(at(header, "confirmed_rows", "count")) or 0
    confirmed = len(items) if sequence(items) else retained
    gaps = at(document, "completeness", "gaps")
    if sequence(gaps) and gaps:
        cause = ", ".join(str(gap) for gap in gaps)
    else:
        cause = rejection_cause(document)
    return SomeUses(confirmed, cause) if confirmed else NotEstablished(cause)


def judge(reply: Reply | TimedOut) -> Verdict:
    match reply:
        case TimedOut(seconds):
            return NotEstablished(f"TIMEOUT: no answer in {seconds} s")
        case Reply(code, document):
            # Both the status and the document must say that the answer is complete.
            if code == 0 and at(document, "completeness", "state") == "COMPLETE":
                return complete_answer(document)
            return partial_answer(document)
        case _:
            assert_never(reply)


def question(edge: Edge) -> tuple[str, ...]:
    # `--all` without `--kind` includes classes, so a construction or an import counts.
    # Occurrences include a use that no declaration encloses, such as an import.
    return (
        *("recipe", "collect", "--all", "--in", edge.declared_in),
        *("--source-set", edge.source_set, "--relation", "references"),
        *("--relation-in", edge.used_in, "--relation-source-set", edge.source_set),
        *("--output", "occurrences", "--json"),
    )


def admit_contract(kast: Kast) -> None:
    match kast.ask("describe", "--json"):
        case TimedOut(seconds):
            raise UnusableError(
                Outcome.KAST_UNAVAILABLE, f"`kast describe` gave no answer in {seconds} s"
            )
        case Reply(code, document):
            version = count(at(document, "public_contract_version"))
            if version is None:
                detail = f"`kast describe` named no public contract; it exited {code}"
                raise UnusableError(Outcome.KAST_UNAVAILABLE, detail)
            if version != KAST_CONTRACT:
                detail = f"kast has public contract {version}; this script reads {KAST_CONTRACT}"
                raise UnusableError(Outcome.UNSUPPORTED_CONTRACT, detail)
        case unexpected:
            assert_never(unexpected)


def outcome_of(verdict: Verdict) -> Outcome:
    match verdict:
        case Held():
            return Outcome.HELD
        case AllUses() | SomeUses():
            return Outcome.VIOLATED
        case NotEstablished():
            return Outcome.NOT_ESTABLISHED
        case _:
            assert_never(verdict)


def evidence_of(verdict: Verdict) -> dict[str, object]:
    match verdict:
        case Held():
            return {"complete": True, "uses": []}
        case AllUses(uses):
            return {"complete": True, "uses": [asdict(use) for use in uses]}
        case SomeUses(confirmed, cause):
            return {"complete": False, "confirmed": confirmed, "cause": cause}
        case NotEstablished(cause):
            return {"complete": False, "cause": cause}
        case _:
            assert_never(verdict)


def overall(outcomes: Sequence[Outcome]) -> Outcome:
    """A proven violation decides the run. Otherwise one open edge keeps the run open."""
    for outcome in (Outcome.VIOLATED, Outcome.NOT_ESTABLISHED):
        if outcome in outcomes:
            return outcome
    return Outcome.HELD


def exit_code(outcome: Outcome) -> int:
    match outcome:
        case Outcome.HELD:
            return 0
        case Outcome.VIOLATED:
            return 1
        case (
            Outcome.NOT_ESTABLISHED
            | Outcome.KAST_UNAVAILABLE
            | Outcome.UNSUPPORTED_CONTRACT
            | Outcome.INVALID_RULES
            | Outcome.INVALID_ARGUMENTS
        ):
            return 2
        case _:
            assert_never(outcome)


@dataclass(frozen=True, slots=True)
class Arguments:
    rules: Path
    workspace: Path
    kast: str
    timeout: int


class Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> Never:
        raise UnusableError(Outcome.INVALID_ARGUMENTS, message)


def positive(value: str) -> int:
    seconds = int(value)
    if seconds <= 0:
        raise ValueError(value)
    return seconds


def parse_arguments(argv: Sequence[str] | None) -> Arguments:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    _ = parser.add_argument("rules", type=Path, help="JSON file that names the forbidden edges")
    _ = parser.add_argument(
        "--workspace", type=Path, default=Path(), help="Gradle project root (default: .)"
    )
    _ = parser.add_argument(
        "--kast", default="kast", help="Kast command or path (default: kast on PATH)"
    )
    _ = parser.add_argument(
        "--timeout-seconds", type=positive, default=1200, help="limit for each Kast command"
    )
    values = parser.parse_args(argv)
    return Arguments(values.rules, values.workspace, values.kast, values.timeout_seconds)


def check(arguments: Arguments) -> tuple[Outcome, dict[str, object]]:
    edges = load_edges(arguments.rules)
    if not arguments.workspace.is_dir():
        detail = f"no such workspace: {arguments.workspace}"
        raise UnusableError(Outcome.INVALID_ARGUMENTS, detail)
    executable = shutil.which(arguments.kast)
    if executable is None:
        detail = f"no executable `{arguments.kast}`; install Kast or pass --kast"
        raise UnusableError(Outcome.KAST_UNAVAILABLE, detail)
    kast = Kast(str(Path(executable).absolute()), arguments.workspace, arguments.timeout)
    admit_contract(kast)
    verdicts = [(edge, judge(kast.ask(*question(edge)))) for edge in edges]
    return overall([outcome_of(verdict) for _, verdict in verdicts]), {
        "edges": [
            {**asdict(edge), "type": outcome_of(verdict), **evidence_of(verdict)}
            for edge, verdict in verdicts
        ]
    }


def main(argv: Sequence[str] | None = None) -> int:
    try:
        outcome, evidence = check(parse_arguments(argv))
    except UnusableError as error:
        outcome, evidence = error.outcome, {"detail": error.detail}
    print(json.dumps({"schema_version": SCHEMA_VERSION, "type": outcome, **evidence}))
    return exit_code(outcome)


if __name__ == "__main__":
    raise SystemExit(main())
