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
"""Reject the Python that a type checker accepts, although it hides a case or a type error.

`no-catch-all`: a bare `case _` or `case name` after class or enum patterns. A new variant would
enter that branch silently. `case _: assert_never(value)` stays legal. A `match` that has a literal,
sequence or mapping pattern, or a built-in class such as `case int():`, reads open data, so it needs
its fallback.

`no-type-escape`: `typing.Any`, `typing.cast`, and a comment that silences a type checker.

This is a syntax check. It does not see a `match` over a `Literal` type, an `else` after `isinstance`,
or a result that `_ = call()` discards. The report is the input of `finding_baseline.py`.
"""

from __future__ import annotations

import argparse
import ast
import builtins
import io
import json
import re
import tokenize
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

CATCH_ALL = "no-catch-all"
ESCAPE = "no-type-escape"
TYPING = frozenset({"typing", "typing_extensions"})
ESCAPES = frozenset({"*", "Any", "cast", "no_type_check"})
# Only `pyright: strict` strengthens a file. Every other checker directive can weaken it.
SILENCER = re.compile(
    r"#\s*(?:type\s*:\s*ignore|(?:pyright|pyrefly|mypy|ty)\s*:(?!\s*strict\s*(?:#|$)))"
)


@dataclass(frozen=True, slots=True, order=True)
class Finding:
    path: str
    line: int
    rule: str


def is_catch_all(case: ast.match_case) -> bool:
    return case.guard is None and isinstance(case.pattern, ast.MatchAs) and not case.pattern.pattern


def proves_never(case: ast.match_case) -> bool:
    match case.body:
        case [ast.Expr(ast.Call(function)) | ast.Return(ast.Call(function))]:
            return ast.unparse(function).split(".")[-1] == "assert_never"
        case _:
            return False


def is_closed(pattern: ast.pattern) -> bool:
    """A class outside `builtins`, or a dotted name such as an enum member, names one variant."""
    if isinstance(pattern, ast.MatchClass):
        return not (isinstance(pattern.cls, ast.Name) and hasattr(builtins, pattern.cls.id))
    if isinstance(pattern, ast.MatchAs) and pattern.pattern is not None:
        return is_closed(pattern.pattern)
    if isinstance(pattern, ast.MatchOr):
        return all(map(is_closed, pattern.patterns))
    return isinstance(pattern, ast.MatchValue) and isinstance(pattern.value, ast.Attribute)


def catch_alls(tree: ast.AST) -> Iterator[int]:
    for node in ast.walk(tree):
        if not isinstance(node, ast.Match):
            continue
        named = [case.pattern for case in node.cases if not is_catch_all(case)]
        if named and all(map(is_closed, named)):
            for case in filter(is_catch_all, node.cases):
                if not proves_never(case):
                    yield case.pattern.lineno


def escapes(tree: ast.AST) -> Iterator[int]:
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {alias.asname or alias.name for alias in node.names if alias.name in TYPING}
        elif isinstance(node, ast.ImportFrom) and node.module in TYPING:
            yield from (alias.lineno for alias in node.names if alias.name in ESCAPES)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in ESCAPES:
            owner = node.value
            if isinstance(owner, ast.Name) and owner.id in modules:
                yield node.lineno


def silencers(source: str) -> Iterator[int]:
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and SILENCER.search(token.string):
            yield token.start[0]


def scan(path: Path) -> Iterator[Finding]:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for line in catch_alls(tree):
        yield Finding(path.as_posix(), line, CATCH_ALL)
    for line in (*escapes(tree), *silencers(source)):
        yield Finding(path.as_posix(), line, ESCAPE)


def select(paths: Iterable[Path]) -> tuple[list[Path], list[str]]:
    """The files to read, and the directories that cannot be read.

    A named file is always read, so a script without a suffix can be checked too.
    """
    unreadable: list[OSError] = []
    files: set[Path] = set()
    for path in paths:
        if not path.is_dir():
            files.add(path)
            continue
        for folder, _, names in path.walk(on_error=unreadable.append):
            files.update(folder / name for name in names if name.endswith(".py"))
    return sorted(files), [str(error.filename) for error in unreadable]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    _ = parser.add_argument("paths", nargs="+", type=Path, help="files or directories to read")
    paths: list[Path] = parser.parse_args(argv).paths
    files, unparsed = select(paths)
    findings: list[Finding] = []
    for file in files:
        try:
            findings.extend(scan(file))
        except (OSError, SyntaxError, ValueError):
            unparsed.append(file.as_posix())
    report = {
        "schema_version": 1,
        "files": len(files),
        "unparsed": unparsed,
        "findings": [asdict(finding) for finding in sorted(findings)],
    }
    print(json.dumps(report, indent=2))
    if unparsed or not files:
        return 2
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
