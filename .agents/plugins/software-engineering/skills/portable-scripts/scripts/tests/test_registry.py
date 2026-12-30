"""How uv treats the lock of one script when the package registry changes.

Nothing here reaches a public host. A local HTTP server is the corporate mirror. A local
proxy stands in the way of every other host: it records the host that uv asks for, then refuses.
"""

from __future__ import annotations

import base64
import hashlib
import io
import os
import shutil
import subprocess
import sys
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import TYPE_CHECKING, Final, override

import pytest

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator

TESTS = Path(__file__).resolve().parent
PUBLIC_FILES = "files.pythonhosted.org:443"
WHEEL_NAME = "probe_package-1.0.0-py3-none-any.whl"
WHEEL_PATH = f"aa/bb/{WHEEL_NAME}"

SCRIPT = """\
# /// script
# requires-python = ">=3.12"
# dependencies = ["probe-package==1.0.0"]
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
import probe_package

print(probe_package.ORIGIN)
"""

LOCK = """\
version = 1
revision = 3
requires-python = ">=3.12"

[manifest]
requirements = [{{ name = "probe-package", specifier = "==1.0.0" }}]

[[package]]
name = "probe-package"
version = "1.0.0"
source = {{ registry = "https://pypi.org/simple" }}
wheels = [
    {{ url = "https://files.pythonhosted.org/packages/{path}", hash = "sha256:{digest}", size = {size} }},
]
"""


def wheel(origin: str) -> bytes:
    """Build a valid wheel whose only difference is the text that the script prints."""
    files = {
        "probe_package.py": f'ORIGIN = "{origin}"\n'.encode(),
        "probe_package-1.0.0.dist-info/METADATA": (
            b"Metadata-Version: 2.1\nName: probe-package\nVersion: 1.0.0\n"
        ),
        "probe_package-1.0.0.dist-info/WHEEL": (
            b"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        ),
    }
    record = "probe_package-1.0.0.dist-info/RECORD"
    rows = [
        f"{name},sha256={base64.urlsafe_b64encode(hashlib.sha256(body).digest()).rstrip(b'=').decode()},{len(body)}"
        for name, body in files.items()
    ]
    files[record] = "\n".join([*rows, f"{record},,", ""]).encode()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, body in files.items():
            archive.writestr(zipfile.ZipInfo(name), body)
    return output.getvalue()


LOCKED_WHEEL: Final = wheel("locked")
OTHER_WHEEL: Final = wheel("edited")


class RecordingServer(ThreadingHTTPServer):
    def __init__(self, files: dict[str, bytes]) -> None:
        super().__init__(("127.0.0.1", 0), RecordingHandler)
        self.files: dict[str, bytes] = files
        self.requests: list[str] = []


class RecordingHandler(BaseHTTPRequestHandler):
    def answer(self, body: bytes | None) -> None:
        server = self.server
        assert isinstance(server, RecordingServer)
        server.requests.append(self.path)
        self.send_response(HTTPStatus.NOT_FOUND if body is None else HTTPStatus.OK)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body or b"")))
        self.end_headers()
        if self.command == "GET":
            _ = self.wfile.write(body or b"")

    def do_GET(self) -> None:
        server = self.server
        assert isinstance(server, RecordingServer)
        self.answer(server.files.get(self.path))

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_CONNECT(self) -> None:
        self.answer(None)

    @override
    def log_message(self, format: str, *args: object) -> None:
        """Keep the request log in `requests`."""


@contextmanager
def serving(files: dict[str, bytes]) -> Generator[RecordingServer]:
    with RecordingServer(files) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


@dataclass(frozen=True, slots=True)
class Network:
    """A machine that can reach the mirror and no public host."""

    directory: Path
    mirror: RecordingServer
    public: RecordingServer

    @property
    def script(self) -> Path:
        return self.directory / "job.py"

    @property
    def lock(self) -> Path:
        return self.directory / "job.py.lock"

    @property
    def mirror_url(self) -> str:
        return f"http://127.0.0.1:{self.mirror.server_port}"

    def run(self, uv: Path, **settings: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(uv), "run", "--locked", "--script", str(self.script)],
            cwd=self.directory,
            env={
                **{
                    name: os.environ[name]
                    for name in ("SYSTEMROOT", "TMPDIR")
                    if name in os.environ
                },
                "HOME": str(self.directory),
                "HTTPS_PROXY": f"http://127.0.0.1:{self.public.server_port}",
                "NO_PROXY": "127.0.0.1",
                "UV_CACHE_DIR": str(self.directory / "cache"),
                "UV_HTTP_RETRIES": "0",
                "UV_NO_CONFIG": "1",
                "UV_PYTHON": sys.executable,
                "UV_PYTHON_DOWNLOADS": "never",
                **settings,
            },
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def run_through_proxy_index(
        self, uv: Path, *, artifacts: str = "/packages"
    ) -> subprocess.CompletedProcess[str]:
        return self.run(
            uv,
            UV_PREVIEW_FEATURES="proxy-index",
            UV_PROXY_INDEX=f"corp={self.mirror_url}/simple",
            UV_PROXY_INDEX_CORP_PROXY_FOR="https://pypi.org/simple",
            UV_PROXY_INDEX_CORP_ARTIFACT_BASE_URL=f"{self.mirror_url}{artifacts}",
        )


