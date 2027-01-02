"""Make one chosen effect of a Python program fail, or record every effect that it has.

`fault_sweep.py` installs this file as `sitecustomize.py` in the import path of the program. Python
raises an audit event before each file, process and network operation. An exception from the hook
takes the place of the operation, so the program sees the same exception as from a real failure.

`FAULT_PLAN` names the plan. A fault applies only to the process whose command line names the program.
In another Python process, the probe refuses a change outside the world and does nothing else.
Python has no audit event for `stat`, for a write to an open file, or for `fsync`.
"""

import errno
import fcntl
import json
import os
import resource
import signal
import socket
import sys
import threading
from pathlib import Path
from types import FrameType
from typing import NoReturn

EVENTS = {
    "os.listdir": "LIST",
    "os.scandir": "LIST",
    "os.mkdir": "MAKE",
    "os.link": "MAKE",
    "os.symlink": "MAKE",
    "os.rename": "RENAME",
    "os.remove": "REMOVE",
    "os.rmdir": "REMOVE",
    "os.chmod": "MODE",
    "os.chown": "MODE",
    "os.utime": "MODE",
    "os.setxattr": "MODE",
    "os.removexattr": "MODE",
    "os.chflags": "MODE",
    "os.truncate": "WRITE",
    "subprocess.Popen": "START",
    "os.exec": "START",
    "os.posix_spawn": "START",
    "socket.connect": "CONNECT",
    "socket.getaddrinfo": "CONNECT",
}
# The arguments of each change that name a changed path, each with the argument that can hold an open
# directory for it. The target of a link is not changed.
PLACES: dict[str, tuple[tuple[int, int | None], ...]] = {
    "open": ((0, None),),
    "os.truncate": ((0, None),),
    "os.remove": ((0, 1),),
    "os.rmdir": ((0, 1),),
    "os.mkdir": ((0, 2),),
    "os.chmod": ((0, 2),),
    "os.chown": ((0, 3),),
    "os.utime": ((0, 3),),
    "os.link": ((0, 2), (1, 3)),  # a second name of a real file would let the program change it
    "os.symlink": ((1, 2),),
    "os.rename": ((0, 2), (1, 3)),
}
# A write to one of these changes no file. A pipe or a socket has no path at all.
STREAMS = frozenset(
    f"/dev/{name}" for name in ("null", "zero", "full", "tty", "stdout", "stderr", "fd/1", "fd/2")
)
ERRORS = {
    "GONE": errno.ENOENT,
    "DENIED": errno.EACCES,
    "NO_SPACE": errno.ENOSPC,
    "UNREADABLE": errno.EIO,
    "CROSS_DEVICE": errno.EXDEV,
    "REFUSED": errno.ECONNREFUSED,
    "TIMED_OUT": errno.ETIMEDOUT,
}
OUTSIDE = "OUTSIDE"
# Python itself tries these when `TMPDIR` is not usable. The probe refuses them too.
SHARED = frozenset({Path("/tmp"), Path("/var/tmp"), Path("/usr/tmp")})  # noqa: S108 -- never written
CHILD_FAULTS = frozenset({"FAILED", "DIED"})
CHANGES = frozenset({"WRITE", "MAKE", "RENAME", "REMOVE", "MODE"})
WRITES = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def text(value: object) -> str:
    return os.fsdecode(value) if isinstance(value, (str, bytes)) else str(value)


def is_stream(path: str) -> bool:
    """Whether a write to the path changes no file."""
    if path in STREAMS or "/../" in path:
        return path in STREAMS
    return path.startswith(("/dev/pts/", "/dev/fd/")) and not Path(path).is_file()


def opened(descriptor: int) -> str:
    """The real path of an open file or directory, or an empty text. A pipe has no path, and the
    operation itself reports a number that is not open."""
    try:
        if sys.platform == "darwin":
            return os.fsdecode(fcntl.fcntl(descriptor, fcntl.F_GETPATH, bytes(1024)).rstrip(b"\0"))
        path = str(Path(f"/proc/self/fd/{descriptor}").readlink())
    except OSError:
        return ""
    return "" if path.startswith("/memfd:") else path


