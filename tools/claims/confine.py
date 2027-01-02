"""Run a command that can open only the named paths, and no network: `confine.py --read P --write P -- COMMAND`.

Landlock, a Linux security module, applies the rule to the process and to everything it starts. It
needs no root. The command does not start when the kernel cannot apply the whole rule.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import stat
import sys
from pathlib import Path

CREATE_RULESET = 444
ADD_RULE = 445
RESTRICT_SELF = 446
PR_SET_NO_NEW_PRIVS = 38
RULE_PATH = 1
# Version 3 added truncation. Before it, a session could empty a file that it can only read.
# Version 4 added network rules.
NEEDED_VERSION = 4
EXECUTE = 1
WRITE_FILE = 2
READ_FILE = 4
READ_DIR = 8
TRUNCATE = 1 << 14
EVERY_RIGHT = (1 << 15) - 1
# To listen on a TCP port, and to connect to one. No rule permits either of them.
EVERY_PORT = 3
READ = EXECUTE | READ_FILE | READ_DIR
# A rule on a file, and not on a directory, accepts only these rights.
FILE_RIGHTS = EXECUTE | WRITE_FILE | READ_FILE | TRUNCATE


class ConfineError(Exception):
    """The kernel refused a part of the rule."""


def kernel(name: str, number: int, *arguments: object) -> int:
    library = ctypes.CDLL(None, use_errno=True)
    result: object = library.syscall(number, *arguments)
    if not isinstance(result, int) or result < 0:
        message = f"{name}: {os.strerror(ctypes.get_errno())}"
        raise ConfineError(message)
    return result


def version() -> int:
    """The Landlock version of this kernel, or 0."""
    if sys.platform != "linux":
        return 0
    try:
        return kernel("landlock", CREATE_RULESET, None, 0, 1)
    except ConfineError:
        return 0


def confine(read: list[Path], write: list[Path]) -> None:
    if version() < NEEDED_VERSION:
        message = f"Landlock version {NEEDED_VERSION} or later is needed, found {version()}"
        raise ConfineError(message)
    rights_handled = EVERY_RIGHT.to_bytes(8, sys.byteorder) + EVERY_PORT.to_bytes(8, sys.byteorder)
    handled = ctypes.create_string_buffer(rights_handled, len(rights_handled))
    ruleset = kernel("create ruleset", CREATE_RULESET, handled, len(rights_handled), 0)
    for paths, rights in ((read, READ), (write, EVERY_RIGHT)):
        for path in paths:
            handle = os.open(path, os.O_PATH)
            is_directory = stat.S_ISDIR(os.fstat(handle).st_mode)
            allowed = rights if is_directory else rights & FILE_RIGHTS
            rule = allowed.to_bytes(8, sys.byteorder) + handle.to_bytes(4, sys.byteorder)
            held = ctypes.create_string_buffer(rule, len(rule))
            _ = kernel(f"allow {path}", ADD_RULE, ruleset, RULE_PATH, held, 0)
            os.close(handle)
    library = ctypes.CDLL(None, use_errno=True)
    if library.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0):
        message = "no_new_privs was refused"
        raise ConfineError(message)
    _ = kernel("restrict", RESTRICT_SELF, ruleset, 0)
    os.close(ruleset)


class Values(argparse.Namespace):
    read: list[Path]
    write: list[Path]
    command: list[str]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--read", type=Path, action="append", default=[])
    _ = parser.add_argument("--write", type=Path, action="append", default=[])
    _ = parser.add_argument("command", nargs="+")
    values = parser.parse_args(namespace=Values())
    try:
        confine(values.read, values.write)
    except (ConfineError, OSError) as error:
        message = f"confine: {error}"
        raise SystemExit(message) from None
    os.execvp(values.command[0], values.command)  # noqa: S606


if __name__ == "__main__":
    main()
