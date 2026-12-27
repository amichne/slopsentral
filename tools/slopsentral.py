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
"""Manage Slopsentral plugins and inspect Kotlin package layout."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import zlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Literal, Self, TypeGuard

REPOSITORY = "amichne/slopsentral"
API = f"https://api.github.com/repos/{REPOSITORY}"
DOWNLOAD = f"https://github.com/{REPOSITORY}/releases/download"
MAX_BYTES = 64 * 1024 * 1024
CURL_HTTP_RETURNED_ERROR = 22
GH_AUTH_REQUIRED = 4
DOWNLOAD_TIMEOUT = 65
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\Z")
IDENTITY = re.compile(r"[a-z][a-z0-9-]*\Z")
LAYOUT_HELPER = "kotlin-horizontalization-check"
COMMAND_FILES = ("slopsentral.py", "slopsentral.py.lock", LAYOUT_HELPER, LAYOUT_HELPER + ".lock")
AUDIT_FILES = ("session_audit.py", "audit_history.py")


class PluginName(str):
    __slots__ = ()

    def __new__(cls, value: str) -> Self:
        if not IDENTITY.fullmatch(value):
            message = "Use a plugin identifier with lowercase letters, digits, and hyphens."
            raise ValueError(message)
        return super().__new__(cls, value)


class Action(StrEnum):
    INSTALL = "install"
    UPDATE = "update"
    REMOVE = "remove"


class Host(StrEnum):
    CODEX = "codex"
    COPILOT = "copilot"
    AMP = "amp"
    PI = "pi"
    CLAUDE = "claude"


type NativeHost = Literal[Host.CODEX, Host.COPILOT, Host.CLAUDE]
NATIVE_HOSTS = frozenset({Host.CODEX, Host.COPILOT, Host.CLAUDE})
CLAUDE_REF = "harness/claude"


class AllPlugins(StrEnum):
    ALL = "all"


type Selection = tuple[PluginName, ...] | AllPlugins


class Marketplace(StrEnum):
    ABSENT = "absent"
    REGISTERED = "registered"


class Reason(StrEnum):
    HOST_UNAVAILABLE = "HOST_UNAVAILABLE"
    HOST_FAILED = "HOST_FAILED"
    INVALID_RECORD = "INVALID_RECORD"
    FOREIGN_SOURCE = "FOREIGN_SOURCE"
    PLUGIN_DISABLED = "PLUGIN_DISABLED"
    NOT_INSTALLED = "NOT_INSTALLED"
    DOWNLOAD_FAILED = "DOWNLOAD_FAILED"
    INVALID_RELEASE = "INVALID_RELEASE"
    CHECKSUM_MISMATCH = "CHECKSUM_MISMATCH"
    UNSAFE_ARCHIVE = "UNSAFE_ARCHIVE"
    OWNERSHIP_CONFLICT = "OWNERSHIP_CONFLICT"
    IO_FAILED = "IO_FAILED"
    TERMINAL_REQUIRED = "TERMINAL_REQUIRED"
    SELECTOR_FAILED = "SELECTOR_FAILED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class Rejected:
    reason: Reason
    detail: str


type Result[T] = T | Rejected


def mapping(value: object) -> TypeGuard[Mapping[object, object]]:
    return isinstance(value, Mapping)


def sequence(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def parse(data: bytes) -> Result[object]:
    try:
        result: object = json.loads(data)
    except ValueError:
        return Rejected(Reason.INVALID_RECORD, "Expected JSON.")
    return result


def gum_environment() -> dict[str, str]:
    # Personal GUM_* options would change selector and spinner behavior.
    return {key: value for key, value in os.environ.items() if not key.startswith("GUM_")}


def duration(seconds: float) -> str:
    if seconds < 10:  # noqa: PLR2004
        return f"{seconds:.1f}s"
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes}m{rest:02d}s" if minutes else f"{rest}s"


# The spinner child exits when the step ends or when this process disappears.
SPINNER_CHILD = 'while [ ! -e "$1" ] && kill -0 "$2" 2>/dev/null; do sleep 0.1; done'


@dataclass
class Spinner:
    child: subprocess.Popen[bytes]
    stop: Path
    directory: tempfile.TemporaryDirectory[str]
    stopping: threading.Event = field(default_factory=threading.Event)
    watcher: threading.Thread | None = None

    @staticmethod
    def start(label: str) -> Spinner | None:
        gum = shutil.which("gum")
        if gum is None or not sys.stdin.isatty():
            return None
        directory = tempfile.TemporaryDirectory(prefix="slopsentral-progress-")
        stop = Path(directory.name) / "stop"
        try:
            spin = (gum, "spin", "--title", label, "--", "sh", "-c", SPINNER_CHILD)
            child = subprocess.Popen(
                [*spin, "sh", str(stop), str(os.getpid())],
                stdout=subprocess.DEVNULL,
                env=gum_environment(),
            )
        except OSError:
            directory.cleanup()
            return None
        spinner = Spinner(child, stop, directory)
        spinner.watcher = threading.Thread(target=spinner.watch, daemon=True)
        spinner.watcher.start()
        return spinner

    def watch(self) -> None:
        # Gum reads Ctrl-C as a key; forward it so the step stops like a terminal interrupt.
        if self.child.wait() == 130 and not self.stopping.is_set():  # noqa: PLR2004
            os.kill(os.getpid(), signal.SIGINT)

    def finish(self) -> None:
        self.stopping.set()
        self.stop.touch()
        try:
            _ = self.child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.child.terminate()
            _ = self.child.wait()
        if self.watcher is not None:
            self.watcher.join()
        self.directory.cleanup()


def step[T](label: str, work: Callable[[], Result[T]]) -> Result[T]:
    """Show a Gum spinner, or a plain line, while work runs; then its outcome and duration."""
    if not sys.stderr.isatty():
        return work()
    started = time.monotonic()
    spinner = Spinner.start(label)
    if spinner is None:
        print(f"… {label}", file=sys.stderr, flush=True)
    succeeded = False
    try:
        result = work()
        succeeded = not isinstance(result, Rejected)
    finally:
        if spinner is not None:
            spinner.finish()
        mark = "✓" if succeeded else "✗"
        elapsed = duration(time.monotonic() - started)
        print(f"{mark} {label} ({elapsed})", file=sys.stderr, flush=True)
    return result


def process(arguments: list[str], label: str | None = None) -> Result[bytes]:
    stage = label or " ".join(item for item in arguments if item != "--json")
    diagnostics = bytearray()
    result = step(stage, lambda: run(arguments, stage, diagnostics))
    # Native commands own their diagnostics; stdout of this command stays JSON.
    # They print after the spinner stops so that its redraws keep them intact.
    _ = sys.stderr.buffer.write(diagnostics)
    return result


# Codex downloads its remote plugin catalog, over 100 MB, when that cache expires; `plugin list`
# then outlasts the command bound. The slopsentral marketplace is a Git source, so Codex skips it.
CODEX_OPTIONS = ("--disable", "remote_plugin")


def native_process(arguments: list[str], label: str | None = None) -> Result[bytes]:
    """Run one native host command; its label names the command without host options."""
    host, *rest = arguments
    options = CODEX_OPTIONS if host == Host.CODEX else ()
    stage = label or " ".join(item for item in arguments if item != "--json")
    return process([host, *options, *rest], stage)


def run(arguments: list[str], stage: str, diagnostics: bytearray) -> Result[bytes]:
    try:
        result = subprocess.run(
            arguments,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            timeout=120,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except FileNotFoundError:
        return Rejected(Reason.HOST_UNAVAILABLE, arguments[0])
    except subprocess.TimeoutExpired:
        return Rejected(Reason.HOST_FAILED, f"{stage} exceeded 120 seconds.")
    if result.returncode:
        diagnostics.extend(result.stderr[:8192] + result.stdout[:8192])
        return Rejected(Reason.HOST_FAILED, f"{stage} exited {result.returncode}.")
    return result.stdout


def gh_download(arguments: list[str]) -> tuple[int, bytes]:
    reader, writer = socket.socketpair()
    with (
        reader,
        writer,
        subprocess.Popen(
            ["gh", *arguments],
            stdin=subprocess.DEVNULL,
            stdout=writer.fileno(),
            env={
                **os.environ,
                "GH_FORCE_TTY": "",
                "GH_PROMPT_DISABLED": "1",
                "GH_NO_UPDATE_NOTIFIER": "1",
            },
        ) as child,
    ):
        writer.close()
        deadline = time.monotonic() + DOWNLOAD_TIMEOUT
        data = bytearray()
        try:
            while len(data) <= MAX_BYTES:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(arguments, DOWNLOAD_TIMEOUT)
                reader.settimeout(remaining)
                chunk = reader.recv(min(65536, MAX_BYTES + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
            if len(data) > MAX_BYTES:
                child.kill()
            return child.wait(timeout=max(0, deadline - time.monotonic())), bytes(data)
        finally:
            if child.poll() is None:
                child.kill()


def fetch_release(url: str, gh_arguments: list[str], label: str | None = None) -> Result[bytes]:
    notes: list[str] = []
    result = step(label or f"download {url}", lambda: download(url, gh_arguments, notes))
    for note in notes:
        print(note, file=sys.stderr, flush=True)
    return result


def download(url: str, gh_arguments: list[str], notes: list[str]) -> Result[bytes]:
    try:
        status, data = gh_download(gh_arguments)
    except FileNotFoundError:
        pass
    except (TimeoutError, subprocess.TimeoutExpired):
        return Rejected(Reason.DOWNLOAD_FAILED, f"gh exceeded {DOWNLOAD_TIMEOUT} seconds: {url}")
    except OSError as error:
        return Rejected(Reason.DOWNLOAD_FAILED, f"Cannot run gh for {url}: {error.strerror}.")
    else:
        if len(data) > MAX_BYTES:
            return Rejected(Reason.DOWNLOAD_FAILED, f"Oversized gh download: {url}")
        if status == 0:
            return data
        if status != GH_AUTH_REQUIRED:
            return Rejected(Reason.DOWNLOAD_FAILED, f"gh exited {status} for {url}. See stderr.")
        notes.append(f"GitHub CLI needs a login. Used curl for this public download: {url}")
    return fetch(url)


def fetch(url: str) -> Result[bytes]:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    authenticated = url.startswith(API + "/") and token is not None
    if authenticated and token is not None and not re.fullmatch(r"[A-Za-z0-9_.-]+", token):
        return Rejected(Reason.DOWNLOAD_FAILED, "Unsupported token characters.")
    with tempfile.TemporaryDirectory(prefix="slopsentral-download-") as temporary:
        output = Path(temporary) / "payload"
        arguments = [
            "curl",
            "--fail",
            "--silent",
            "--show-error",
            "--no-insecure",
            "--no-proxy-insecure",
            "--no-location-trusted",
            "--location",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--max-time",
            "60",
            "--connect-timeout",
            "10",
            "--retry",
            "2",
            "--retry-max-time",
            "30",
            "--max-filesize",
            str(MAX_BYTES),
            "--output",
            str(output),
            "--write-out",
            "%{http_code}",
            *(["--header", "@-"] if authenticated else []),
            url,
        ]
        try:
            result = subprocess.run(
                arguments,
                input=f"Authorization: Bearer {token}\n".encode() if authenticated else b"",
                capture_output=True,
                check=False,
                timeout=DOWNLOAD_TIMEOUT,
            )
        except OSError as error:
            return Rejected(Reason.DOWNLOAD_FAILED, f"Cannot run curl for {url}: {error.strerror}.")
        except subprocess.TimeoutExpired:
            return Rejected(
                Reason.DOWNLOAD_FAILED, f"Download exceeded {DOWNLOAD_TIMEOUT} seconds: {url}"
            )
        if result.returncode:
            return download_failure(url, result.returncode, result.stdout)
        if not output.is_file() or output.stat().st_size > MAX_BYTES:
            return Rejected(Reason.DOWNLOAD_FAILED, f"Missing or oversized download: {url}")
        return output.read_bytes()


def download_failure(url: str, code: int, status: bytes) -> Rejected:
    detail = f"curl exit {code}"
    if code == CURL_HTTP_RETURNED_ERROR and re.fullmatch(rb"[1-5]\d\d", status):
        detail = "HTTP " + status.decode("ascii")
        if url.startswith(API + "/") and status in {b"403", b"429"}:
            detail += ". For GitHub API limits, set GH_TOKEN or GITHUB_TOKEN"
    elif code in {35, 51, 58, 60, 77}:
        detail += ". TLS failed. Check the proxy and the trusted CA bundle (CURL_CA_BUNDLE)"
    return Rejected(Reason.DOWNLOAD_FAILED, f"{url}: {detail}.")


DIGEST = re.compile(r"sha256:([a-f0-9]{64})\Z")
CACHE_DAYS = 30


def cache_home() -> Path:
    cache = os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache"))
    return Path(cache) / "slopsentral/downloads"


def cache_read(digest: str, size: int) -> bytes | None:
    """Return verified bytes for a release digest, or None to download them."""
    path = cache_home() / digest
    try:
        if not direct(path) or not path.is_file() or path.stat().st_size != size:
            return None
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            return None
        os.utime(path)
    except OSError:
        return None
    return data


def cache_write(digest: str, data: bytes) -> None:
    # The cache is an optimization: a failed write or prune never fails the operation.
    directory = cache_home()
    try:
        if not direct(directory):
            return
        atomic(directory / digest, data)
        cutoff = time.time() - CACHE_DAYS * 86400
        for entry in directory.iterdir():
            if (
                re.fullmatch(r"[a-f0-9]{64}", entry.name)
                and entry.is_file()
                and not entry.is_symlink()
                and entry.stat().st_mtime < cutoff
            ):
                entry.unlink()
    except OSError:
        return


# One command run resolves each release once, even across several harnesses.
_RELEASES: dict[str | None, _Release] = {}


@dataclass(frozen=True)
class _Release:
    version: str
    assets: tuple[Mapping[object, object], ...]

    @staticmethod
    def latest(version: str | None = None) -> Result[_Release]:
        known = _RELEASES.get(version)
        if known is not None:
            return known
        route = f"/releases/tags/slopsentral-v{version}" if version else "/releases/latest"
        data = fetch_release(
            API + route,
            ["api", "--hostname", "github.com", f"repos/{REPOSITORY}{route}"],
            f"resolve release {version or 'latest'}",
        )
        if isinstance(data, Rejected):
            return data
        value = parse(data)
        if not mapping(value):
            return Rejected(Reason.INVALID_RELEASE, "Expected a stable Slopsentral release.")
        tag, assets = value.get("tag_name"), value.get("assets")
        if (
            not isinstance(tag, str)
            or not tag.startswith("slopsentral-v")
            or not VERSION.fullmatch(tag.removeprefix("slopsentral-v"))
            or value.get("draft") is not False
            or value.get("prerelease") is not False
            or not sequence(assets)
            or not all(mapping(item) for item in assets)
        ):
            return Rejected(Reason.INVALID_RELEASE, "Expected stable release metadata.")
        selected = tag.removeprefix("slopsentral-v")
        if version is not None and selected != version:
            return Rejected(Reason.INVALID_RELEASE, "Requested version differs.")
        release = _Release(selected, tuple(item for item in assets if mapping(item)))
        _RELEASES[version] = release
        return release

    def asset(self, name: str) -> Result[bytes]:
        matches = [item for item in self.assets if item.get("name") == name]
        url = f"{DOWNLOAD}/slopsentral-v{self.version}/{name}"
        identifier = matches[0].get("id") if len(matches) == 1 else None
        route = f"/releases/assets/{identifier}"
        if (
            not isinstance(identifier, int)
            or matches[0].get("browser_download_url") != url
            or matches[0].get("url") != API + route
        ):
            return Rejected(Reason.INVALID_RELEASE, f"Missing unique release asset: {name}")
        size, digest = matches[0].get("size"), matches[0].get("digest")
        found = DIGEST.fullmatch(digest) if isinstance(digest, str) else None
        if found is None or not isinstance(size, int):
            return Rejected(Reason.CHECKSUM_MISMATCH, name)
        # Bytes are addressed by the digest that fresh release metadata names.
        cached = cache_read(found.group(1), size)
        if cached is not None:
            if sys.stderr.isatty():
                print(f"✓ {name} (cached)", file=sys.stderr, flush=True)
            return cached
        data = fetch_release(
            url,
            # The REST asset route; `gh release download TAG` also queries GraphQL, which
            # some proxies refuse, such as the one in Claude Code cloud sessions.
            [
                "api",
                "--hostname",
                "github.com",
                "--header",
                "Accept: application/octet-stream",
                f"repos/{REPOSITORY}{route}",
            ],
            f"download {name} ({max(1, round(size / 1024))} KiB)",
        )
        if isinstance(data, Rejected):
            return data
        if size != len(data) or hashlib.sha256(data).hexdigest() != found.group(1):
            return Rejected(Reason.CHECKSUM_MISMATCH, name)
        cache_write(found.group(1), data)
        return data


def catalog_bytes(data: bytes) -> Result[bytes]:
    try:
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        expanded = decoder.decompress(data, MAX_BYTES + 1)
        if len(expanded) > MAX_BYTES or not decoder.eof or decoder.unused_data:
            return Rejected(Reason.UNSAFE_ARCHIVE, "Oversized or incomplete catalog archive.")
        with tarfile.open(fileobj=io.BytesIO(expanded), mode="r:") as archive:
            members = [
                item
                for item in archive.getmembers()
                if item.name == ".agents/plugins/marketplace.json"
            ]
            if len(members) != 1 or not members[0].isfile():
                return Rejected(Reason.INVALID_RELEASE, "Missing unique plugin catalog.")
            source = archive.extractfile(members[0])
            if source is None:
                return Rejected(Reason.INVALID_RELEASE, "Missing plugin catalog bytes.")
            with source:
                return source.read(MAX_BYTES + 1)
    except (tarfile.TarError, zlib.error, EOFError):
        return Rejected(Reason.UNSAFE_ARCHIVE, "Invalid catalog archive.")


def catalog_names(value: object) -> Result[tuple[PluginName, ...]]:
    rows = value.get("plugins") if mapping(value) and value.get("name") == "slopsentral" else None
    if not sequence(rows) or not rows:
        return Rejected(Reason.INVALID_RELEASE, "Expected a nonempty plugin catalog.")
    names: list[PluginName] = []
    for row in rows:
        name = row.get("name") if mapping(row) else None
        if not isinstance(name, str):
            return Rejected(Reason.INVALID_RELEASE, "Invalid catalog plugin.")
        try:
            names.append(PluginName(name))
        except ValueError:
            return Rejected(Reason.INVALID_RELEASE, "Invalid catalog plugin identity.")
    if len(set(names)) != len(names):
        return Rejected(Reason.INVALID_RELEASE, "Duplicate catalog plugin.")
    return tuple(names)


def release_plugins(release: _Release) -> Result[tuple[PluginName, ...]]:
    data = release.asset("slopsentral-codex.tar.gz")
    if isinstance(data, Rejected):
        return data
    catalog = catalog_bytes(data)
    if isinstance(catalog, Rejected):
        result = catalog
    else:
        value = parse(catalog)
        result = (
            Rejected(Reason.INVALID_RELEASE, "Plugin catalog contains invalid JSON.")
            if isinstance(value, Rejected)
            else catalog_names(value)
        )
    if isinstance(result, Rejected):
        return Rejected(
            result.reason, f"slopsentral-codex.tar.gz ({release.version}): {result.detail}"
        )
    return result


def all_names(version: str | None = None) -> Result[tuple[PluginName, ...]]:
    release = _Release.latest(version)
    return release if isinstance(release, Rejected) else release_plugins(release)


def direct(path: Path) -> bool:
    return not any(parent.is_symlink() for parent in (path, *path.parents))


def atomic(path: Path, data: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=".slopsentral-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as output:
            _ = output.write(data)
        temporary.chmod(mode)
        _ = temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share"))) / "slopsentral"


def command(action: Action, version: str | None) -> Result[dict[str, object]]:
    directory = data_home() / "command"
    executable = Path.home() / ".local/bin/slopsentral"
    if not direct(directory) or not direct(executable):
        return Rejected(Reason.OWNERSHIP_CONFLICT, "Indirect command path.")
    # An exclusive directory serializes updates and removal. Stale locks fail closed.
    directory.parent.mkdir(parents=True, exist_ok=True)
    lock = directory.parent / ".command-lock"
    try:
        lock.mkdir()
    except FileExistsError:
        return Rejected(Reason.OWNERSHIP_CONFLICT, f"Another operation or interruption owns {lock}")
    try:
        return locked_command(action, version, directory, executable)
    finally:
        lock.rmdir()


def admit_command(directory: Path, executable: Path) -> Result[None]:
    receipt = directory / "receipt.json"
    if directory.exists():
        if not receipt.is_file() or not direct(receipt):
            return Rejected(Reason.OWNERSHIP_CONFLICT, str(directory))
        saved = parse(receipt.read_bytes())
        if (
            not mapping(saved)
            or not mapping(saved.get("files"))
            or not isinstance(saved.get("launcher"), str)
        ):
            return Rejected(Reason.OWNERSHIP_CONFLICT, "Invalid command receipt.")
        files = saved["files"]
        if not mapping(files):
            return Rejected(Reason.OWNERSHIP_CONFLICT, "Invalid command inventory.")
        actual = {
            path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in directory.rglob("*")
            if path.is_file() and path != receipt and direct(path)
        }
        if (
            actual != files
            or any(
                not direct(path) or not (path.is_file() or path.is_dir())
                for path in directory.rglob("*")
            )
            or not executable.is_file()
            or executable.read_text() != saved["launcher"]
        ):
            return Rejected(
                Reason.OWNERSHIP_CONFLICT, "Command files changed; files remain intact."
            )
    elif executable.exists():
        return Rejected(Reason.OWNERSHIP_CONFLICT, str(executable))
    return None


def helper_source() -> Path:
    script = Path(__file__).resolve()
    if script.parent.name == "tools":
        return script.parent.parent / "source/hooks" / LAYOUT_HELPER
    return script.with_name(LAYOUT_HELPER)


@dataclass(frozen=True)
class CommandPayload:
    files: tuple[tuple[str, bytes], ...]


def command_source(action: Action, version: str | None) -> Result[CommandPayload]:
    if action == "update":
        release = _Release.latest(version)
        if isinstance(release, Rejected):
            return release
        has_audit = any(asset.get("name") in AUDIT_FILES for asset in release.assets)
        names = (*COMMAND_FILES, *AUDIT_FILES) if has_audit else COMMAND_FILES
        assets = {name: release.asset(name) for name in names}
    else:
        source = Path(__file__).resolve()
        helper = helper_source()
        audit = tuple(source.with_name(name) for name in AUDIT_FILES)
        assets = {
            "slopsentral.py": source.read_bytes(),
            "slopsentral.py.lock": Path(str(source) + ".lock").read_bytes(),
            LAYOUT_HELPER: helper.read_bytes(),
            LAYOUT_HELPER + ".lock": Path(str(helper) + ".lock").read_bytes(),
        }
        if any(file.exists() for file in audit):
            assets.update((file.name, file.read_bytes()) for file in audit)
    files: list[tuple[str, bytes]] = []
    for name, asset in assets.items():
        if isinstance(asset, Rejected):
            return asset
        files.append((name, asset))
    return CommandPayload(tuple(files))


def publish_command(
    directory: Path, executable: Path, payload: CommandPayload
) -> Result[dict[str, object]]:
    receipt = directory / "receipt.json"
    uv = shutil.which(os.environ.get("UV", "uv"))
    if uv is None:
        return Rejected(Reason.HOST_UNAVAILABLE, "uv")
    identity = hashlib.sha256(b"".join(data for _, data in payload.files)).hexdigest()
    bundle = directory / identity
    directory.mkdir(exist_ok=True)
    bundle.mkdir(exist_ok=True)
    for name, data in payload.files:
        atomic(bundle / name, data)
    uv_command = shlex.quote(uv)
    script = shlex.quote(str(bundle / "slopsentral.py"))
    command_dir = shlex.quote(str(executable.parent))
    launcher = (
        "#!/bin/sh\n"
        'if [ "${1-}" = audit ]; then\n'
        f'    PATH={command_dir}:"$PATH"\n'
        "    export PATH\n"
        f'    exec {uv_command} run --no-project --python ">=3.12,<3.14" python -B {script} "$@"\n'
        "fi\n"
        f'exec {uv_command} run --locked --script {script} "$@"\n'
    )
    files = {
        path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in directory.rglob("*")
        if path.is_file() and path != receipt
    }
    atomic(receipt, json.dumps({"files": files, "launcher": launcher}).encode())
    atomic(executable, launcher.encode(), 0o755)
    return {
        "type": "INSTALLED",
        "command": str(executable),
        "sha256": identity,
        "path_hint": 'export PATH="$HOME/.local/bin:$PATH"',
    }


def locked_command(
    action: Action, version: str | None, directory: Path, executable: Path
) -> Result[dict[str, object]]:
    admitted = admit_command(directory, executable)
    if isinstance(admitted, Rejected):
        return admitted
    if action == "remove":
        if directory.exists():
            executable.unlink()
            shutil.rmtree(directory)
        return {"type": "REMOVED", "command": str(executable)}
    if action == "update" and not directory.exists():
        return Rejected(Reason.NOT_INSTALLED, "Install the command before an update.")
    source = command_source(action, version)
    if isinstance(source, Rejected):
        return source
    return publish_command(directory, executable, source)


def native_marketplace(host: NativeHost) -> Result[Marketplace]:
    catalog = native_process([host, "plugin", "marketplace", "list", "--json"])
    if isinstance(catalog, Rejected):
        return catalog
    value = parse(catalog)
    sources = value.get("marketplaces") if mapping(value) else value
    if not sequence(sources) or not all(mapping(item) for item in sources):
        return Rejected(Reason.INVALID_RECORD, "Unknown marketplace list format.")
    selected = [item for item in sources if mapping(item) and item.get("name") == "slopsentral"]
    if len(selected) > 1:
        return Rejected(Reason.FOREIGN_SOURCE, "Ambiguous marketplace.")
    if selected and not own_marketplace(host, selected[0]):
        return Rejected(Reason.FOREIGN_SOURCE, "Existing slopsentral marketplace differs.")
    return Marketplace.REGISTERED if selected else Marketplace.ABSENT


def own_marketplace(host: NativeHost, record: Mapping[object, object]) -> bool:
    repositories = {f"https://github.com/{REPOSITORY}.git", f"https://github.com/{REPOSITORY}"}
    if host is Host.CLAUDE:
        # Claude Code reads its projection from the published provider branch.
        return (
            record.get("source") == "git"
            and record.get("url") in repositories
            and record.get("ref") == CLAUDE_REF
        )
    origin = record.get("marketplaceSource") if host is Host.CODEX else record.get("source")
    source = origin.get("source") if mapping(origin) else origin
    return isinstance(source, str) and source in {*repositories, f"GitHub: {REPOSITORY}"}


def installed_identity(host: NativeHost, item: Mapping[object, object]) -> tuple[object, object]:
    if host is Host.CLAUDE:
        identifier = item.get("id")
        if not isinstance(identifier, str) or "@" not in identifier:
            return None, None
        name, _, marketplace = identifier.rpartition("@")
        return name, marketplace
    return item.get("name"), item.get("marketplaceName" if host is Host.CODEX else "marketplace")


@dataclass(frozen=True)
class InstalledPlugin:
    enabled: bool


def native_plugins(host: NativeHost) -> Result[dict[PluginName, InstalledPlugin]]:
    installed = native_process([host, "plugin", "list", "--json"])
    if isinstance(installed, Rejected):
        return installed
    value = parse(installed)
    rows = value.get("installed") if mapping(value) else value
    if not sequence(rows) or not all(mapping(item) for item in rows):
        return Rejected(Reason.INVALID_RECORD, "Unknown plugin list format.")
    own: dict[PluginName, InstalledPlugin] = {}
    for item in rows:
        if not mapping(item):
            continue
        name, marketplace = installed_identity(host, item)
        if marketplace != "slopsentral":
            continue
        enabled = item.get("enabled")
        if not isinstance(name, str) or not isinstance(enabled, bool):
            return Rejected(
                Reason.INVALID_RECORD, "Invalid installed plugin identity or enabled state."
            )
        try:
            plugin = PluginName(name)
        except ValueError:
            return Rejected(Reason.INVALID_RECORD, "Invalid installed plugin identity.")
        if plugin in own:
            return Rejected(Reason.INVALID_RECORD, "Duplicate installed plugin.")
        own[plugin] = InstalledPlugin(enabled)
    return own


def native_plan(
    action: Action,
    host: NativeHost,
    plugins: tuple[PluginName, ...],
    selected: Marketplace,
    own: dict[PluginName, InstalledPlugin],
) -> Result[list[list[str]]]:
    if not plugins:
        return []
    if action == "update" and any(plugin not in own for plugin in plugins):
        return Rejected(Reason.NOT_INSTALLED, "Update needs installed plugins.")
    if (
        action == "update"
        and host == "codex"
        and any(not own[plugin].enabled for plugin in plugins)
    ):
        return Rejected(
            Reason.PLUGIN_DISABLED,
            "Codex reinstall can enable a disabled plugin; no files changed.",
        )
    if selected is Marketplace.ABSENT and action != Action.INSTALL:
        return Rejected(Reason.NOT_INSTALLED, "Slopsentral marketplace is absent.")
    machine = ["--json"] if host is not Host.COPILOT else []
    commands: list[list[str]] = []
    if selected is Marketplace.ABSENT:
        source = {
            Host.CODEX: [REPOSITORY, "--ref", "harness/codex"],
            Host.COPILOT: [REPOSITORY],
            Host.CLAUDE: [f"https://github.com/{REPOSITORY}.git#{CLAUDE_REF}"],
        }[host]
        commands.append([host, "plugin", "marketplace", "add", *source, *machine])
    if action == "update":
        commands.append(
            [
                host,
                "plugin",
                "marketplace",
                "upgrade" if host is Host.CODEX else "update",
                "slopsentral",
                *(["--json"] if host is Host.CODEX else []),
            ]
        )
    for plugin in plugins:
        if (action == "install" and plugin in own) or (action == "remove" and plugin not in own):
            continue
        verb = "remove" if action == "remove" else "add"
        if host is not Host.CODEX:
            verb = {"install": "install", "update": "update", "remove": "uninstall"}[action]
        commands.append([host, "plugin", verb, f"{plugin}@slopsentral", *machine])
    return commands


def native(action: Action, host: NativeHost, plugins: Selection) -> Result[dict[str, object]]:
    selected = native_marketplace(host)
    if isinstance(selected, Rejected):
        return selected
    own = native_plugins(host)
    if isinstance(own, Rejected):
        return own
    skipped: tuple[PluginName, ...] = ()
    if isinstance(plugins, AllPlugins):
        if action is Action.INSTALL:
            names = all_names()
            if isinstance(names, Rejected):
                return names
            plugins = names
        else:
            if host is Host.CODEX and action is Action.UPDATE:
                skipped = tuple(name for name, state in own.items() if not state.enabled)
            plugins = tuple(name for name in own if name not in skipped)
    commands = native_plan(action, host, plugins, selected, own)
    if isinstance(commands, Rejected):
        return commands
    for index, arguments in enumerate(commands, start=1):
        shown = " ".join(item for item in arguments if item != "--json")
        result = native_process(arguments, f"{shown} [{index}/{len(commands)}]")
        if isinstance(result, Rejected):
            return result
    return {
        "type": "COMPLETED",
        "host": host,
        "action": action,
        "plugins": plugins,
        **({"skippedDisabled": skipped} if skipped else {}),
    }


def unpack(data: bytes, destination: Path) -> Result[Path]:
    try:
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        expanded = decoder.decompress(data, MAX_BYTES + 1)
        if len(expanded) > MAX_BYTES or not decoder.eof or decoder.unused_data:
            return Rejected(Reason.UNSAFE_ARCHIVE, "Oversized or incomplete gzip stream.")
        with tarfile.open(fileobj=io.BytesIO(expanded), mode="r:") as archive:
            members = archive.getmembers()
            names = [member.name for member in members]
            if (
                len(set(names)) != len(names)
                or sum(member.size for member in members) > MAX_BYTES
                or any(
                    not member.name.startswith(".amp/plugins/")
                    or ".." in PurePosixPath(member.name).parts
                    or "\\" in member.name
                    or not (member.isfile() or member.isdir())
                    for member in members
                )
            ):
                return Rejected(Reason.UNSAFE_ARCHIVE, "Unexpected Amp archive members.")
            archive.extractall(destination, filter="data")
    except (tarfile.TarError, EOFError, zlib.error):
        return Rejected(Reason.UNSAFE_ARCHIVE, "Cannot read the Amp archive.")
    return destination / ".amp/plugins"


def same_tree(expected: Path, actual: Path) -> bool:
    if not actual.is_dir() or not direct(actual):
        return False
    paths = tuple(actual.rglob("*"))
    if any(not direct(path) or not (path.is_dir() or path.is_file()) for path in paths):
        return False
    expected_files = {
        p.relative_to(expected): p.read_bytes() for p in expected.rglob("*") if p.is_file()
    }
    actual_files = {p.relative_to(actual): p.read_bytes() for p in paths if p.is_file()}
    return expected_files == actual_files


def admit_amp_target(target: Path, cache: Path) -> Result[None]:
    if not target.is_symlink():
        return Rejected(Reason.OWNERSHIP_CONFLICT, str(target))
    source = target.readlink()
    digest = source.parent.name
    archive = cache / (digest + ".tar.gz")
    if (
        source != cache / digest / target.name
        or not re.fullmatch(r"[a-f0-9]{64}", digest)
        or not direct(archive)
        or not archive.is_file()
    ):
        return Rejected(Reason.OWNERSHIP_CONFLICT, str(target))
    data = archive.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        return Rejected(Reason.OWNERSHIP_CONFLICT, "Amp archive changed.")
    with tempfile.TemporaryDirectory(dir=cache) as temporary:
        expected = unpack(data, Path(temporary))
        if isinstance(expected, Rejected):
            return expected
        if not same_tree(expected, source.parent):
            return Rejected(Reason.OWNERSHIP_CONFLICT, "Installed Amp files changed.")
    return None


def admit_amp_links(action: Action, targets: tuple[Path, ...], cache: Path) -> Result[None]:
    for target in targets:
        if target.exists() or target.is_symlink():
            admitted = admit_amp_target(target, cache)
            if isinstance(admitted, Rejected):
                return admitted
        elif action == Action.UPDATE:
            return Rejected(Reason.NOT_INSTALLED, str(target))
    return None


def stage_amp(release: _Release, plugins: tuple[PluginName, ...], cache: Path) -> Result[Path]:
    data = release.asset("slopsentral-amp.tar.gz")
    if isinstance(data, Rejected):
        return data
    identity = hashlib.sha256(data).hexdigest()
    destination = cache / identity
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as temporary:
        extracted = unpack(data, Path(temporary))
        if isinstance(extracted, Rejected):
            return extracted
        if any(not (extracted / plugin / "index.js").is_file() for plugin in plugins):
            return Rejected(
                Reason.INVALID_RELEASE, "Selected plugin is absent from the Amp package."
            )
        if destination.exists():
            if not same_tree(extracted, destination):
                return Rejected(Reason.OWNERSHIP_CONFLICT, "Amp cache changed.")
        else:
            _ = extracted.rename(destination)
    archive = cache / (identity + ".tar.gz")
    if not direct(archive) or (archive.exists() and archive.read_bytes() != data):
        return Rejected(Reason.OWNERSHIP_CONFLICT, "Amp archive changed.")
    atomic(archive, data)
    return destination


def amp_selection(
    action: Action, plugins: Selection, version: str | None, root: Path, cache: Path
) -> Result[tuple[tuple[PluginName, ...], _Release | None]]:
    if not isinstance(plugins, AllPlugins):
        return plugins, None
    if action is Action.INSTALL:
        release = _Release.latest(version)
        if isinstance(release, Rejected):
            return release
        names = release_plugins(release)
        return names if isinstance(names, Rejected) else (names, release)
    names = amp_installed(root, cache)
    return names if isinstance(names, Rejected) else (names, None)


def amp_installed(root: Path, cache: Path) -> Result[tuple[PluginName, ...]]:
    installed_names: list[PluginName] = []
    for target in sorted(root.iterdir()) if root.exists() else ():
        if target.is_symlink() and target.readlink().parent.parent == cache:
            try:
                installed_names.append(PluginName(target.name))
            except ValueError:
                return Rejected(Reason.OWNERSHIP_CONFLICT, "Invalid managed Amp plugin identity.")
    return tuple(installed_names)


def amp_root() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "amp/plugins"


def amp(action: Action, plugins: Selection, version: str | None) -> Result[dict[str, object]]:
    root = amp_root()
    cache = data_home() / "amp"
    if not direct(root) or not direct(cache):
        return Rejected(Reason.OWNERSHIP_CONFLICT, "Indirect Amp path.")
    selected = amp_selection(action, plugins, version, root, cache)
    if isinstance(selected, Rejected):
        return selected
    plugins, release = selected
    if not plugins:
        return {"type": "COMPLETED", "host": "amp", "action": action, "plugins": []}
    return amp_apply(action, plugins, version, (root, cache), release)


def amp_apply(
    action: Action,
    plugins: tuple[PluginName, ...],
    version: str | None,
    paths: tuple[Path, Path],
    release: _Release | None,
) -> Result[dict[str, object]]:
    root, cache = paths
    targets = tuple(root / plugin for plugin in plugins)
    admitted = admit_amp_links(action, targets, cache)
    if isinstance(admitted, Rejected):
        return admitted
    if action == "remove":
        for target in targets:
            target.unlink(missing_ok=True)
        return {"type": "REMOVED", "host": "amp", "plugins": plugins}
    if release is None:
        found = _Release.latest(version)
        if isinstance(found, Rejected):
            return found
        release = found
    destination = stage_amp(release, plugins, cache)
    if isinstance(destination, Rejected):
        return destination
    root.mkdir(parents=True, exist_ok=True)
    for target, plugin in zip(targets, plugins, strict=True):
        with tempfile.TemporaryDirectory(prefix=".slopsentral-", dir=root) as temporary:
            temporary_link = Path(temporary) / "plugin"
            temporary_link.symlink_to(destination / plugin)
            _ = temporary_link.replace(target)
    return {"type": "COMPLETED", "host": "amp", "version": release.version, "plugins": plugins}


def pi(action: Action, version: str | None) -> Result[dict[str, object]]:
    release = _Release.latest(version)
    if isinstance(release, Rejected):
        return release
    installer = release.asset("setup-pi.mts")
    if isinstance(installer, Rejected):
        return installer
    with tempfile.TemporaryDirectory(prefix="slopsentral-pi-") as temporary:
        script = Path(temporary) / "setup-pi.mts"
        _ = script.write_bytes(installer)
        result = process(
            [
                "node",
                str(script),
                "--version",
                release.version,
                *(["--remove"] if action == "remove" else []),
            ],
            f"Pi release installer {release.version} ({action.value})",
        )
    if isinstance(result, Rejected):
        return result
    _ = sys.stderr.buffer.write(result)
    return {"type": "COMPLETED", "host": "pi", "action": action, "version": release.version}


def identity(value: str) -> PluginName:
    try:
        return PluginName(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def version_number(value: str) -> str:
    if not VERSION.fullmatch(value):
        message = "Use a published X.Y.Z version."
        raise argparse.ArgumentTypeError(message)
    return value


def horizontalization(arguments: list[str]) -> int:
    helper = helper_source()
    if not helper.is_file():
        print(
            json.dumps(
                {
                    "type": "REJECTED",
                    "reason": "NOT_INSTALLED",
                    "detail": "The layout helper is absent. Run slopsentral self update to complete the command installation.",
                }
            )
        )
        return 1
    return subprocess.run(
        [sys.executable, str(helper), "--format", "json", *arguments], check=False
    ).returncode


def gum(arguments: list[str]) -> Result[str]:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        return Rejected(
            Reason.TERMINAL_REQUIRED,
            "Use a terminal for guided setup or supply the operation and its flags.",
        )
    try:
        result = subprocess.run(
            ["gum", *arguments],
            stdout=subprocess.PIPE,
            text=True,
            check=False,
            env=gum_environment(),
        )
    except FileNotFoundError:
        return Rejected(
            Reason.SELECTOR_FAILED,
            "Install Charm Gum on PATH (brew install gum on macOS), or use explicit flags.",
        )
    except OSError as error:
        return Rejected(Reason.SELECTOR_FAILED, f"Could not start Gum: {error.strerror}.")
    if result.returncode in {1, 130, -2}:
        return Rejected(Reason.CANCELLED, "No changes made.")
    if result.returncode:
        return Rejected(Reason.SELECTOR_FAILED, f"gum {arguments[0]} exited {result.returncode}.")
    return result.stdout


def choose(
    title: str, rows: tuple[tuple[str, str], ...], *, multiple: bool = False
) -> Result[tuple[str, ...]]:
    result = gum(
        [
            "choose",
            "--header",
            title + (" (x to select, Enter to continue)" if multiple else ""),
            "--label-delimiter",
            "\t",
            *(
                ["--no-limit", "--selected-prefix", "[x] ", "--unselected-prefix", "[ ] "]
                if multiple
                else []
            ),
            *(label + "\t" + key for key, label in rows),
        ]
    )
    if isinstance(result, Rejected):
        return result
    selected = tuple(result.rstrip("\n").splitlines())
    if not selected:
        return Rejected(Reason.CANCELLED, "Nothing selected. No changes made.")
    if (
        len(set(selected)) != len(selected)
        or any(key not in dict(rows) for key in selected)
        or (not multiple and len(selected) != 1)
    ):
        return Rejected(Reason.SELECTOR_FAILED, "Invalid selector result.")
    return selected


def dispatch(
    action: Action, host: Host, plugins: Selection, version: str | None
) -> Result[dict[str, object]]:
    if host is Host.CODEX or host is Host.COPILOT or host is Host.CLAUDE:
        return native(action, host, plugins)
    if host is Host.AMP:
        return amp(action, plugins, version)
    return pi(action, version)


def choose_hosts(*, multiple: bool) -> Result[tuple[str, ...]]:
    return choose(
        "Harnesses" if multiple else "Harness",
        tuple(
            (host.value, host.value.title() + ("  [on PATH]" if shutil.which(host.value) else ""))
            for host in Host
        ),
        multiple=multiple,
    )


def confirm(prompt: str) -> Result[str]:
    return gum(["confirm", "--default=false", prompt])


def guided_removal(host: Host, version: str | None) -> Result[dict[str, object]]:
    plugins: tuple[PluginName, ...] = ()
    target = "the aggregate package"
    if host != Host.PI:
        installed = (
            amp_installed(amp_root(), data_home() / "amp")
            if host is Host.AMP
            else native_plugins(host)
        )
        if isinstance(installed, Rejected):
            return installed
        if not installed:
            return Rejected(Reason.NOT_INSTALLED, f"No installed Slopsentral plugins for {host}.")
        selected = choose("Plugins to remove", tuple((p, p) for p in installed), multiple=True)
        if isinstance(selected, Rejected):
            return selected
        plugins = tuple(PluginName(p) for p in selected)
        target = ", ".join(plugins)
    accepted = confirm(f"Remove {target} from {host}?")
    return (
        accepted
        if isinstance(accepted, Rejected)
        else dispatch(Action.REMOVE, host, plugins, version)
    )


def guided_self() -> Result[dict[str, object]]:
    selected = choose("Slopsentral command", tuple((a.value, a.value.title()) for a in Action))
    if isinstance(selected, Rejected):
        return selected
    action = Action(selected[0])
    accepted = confirm(f"{action.value.title()} the slopsentral command?")
    return accepted if isinstance(accepted, Rejected) else command(action, None)


def setup(action: Action | None = None, version: str | None = None) -> Result[dict[str, object]]:
    if action is None:
        selected = choose(
            "Action",
            (("install", "Install all plugins"), ("update", "Update all installed plugins")),
        )
        if isinstance(selected, Rejected):
            return selected
        action = Action(selected[0])
    hosts = choose_hosts(multiple=True)
    if isinstance(hosts, Rejected):
        return hosts
    if version is not None and any(host in NATIVE_HOSTS for host in hosts):
        return Rejected(
            Reason.INVALID_RELEASE,
            "Codex, Copilot, and Claude Code use their native marketplace channel; omit --version.",
        )
    accepted = confirm(f"{action.value.title()} all for {', '.join(hosts)}?")
    if isinstance(accepted, Rejected):
        return accepted
    return apply_hosts(action, hosts, version)


def apply_hosts(
    action: Action, hosts: tuple[str, ...], version: str | None
) -> Result[dict[str, object]]:
    completed: list[dict[str, object]] = []
    for position, selected_host in enumerate(hosts, start=1):
        print(
            f"{action.value}: {selected_host} [{position}/{len(hosts)}]",
            file=sys.stderr,
            flush=True,
        )
        started = time.monotonic()
        result = dispatch(action, Host(selected_host), AllPlugins.ALL, version)
        if sys.stderr.isatty():
            outcome = "stopped" if isinstance(result, Rejected) else "done"
            elapsed = duration(time.monotonic() - started)
            print(f"{selected_host}: {outcome} in {elapsed}\n", file=sys.stderr, flush=True)
        if isinstance(result, Rejected):
            print(
                f"Stopped at {selected_host}. Completed harnesses: {', '.join(hosts[: len(completed)]) or 'none'}.",
                file=sys.stderr,
            )
            return result
        completed.append(result)
    return {"type": "COMPLETED", "action": action, "hosts": completed}


def host_operation(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> Result[dict[str, object]]:
    action = Action(args.action)
    all_plugins = getattr(args, "all", False) is True
    if args.host is None:
        if args.plugin:
            parser.error("Use --host for a named plugin selection.")
        if action != Action.REMOVE:
            return setup(action, args.version)
        selected = choose_hosts(multiple=False)
        if isinstance(selected, Rejected):
            return selected
        host = Host(selected[0])
    else:
        host = Host(args.host)
    if host in NATIVE_HOSTS and args.version is not None:
        parser.error(
            "Codex, Copilot, and Claude Code use their configured native marketplace channel."
        )
    if action is Action.REMOVE and args.host is None:
        return guided_removal(host, args.version)
    plugins: Selection = AllPlugins.ALL if all_plugins else tuple(dict.fromkeys(args.plugin))
    if (host is Host.PI and args.plugin) or (host is not Host.PI and not plugins):
        parser.error("Pi uses its aggregate package; other hosts need --plugin or --all.")
    return dispatch(action, host, plugins, args.version)


def manage() -> int:
    parser = argparse.ArgumentParser(prog="slopsentral", description=__doc__)
    sub = parser.add_subparsers(dest="action")
    _ = sub.add_parser("audit", help="Run Pi audits and inspect session history.", add_help=False)
    _ = sub.add_parser(
        "kotlin-horizontalization",
        help="Inspect Kotlin package layout without edits.",
        add_help=False,
    )
    for action, description in (
        ("install", "Install plugins. Run without flags to choose hosts with Gum."),
        ("update", "Update installed plugins. Run without flags to choose hosts with Gum."),
        ("remove", "Remove plugins. Run without flags to choose installed plugins with Gum."),
    ):
        operation = sub.add_parser(action, help=description, description=description)
        _ = operation.add_argument("--host", type=Host, choices=tuple(Host))
        selection = operation.add_mutually_exclusive_group()
        _ = selection.add_argument("--plugin", type=identity, action="append", default=[])
        if action != "remove":
            _ = selection.add_argument(
                "--all",
                action="store_true",
                help="Install the catalog or update installed Slopsentral plugins.",
            )
        _ = operation.add_argument("--version", type=version_number)
    _ = sub.add_parser("setup", help="Select a bulk action and harnesses interactively.")
    own = sub.add_parser("self", help="Install, update, or remove the executable command.")
    _ = own.add_argument("operation", nargs="?", type=Action, choices=tuple(Action))
    _ = own.add_argument("--version", type=version_number)
    args = parser.parse_args()
    try:
        if args.action in {None, "setup"}:
            result = setup()
        elif args.action == "self":
            if args.version is not None and args.operation != Action.UPDATE:
                parser.error("Only self update accepts --version.")
            result = (
                guided_self()
                if args.operation is None
                else command(Action(args.operation), args.version)
            )
        else:
            result = host_operation(parser, args)
    except KeyboardInterrupt:
        result = Rejected(
            Reason.CANCELLED,
            "Operation interrupted; earlier completed host operations remain in effect.",
        )
    except OSError as error:
        result = Rejected(Reason.IO_FAILED, f"Filesystem operation failed: {error.strerror}")
    if isinstance(result, Rejected):
        print(
            json.dumps({"type": "REJECTED", "reason": result.reason.value, "detail": result.detail})
        )
        return 130 if result.reason is Reason.CANCELLED else 1
    print(json.dumps(result))
    return 0


def audit(arguments: list[str]) -> int:
    source = Path(__file__).resolve()
    if any(not source.with_name(name).is_file() for name in AUDIT_FILES):
        print(
            "slopsentral audit: audit modules are missing. Run slopsentral self update.",
            file=sys.stderr,
        )
        return 1
    # Imports must preserve the managed bundle's file inventory.
    sys.dont_write_bytecode = True
    from session_audit import main as audit_main  # noqa: PLC0415

    return audit_main(arguments)


def main() -> int:
    if sys.argv[1:2] == ["audit"]:
        return audit(sys.argv[2:])
    if sys.argv[1:2] == ["kotlin-horizontalization"]:
        return horizontalization(sys.argv[2:])
    return manage()


if __name__ == "__main__":
    raise SystemExit(main())
