"""`slow-reader`: the time and the answers of the JSON reader for hostile text."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

# Prints the code of a rejection and its message, or the value.
READ = """
import json, sys
sys.path.insert(0, '.')
from xchg.jsonvalue import Rejected, load
try:
    print(json.dumps(['OK', repr(load(eval(sys.argv[1]), 'file.json'))[:200]]))
except Rejected as error:
    print(json.dumps([error.code, str(error)]))
"""
SECONDS = 10
LONGEST = 300


def read(data: str) -> list[str]:
    """The answer for the bytes that the expression `data` gives, within the time limit."""
    done = subprocess.run(
        [sys.executable, "-B", "-c", READ, data],
        capture_output=True,
        text=True,
        check=True,
        timeout=SECONDS,
    )
    found: list[str] = json.loads(done.stdout)
    return found


def gives(data: str, code: str, *also: str) -> Callable[[], bool]:
    def part() -> bool:
        found = read(data)
        return found[0] == code and all(text in found[1] for text in also)

    return part


def short(data: str, code: str) -> Callable[[], bool]:
    def part() -> bool:
        found = read(data)
        return found[0] == code and len(found[1]) < LONGEST and "file.json" in found[1]

    return part


PARTS = {
    "fast_escaped_quotes": gives("b'\"' + b'\\\\\"' * 131072", "INVALID_JSON"),
    "fast_escaped_quotes_later": gives("b'[1, \"' + b'\\\\\"' * 131072", "INVALID_JSON"),
    "fast_open_string": gives("b'\"' + b'a' * 262144", "INVALID_JSON"),
    "fast_backslashes": gives("b'\"' + b'\\\\' * 262143", "INVALID_JSON"),
    "fast_mixed": gives("b'\"' + b'a\\\\\"' * 87381", "INVALID_JSON"),
    "fast_arrays": gives("b'[' * 4194304", "NESTING_TOO_DEEP"),
    "fast_valid": gives("b'\"' + b'\\\\\"' * 131072 + b'\"'", "OK"),
    "depth_100": gives("b'[' * 100 + b']' * 100", "OK"),
    "depth_101": gives("b'[' * 101 + b']' * 101", "NESTING_TOO_DEEP", "100"),
    "depth_in_text": gives("b'\"' + b'[' * 500 + b'\"'", "OK"),
    "depth_after_text": gives("b'[\"\\\\\"]\", ' + b'[' * 100 + b']' * 101", "NESTING_TOO_DEEP"),
    "short_number": short("b'[' + b'1' * 400 + b'e999999]' + b' ' * 9", "NON_FINITE_NUMBER"),
    "short_name": short(
        "b'{\"' + b'n' * 1000000 + b'\": 1, \"' + b'n' * 1000000 + b'\": 2}'", "DUPLICATE_FIELD"
    ),
    "small_number": gives("b'[NaN]'", "NON_FINITE_NUMBER", "NaN"),
    "small_name": gives('b\'{"a": 1, "a": 2}\'', "DUPLICATE_FIELD", "'a'"),
    "surrogate": gives("b'\"\\\\ud800\"'", "LONE_SURROGATE"),
}
