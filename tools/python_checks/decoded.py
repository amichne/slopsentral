"""Narrow decoded JSON and YAML, so that a wrong shape fails where a test reads it."""

from __future__ import annotations

from .sources import is_array, is_table


def table(value: object) -> dict[str, object]:
    if not is_table(value):
        message = f"expected an object, found {type(value).__name__}"
        raise TypeError(message)
    return value


def tables(value: object) -> list[dict[str, object]]:
    if not is_array(value):
        message = f"expected an array, found {type(value).__name__}"
        raise TypeError(message)
    return [table(item) for item in value]