def located(arguments: tuple[object, ...], name: int, directory: int | None) -> str:
    """The absolute path that an event names, by a path, a descriptor, or a name in an open
    directory."""
    place = arguments[name] if name < len(arguments) else ""
    if isinstance(place, int):
        return opened(place)
    path = text(place)
    base = -1 if directory is None else arguments[directory]
    if path == "" or path.startswith("/") or not isinstance(base, int) or base < 0:
        return str(Path(path).absolute())
    folder = opened(base)
    return str(Path(folder, path)) if folder else ""


def classify(event: str, arguments: tuple[object, ...]) -> str | None:
    """The kind of effect, or `None` for an event that no fault applies to."""
    if event != "open":
        return EVENTS.get(event)
    match arguments:
        case (str() | bytes(), _, int(flags)):
            return "WRITE" if flags & WRITES else "READ"
        case _:  # `open` on a descriptor opens nothing new
            return None


class Inside(threading.local):
    """Whether this thread runs the probe, whose own file operations raise events too. Each thread
    has its own value, because the program can change a file while another thread is in the probe."""

    probe: bool = False


class Probe:
    def __init__(self, plan: dict[str, object]) -> None:
        self.scope: str = text(plan["scope"])
        self.log: int = os.open(text(plan["log"]), os.O_WRONLY | os.O_CREAT | os.O_APPEND)
        self.rules: str = text(plan["rules"])
        self.world: str = text(plan["world"])
        # An empty fault records only.
        self.fault: str = text(plan["fault"])
        self.target: tuple[str, str] = (text(plan["kind"]), text(plan["site"]))
        self.remaining: int = int(text(plan["nth"]))
        # A user who may not read a path may not read it at any time, or from any line.
        self.denied: str = text(plan["denied"])
        self.full_disk: bool = int(text(plan["largest_file"])) >= 0
        self.inside: Inside = Inside()

    def site(self, frame: FrameType | None) -> tuple[str, str, bool] | None:
        """The innermost line of the program that led to the event, its function, and whether
        `shutil.rmtree` is between them, which opens each directory that it removes."""
        removes = False
        while frame is not None:
            name = frame.f_code.co_filename
            removes = removes or frame.f_code.co_name == "rmtree"
            if name.startswith("<frozen importlib"):
                return None  # an import reads code, and a missing module is not an effect
            if name.startswith(self.scope):
                place = f"{name.removeprefix(self.scope)}:{frame.f_lineno}"
                return place, frame.f_code.co_qualname, removes
            frame = frame.f_back
        return None

    def write(self, entry: dict[str, str]) -> None:
        """A full disk must fail the writes of the program and not this one."""
        if self.full_disk:
            limits = resource.getrlimit(resource.RLIMIT_FSIZE)
            resource.setrlimit(resource.RLIMIT_FSIZE, (limits[1], limits[1]))
            _ = os.write(self.log, json.dumps(entry).encode() + b"\n")
            resource.setrlimit(resource.RLIMIT_FSIZE, limits)
        else:
            _ = os.write(self.log, json.dumps(entry).encode() + b"\n")

    def hook(self, event: str, arguments: tuple[object, ...]) -> None:
        if self.inside.probe or (event != "open" and event not in EVENTS):
            return
        kind = classify(event, arguments)
        if kind is None:
            return
        # The interpreter can open a file before the first frame, so the caller may be absent.
        found = self.site(sys._getframe().f_back)  # noqa: SLF001 -- the only access to the caller
        if found is None:
            self.guard(event, arguments)  # a thread can call a function that it got as a value
            return
        values = [text(value) for value in arguments]
        truncates = event == "open" and kind == "WRITE" and int(values[2]) & os.O_TRUNC != 0
        self.inside.probe = True
        try:
            self.observe(
                kind, found, values, self.outside(event, kind, arguments), truncates=truncates
            )
        finally:
            self.inside.probe = False

    def observe(
        self,
        kind: str,
        found: tuple[str, str, bool],
        values: list[str],
        outside: str | None,
        *,
        truncates: bool,
    ) -> None:
        site, function, removes = found
        kind = "REMOVE" if removes else kind
        detail = values[0] if values else ""
        if kind in CHANGES and outside is not None:
            self.refuse({"kind": kind, "site": site, "function": function}, outside)
        entry = {"kind": kind, "site": site, "function": function}
        if self.fault == "":
            if self.full_disk:
                return  # only the normal run needs the list of effects
            self.write({**entry, "detail": detail, "path": self.path(detail)})
            return
        if (kind, site) == self.target:
            self.remaining -= 1
            chosen = self.remaining == 0
        else:
            chosen = False
        if chosen or (kind == self.target[0] and self.denied == self.path(detail)):
            self.write({**entry, "detail": "HIT"})
            self.fail(detail, truncates=truncates)

    def refuse(self, entry: dict[str, str], outside: str) -> NoReturn:
        if Path(outside).parent not in SHARED:
            self.write({**entry, "detail": OUTSIDE})
        raise PermissionError(errno.EPERM, "the program may change only its world", outside)

    def guard(self, event: str, arguments: tuple[object, ...]) -> None:
        """Refuse a change outside the world. This is the whole hook of a process that the program
        started, and it makes no fault."""
        kind = classify(event, arguments)
        if self.inside.probe or kind not in CHANGES:
            return
        self.inside.probe = True
        try:
            outside = self.outside(event, kind, arguments)
            if outside is not None:
                entry = {
                    "kind": kind,
                    "site": Path(sys.argv[0]).name,
                    "function": "a child or thread",
                }
                self.refuse(entry, outside)
        finally:
            self.inside.probe = False

    def path(self, detail: str) -> str:
        """The path in a form that is equal in two worlds."""
        return str(Path(detail).absolute()).replace(self.world, "{base}", 1)

    def outside(self, event: str, kind: str, arguments: tuple[object, ...]) -> str | None:
        """A path outside the world that the program would change, or `None`."""
        for name, directory in PLACES.get(event, ((0, None),)):
            path = located(arguments, name, directory)
            if not path.startswith("/") or (kind == "WRITE" and is_stream(path)):
                continue
            # A write and a change of mode follow a link. The other changes act on the name itself.
            real = (
                os.path.realpath(path)
                if kind in {"WRITE", "MODE"}
                else str(Path(os.path.realpath(Path(path).parent), Path(path).name))
            )
            if not real.startswith(f"{self.world}/"):
                return path
        return None

    def fail(self, detail: str, *, truncates: bool) -> None:
        # A full disk and a kill come after the open, when the old content is already gone.
        if truncates and self.fault in {"NO_SPACE", "KILLED"} and Path(detail).is_file():
            os.truncate(detail, 0)
        if self.fault == "KILLED":
            os.kill(os.getpid(), signal.SIGKILL)
        if self.fault in CHILD_FAULTS:
            rule = {"tool": Path(detail).name, "fault": self.fault, "times": 1}
            _ = Path(self.rules).write_text(json.dumps([rule]), encoding="utf-8")
            return
        if self.fault == "UNRESOLVED":
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        number = ERRORS[self.fault]
        raise OSError(number, os.strerror(number), detail)


def install() -> None:
    location = os.environ.get("FAULT_PLAN", "")
    if location == "":
        return
    plan: dict[str, object] = json.loads(Path(location).read_text(encoding="utf-8"))
    if text(plan["program"]) not in {os.path.realpath(name) for name in sys.orig_argv[1:3]}:
        sys.addaudithook(Probe(plan).guard)
        return
    limit = int(text(plan["largest_file"]))
    if limit >= 0:
        # Python ignores SIGXFSZ, so a write past the limit gives `OSError`, as a full disk does.
        _, most = resource.getrlimit(resource.RLIMIT_FSIZE)
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit, most))
    sys.addaudithook(Probe(plan).hook)


install()
