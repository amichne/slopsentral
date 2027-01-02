"""Run one command that can change files only in one directory, and stop all that it started.

    python -IS fault_sandbox.py DIRECTORY COMMAND [ARGUMENT ...]

On Linux, the kernel applies the limit (Landlock), so each child process has it in any language. It
covers the content and the names of files. It does not cover a change of mode, owner or time. On
another system this command sets no limit, and the audit hook of `fault_probe.py` is the only guard.

The exit status is that of the command, or 125 when the sandbox fails. When a signal ended the command, it ends this process too.
"""

import contextlib
import ctypes
import os
import signal
import struct
import sys
from pathlib import Path
from typing import Final, NoReturn

CREATE_RULESET: Final = 444
ADD_RULE: Final = 445
RESTRICT_SELF: Final = 446
VERSION_FLAG = 1
PATH_BENEATH = 1
SET_NO_NEW_PRIVILEGES = 38
SET_CHILD_SUBREAPER = 36
OLDEST_VERSION = 3
"""Version 2 can permit a rename between two directories, and version 3 can refuse a truncation."""
WRITE_FILE: Final[int] = 1 << 1
TRUNCATE: Final[int] = 1 << 14
# Remove a directory or a file, make each of the seven types of file, and rename between directories.
CHANGE_NAMES: Final[int] = sum(1 << bit for bit in range(4, 14))
DEVICES = ("/dev/null", "/dev/zero", "/dev/full", "/dev/tty", "/dev/ptmx", "/dev/pts")
FAILED_EXIT = 125


def failure(name: str, error: OSError) -> int:
    _ = os.write(2, f"{name}: {error}\n".encode())
    return FAILED_EXIT


def kernel_limits() -> bool:
    """Whether this kernel can hold a process and all its children to one directory."""
    if sys.platform != "linux":
        return False
    return ctypes.CDLL(None).syscall(CREATE_RULESET, None, 0, VERSION_FLAG) >= OLDEST_VERSION


def confine(directory: Path) -> None:
    """Hold this process and each child of it to the directory. Nothing can remove the limit."""
    library = ctypes.CDLL(None, use_errno=True)

    def call(number: int, *arguments: object) -> int:
        result = library.syscall(number, *arguments)
        if result < 0:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code))
        return int(result)

    every = WRITE_FILE | TRUNCATE | CHANGE_NAMES
    rules = call(CREATE_RULESET, struct.pack("=Q", every), 8, 0)
    devices = {path: WRITE_FILE | TRUNCATE for path in map(Path, DEVICES) if path.exists()}
    for path, permitted in {directory: every, **devices}.items():
        opened = os.open(path, os.O_PATH | os.O_CLOEXEC)
        _ = call(ADD_RULE, rules, PATH_BENEATH, struct.pack("=Qi", permitted, opened), 0)
        os.close(opened)
    if library.prctl(SET_NO_NEW_PRIVILEGES, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "no_new_privs")
    _ = call(RESTRICT_SELF, rules, 0)
    os.close(rules)


def start(directory: Path, command: list[str]) -> NoReturn:
    """Become the command. This runs in the new process."""
    try:
        os.setsid()
        if kernel_limits():
            confine(directory)
        for ignored in (signal.SIGPIPE, signal.SIGXFSZ):  # Python ignores them, a command does not
            _ = signal.signal(ignored, signal.SIG_DFL)
        os.execv(command[0], command)  # noqa: S606 -- the sweep gives the whole command
    except OSError as error:
        os._exit(failure("SANDBOX_NOT_STARTED", error))


def lists_children() -> bool:
    """Whether the system names the children of a process. Without that, only the process group of
    the command ends with it, and a process that left the group can stay."""
    return sys.platform == "linux" and Path(f"/proc/self/task/{os.getpid()}/children").is_file()


def adopted() -> list[int]:
    """The child processes of this process. It gets each child whose parent ended."""
    found: list[int] = []
    threads = Path("/proc/self/task")
    for thread in threads.iterdir() if lists_children() else ():
        children = (thread / "children").read_text(encoding="ascii")
        found += [int(number) for number in children.split()]
    return found


def stop_all(child: int) -> int:
    """Stop the command and each process that it started. Return the wait status of the command."""
    status = 0
    # The group still has the number of the child, because nothing collected the child before.
    for stop in (os.killpg, os.kill):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            stop(child, signal.SIGKILL)
    while True:
        for process in adopted():
            os.kill(process, signal.SIGKILL)
            _, state = os.waitpid(process, 0)
            if process == child:
                status = state
        try:
            ended, state = os.waitpid(-1, os.WNOHANG if lists_children() else 0)
        except ChildProcessError:
            return status
        if ended == child:
            status = state


def interrupt(number: int, _frame: object) -> NoReturn:
    raise SystemExit(128 + number)


def main(arguments: list[str]) -> int:
    directory, *command = arguments
    if lists_children():
        _ = ctypes.CDLL(None).prctl(SET_CHILD_SUBREAPER, 1, 0, 0, 0)
    _ = signal.signal(signal.SIGTERM, interrupt)
    child = os.fork()
    if child == 0:
        start(Path(directory), command)
    try:
        try:
            _ = os.waitid(os.P_PID, child, os.WEXITED | os.WNOWAIT)
        finally:
            _ = signal.signal(signal.SIGTERM, signal.SIG_IGN)
    finally:  # also when the signal comes between the two statements above
        try:
            status = stop_all(child)
        except OSError as error:
            raise SystemExit(failure("SANDBOX_NOT_STOPPED", error)) from error
    if os.WIFSIGNALED(status):
        number = os.WTERMSIG(status)
        if number != signal.SIGKILL:
            _ = signal.signal(number, signal.SIG_DFL)
        os.kill(os.getpid(), number)
    return os.waitstatus_to_exitcode(status)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