@pytest.fixture
def network(tmp_path: Path) -> Iterator[Network]:
    digest = hashlib.sha256(LOCKED_WHEEL).hexdigest()
    page = f'<a href="/packages/{WHEEL_PATH}#sha256={digest}">{WHEEL_NAME}</a>'
    mirrored = {
        "/simple/probe-package/": page.encode(),
        f"/packages/{WHEEL_PATH}": LOCKED_WHEEL,
    }
    with serving(mirrored) as mirror, serving({}) as public:
        result = Network(tmp_path, mirror, public)
        _ = result.script.write_text(SCRIPT)
        _ = result.lock.write_text(
            LOCK.format(path=WHEEL_PATH, digest=digest, size=len(LOCKED_WHEEL))
        )
        yield result


@pytest.fixture(scope="module")
def uv() -> Path:
    found = shutil.which("uv")
    assert found is not None, "MISSING_TOOL: uv is not on PATH"
    return Path(found)


@pytest.fixture(scope="module")
def newer_uv(uv: Path) -> Path:
    located = subprocess.run(
        [str(uv), "run", "--locked", "--script", str(TESTS / "uv_with_proxy_index.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert located.returncode == 0, located.stderr
    return Path(located.stdout.strip())


@pytest.mark.parametrize("version", ["uv", "newer_uv"])
def test_a_default_index_does_not_redirect_a_locked_script(
    version: str, network: Network, request: pytest.FixtureRequest
) -> None:
    tool = request.getfixturevalue(version)
    result = network.run(tool, UV_DEFAULT_INDEX=f"{network.mirror_url}/simple")
    assert result.returncode != 0, result.stdout
    assert set(network.public.requests) == {PUBLIC_FILES}
    assert network.mirror.requests == []


def test_a_proxy_index_supplies_a_publicly_locked_script(network: Network, newer_uv: Path) -> None:
    before = network.lock.read_bytes(), network.script.read_bytes()
    result = network.run_through_proxy_index(newer_uv)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "locked\n"
    assert f"/packages/{WHEEL_PATH}" in network.mirror.requests
    assert network.public.requests == []
    assert (network.lock.read_bytes(), network.script.read_bytes()) == before


def test_the_artifact_base_must_include_the_packages_path(network: Network, newer_uv: Path) -> None:
    result = network.run_through_proxy_index(newer_uv, artifacts="")
    assert result.returncode != 0, result.stdout
    assert "404" in result.stderr
    assert f"/{WHEEL_PATH}" in network.mirror.requests
    assert network.public.requests == []


def test_a_valid_wheel_with_other_contents_fails_the_hash_check(
    network: Network, newer_uv: Path
) -> None:
    network.mirror.files[f"/packages/{WHEEL_PATH}"] = OTHER_WHEEL
    assert len(OTHER_WHEEL) == len(LOCKED_WHEEL), "a size check could refuse the wheel first"
    refused = network.run_through_proxy_index(newer_uv)
    assert refused.returncode != 0, refused.stdout
    assert refused.stdout == ""
    assert "Hash mismatch" in refused.stderr

    # The same bytes run when the lock names their hash, so only the hash refused them.
    _ = network.lock.write_text(
        LOCK.format(
            path=WHEEL_PATH, digest=hashlib.sha256(OTHER_WHEEL).hexdigest(), size=len(OTHER_WHEEL)
        )
    )
    control = network.run_through_proxy_index(newer_uv)
    assert control.returncode == 0, control.stderr
    assert control.stdout == "edited\n"


def test_a_missing_lock_stops_the_script(network: Network, newer_uv: Path) -> None:
    network.lock.unlink()
    result = network.run_through_proxy_index(newer_uv)
    assert result.returncode != 0
    assert result.stdout == ""
    assert "Unable to find lockfile" in result.stderr
    assert not network.lock.exists()


def test_a_stale_lock_stops_the_script(network: Network, newer_uv: Path) -> None:
    before = network.lock.read_bytes()
    _ = network.script.write_text(SCRIPT.replace("==1.0.0", ">=1.0.0"))
    result = network.run_through_proxy_index(newer_uv)
    assert result.returncode != 0
    assert result.stdout == ""
    assert "needs to be updated" in result.stderr
    assert network.lock.read_bytes() == before
