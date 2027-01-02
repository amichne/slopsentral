"""Make one chosen effect of a Python program fail, or record every effect that it has.

`fault_sweep.py` installs this file as `sitecustomize.py` in the import path of the program. Python
raises an audit event before each file, process and network operation. An exception from the hook
takes the place of the operation, so the program sees the same exception as from a real failure.

`FAULT_PLAN` names the plan. The probe acts only in the process whose command line names the program.
Python has no audit event for `stat`, for a write to an open file, or for `fsync`.
"""

import errno
import json
import os
import resource
import signal
import socket
import sys
from pathlib import Path
from types import FrameType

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
    "os.truncate": "WRITE",
    "subprocess.Popen": "START",
    "os.exec": "START",
    "os.posix_spawn": "START",
    "os.system": "START",
    "socket.connect": "CONNECT",
    "socket.getaddrinfo": "CONNECT",
}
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


def classify(event: str, arguments: tuple[object, ...]) -> str | None:
    """The kind of effect, or `None` for an event that no fault applies to."""
    if event != "open":
        return EVENTS.get(event)
    match arguments:
        case (str() | bytes(), _, int(flags)):
            return "WRITE" if flags & WRITES else "READ"
        case _:  # `open` on a descriptor opens nothing new
            return None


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
        self.busy: bool = False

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
        _ = os.write(self.log, json.dumps(entry).encode() + b"\n")

    def hook(self, event: str, arguments: tuple[object, ...]) -> None:
        if self.busy or (event != "open" and event not in EVENTS):
            return
        kind = classify(event, arguments)
        if kind is None:
            return
        # The interpreter can open a file before the first frame, so the caller may be absent.
        found = self.site(sys._getframe().f_back)  # noqa: SLF001 -- the only access to the caller
        if found is None:
            return
        values = [text(value) for value in arguments]
        truncates = event == "open" and kind == "WRITE" and int(values[2]) & os.O_TRUNC != 0
        self.busy = True
        try:
            self.observe(kind, found, values, truncates=truncates)
        finally:
            self.busy = False

    def observe(
        self, kind: str, found: tuple[str, str, bool], values: list[str], *, truncates: bool
    ) -> None:
        site, function, removes = found
        kind = "REMOVE" if removes else kind
        detail = values[0] if values else ""
        if kind in CHANGES and self.outside(values):
            if Path(detail).parent not in SHARED:
                self.write({"kind": kind, "site": site, "function": function, "detail": OUTSIDE})
            raise PermissionError(errno.EPERM, "the program may change only its world", detail)
        entry = {"kind": kind, "site": site, "function": function}
        if self.fault == "":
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

    def path(self, detail: str) -> str:
        """The path in a form that is equal in two worlds."""
        return str(Path(detail).absolute()).replace(self.world, "{base}", 1)

    def outside(self, values: list[str]) -> bool:
        """Whether the program would change a real file of the user."""
        if values[0] == os.devnull or (
            len(values) > 1 and values[-1].isdigit() and values[0][:1] != "/"
        ):
            return False  # a name below an open directory, which the program reached by its path
        parent = os.path.realpath(Path(values[0]).absolute().parent)
        return not f"{parent}/".startswith(f"{self.world}/")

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
        return
    limit = int(text(plan["largest_file"]))
    if limit >= 0:
        # Python ignores SIGXFSZ, so a write past the limit gives `OSError`, as a full disk does.
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
    sys.addaudithook(Probe(plan).hook)


install()
