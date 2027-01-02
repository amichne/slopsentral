"""Run a command that can open only the named paths, and no network: `confine.py --read P --write P -- COMMAND`.

Landlock, a Linux security module, limits the paths. It has no rule for UDP or for a UNIX socket, so a
system call filter refuses every new socket. Both apply to the process and to everything it starts,
and need no root. The command does not start when the kernel cannot apply the whole rule.
"""

from __future__ import annotations

import argparse
import ctypes
import errno
import os
import platform
import stat
import struct
import sys
from pathlib import Path

CREATE_RULESET = 444
ADD_RULE = 445
RESTRICT_SELF = 446
PR_SET_NO_NEW_PRIVS = 38
PR_SET_SECCOMP = 22
SECCOMP_MODE_FILTER = 2
# For each machine, its name in the filter and the number of its `socket` call.
MACHINES = {"x86_64": (0xC000003E, 41), "aarch64": (0xC00000B7, 198)}
# io_uring can make a socket without the `socket` call.
IO_URING_SETUP = 425
# Calls from here on belong to the second interface of x86_64, which has its own `socket`.
OTHER_INTERFACE = 0x40000000
LOAD = 0x20
EQUAL = 0x15
AT_LEAST = 0x35
RETURN = 0x06
CALL_NUMBER = 0
CALL_MACHINE = 4
ALLOW = 0x7FFF0000
REFUSE = 0x00050000 | errno.EPERM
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


def without_sockets(library: ctypes.CDLL) -> None:
    """Refuse each new socket. A pair of connected sockets stays possible, and reaches nothing."""
    try:
        machine, socket = MACHINES[platform.machine()]
    except KeyError:
        message = f"no socket filter for the machine {platform.machine()}"
        raise ConfineError(message) from None
    # Each row: operation, steps to skip when it holds, steps to skip when it does not, value.
    rows = (
        (LOAD, 0, 0, CALL_MACHINE),
        (EQUAL, 0, 5, machine),
        (LOAD, 0, 0, CALL_NUMBER),
        (AT_LEAST, 3, 0, OTHER_INTERFACE),
        (EQUAL, 2, 0, socket),
        (EQUAL, 1, 0, IO_URING_SETUP),
        (RETURN, 0, 0, ALLOW),
        (RETURN, 0, 0, REFUSE),
    )
    program = b"".join(struct.pack("=HBBI", *row) for row in rows)
    held = ctypes.create_string_buffer(program, len(program))
    header = struct.pack("@HP", len(rows), ctypes.addressof(held))
    if library.prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, header, 0, 0):
        message = f"socket filter: {os.strerror(ctypes.get_errno())}"
        raise ConfineError(message)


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
    without_sockets(library)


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
