# Written by tools/governs_matcher.py from src/xchg/jsonvalue.py of the pinned xchg.
"""Typed access to untrusted JSON and the single rejection type for boundary failures."""

from __future__ import annotations

import json
import math
import re
from enum import Enum, auto
from typing import TYPE_CHECKING, Never

if TYPE_CHECKING:
    from collections.abc import Set as AbstractSet
    from enum import StrEnum

type Json = None | bool | int | float | str | list[Json] | dict[str, Json]
type JsonObject = dict[str, Json]

MAX_DEPTH = 100
"""How many objects and arrays of a host file may hold each other. Real files need under ten."""

# One pass over any text, also one that is not JSON. No repeat gives a character back (`*+`, `++`),
# and the closing quote is optional, so a string without one matches to the end of the text. With a
# required quote that match fails, and the search starts again at each later quote.
_STRUCTURE = re.compile(r'"(?:[^"\\]++|\\.)*+"?|[\[\]{}]', re.DOTALL)
IDENTITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


_SHOWN_CHARACTERS = 40
"""How much of a number or a field name a rejection repeats. Either can hold megabytes."""


class _Depth(Enum):
    """Whether the recursive parser may read a document."""

    WITHIN_LIMIT = auto()
    PAST_LIMIT = auto()


class Rejected(Exception):  # noqa: N818 - the outcome name is part of the CLI contract.
    """A boundary input, path, or output that xchg refuses, with a stable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def load(data: bytes, where: str, max_depth: int = MAX_DEPTH) -> Json:
    """Parse one JSON document. This is the only parser, so `dumps` can write every value.

    Its numbers are finite, its strings encode as UTF-8, its depth is bounded, and no object
    holds a name twice.
    """

    def refuse(number: str) -> Never:
        shown = f"{number[:_SHOWN_CHARACTERS]}{_cut(number)}"
        raise Rejected("NON_FINITE_NUMBER", f"{where} holds {shown}, which is not a finite number")

    def finite(number: str) -> float:
        value = float(number)
        return value if math.isfinite(value) else refuse(number)

    def fields(pairs: list[tuple[str, Json]]) -> JsonObject:
        found: JsonObject = {}
        for name, value in pairs:
            if name in found:
                shown = f"{name[:_SHOWN_CHARACTERS]!r}{_cut(name)}"
                raise Rejected(
                    "DUPLICATE_FIELD", f"{where} holds the field {shown} twice in one object"
                )
            found[name] = value
        return found

    try:
        document = data.decode("utf-8")
        match _depth(document, max_depth):
            case _Depth.PAST_LIMIT:
                raise Rejected(
                    "NESTING_TOO_DEEP", f"{where} nests objects and arrays past {max_depth} levels"
                )
            case _Depth.WITHIN_LIMIT:
                value: Json = json.loads(
                    document, parse_constant=refuse, parse_float=finite, object_pairs_hook=fields
                )
    except ValueError as error:
        raise Rejected("INVALID_JSON", f"{where} is not readable UTF-8 JSON") from error
    if not encodable(json.dumps(value, ensure_ascii=False)):
        raise Rejected("LONE_SURROGATE", f"{where} holds half of a surrogate pair")
    return value


def _depth(document: str, max_depth: int) -> _Depth:
    """Count the nesting without recursion, up to the first level past the limit."""
    depth = 0
    for match in _STRUCTURE.finditer(document):
        mark = match[0]
        depth += (mark in ("[", "{")) - (mark in ("]", "}"))
        if depth > max_depth:
            return _Depth.PAST_LIMIT
    return _Depth.WITHIN_LIMIT


def _cut(text: str) -> str:
    """What follows the shown start of a text: nothing, or a mark and the length of the whole."""
    return "" if len(text) <= _SHOWN_CHARACTERS else f"... ({len(text)} characters)"


def encodable(value: str) -> bool:
    """Whether UTF-8 can hold a string. A lone surrogate, as in a non-UTF-8 file name, cannot."""
    try:
        _ = value.encode()
    except UnicodeEncodeError:
        return False
    return True


def dumps(value: Json) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()


def obj(value: Json, where: str) -> JsonObject:
    if not isinstance(value, dict):
        raise Rejected("INVALID_SHAPE", f"{where} must be an object")
    return value


def array(value: Json, where: str) -> list[Json]:
    if not isinstance(value, list):
        raise Rejected("INVALID_SHAPE", f"{where} must be an array")
    return value


def string(value: Json, where: str) -> str:
    """A string that may be empty, for a type that checks its own content."""
    if not isinstance(value, str):
        raise Rejected("INVALID_SHAPE", f"{where} must be a string")
    return value


def text(value: Json, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise Rejected("INVALID_SHAPE", f"{where} must be a non-empty string")
    return value


def optional_text(raw: JsonObject, key: str, where: str) -> str | None:
    value = raw.get(key)
    return None if value is None else text(value, f"{where}.{key}")


def texts(value: Json, where: str) -> tuple[str, ...]:
    return tuple(text(item, f"{where}[]") for item in array(value, where))


def identity(value: Json, where: str) -> str:
    name = text(value, where)
    if not IDENTITY.fullmatch(name):
        raise Rejected("INVALID_NAME", f"{where} is not a path-safe identity")
    return name


def member[E: StrEnum](kinds: type[E], value: Json, where: str) -> E:
    """Parse a string into a closed set of names."""
    name = text(value, where)
    try:
        return kinds(name)
    except ValueError as error:
        choices = ", ".join(kinds)
        raise Rejected("INVALID_SHAPE", f"{where} is {name!r}, not one of {choices}") from error


def exact(raw: JsonObject, allowed: set[str], where: str) -> JsonObject:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise Rejected("UNKNOWN_FIELD", f"{where} has unknown field {unknown[0]!r}")
    return raw


def without(raw: JsonObject, keys: AbstractSet[str]) -> JsonObject:
    return {key: value for key, value in raw.items() if key not in keys}
