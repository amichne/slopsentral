"""Stand in for the network of one program: answer its requests, or break one answer on purpose.

`Network` is an HTTP and HTTPS proxy on the loopback address. A program that honors `HTTPS_PROXY` and
`SSL_CERT_FILE` reaches it without a change, and can reach nothing else. It answers only the URLs
that it was given, and every other URL gets the status 404.

A break is one of the states that a real network gives and that no server gives on request:

    RESET       the connection closes before the answer
    GARBAGE     the answer is not HTTP
    TRUNCATED   the body ends before its declared length
    CORRUPT     the body has its declared length and another content
    MISSING     the status is 404
    BROKEN      the status is 500
"""

import contextlib
import socket
import ssl
import subprocess
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import TracebackType
from typing import BinaryIO, Self, cast
from urllib.parse import urlsplit

LARGEST_LINE = 65536


class Break(StrEnum):
    RESET = "RESET"
    GARBAGE = "GARBAGE"
    TRUNCATED = "TRUNCATED"
    CORRUPT = "CORRUPT"
    MISSING = "MISSING"
    BROKEN = "BROKEN"


@dataclass(frozen=True, slots=True)
class Broken:
    """The request to break: the one with this number for this URL."""

    url: str
    nth: int
    how: Break


class CertificateError(Exception):
    """OpenSSL did not make the certificate."""


def certificate(directory: Path, hosts: frozenset[str]) -> Path:
    """Make one file with a key and a certificate that is its own authority."""
    path = directory / "authority.pem"
    names = ",".join(f"DNS:{host}" for host in sorted(hosts))
    command = ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256"]
    command += ["-nodes", "-days", "2", "-subj", "/CN=fault-network", "-keyout", str(path)]
    command += ["-out", str(directory / "certificate.pem"), "-addext", f"subjectAltName={names}"]
    command += ["-addext", "keyUsage=critical,digitalSignature,keyCertSign"]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as error:
        message = f"a case with answers needs openssl: {error}"
        raise CertificateError(message) from error
    if result.returncode:
        raise CertificateError(result.stderr.strip())
    with path.open("a", encoding="utf-8") as stream:
        _ = stream.write((directory / "certificate.pem").read_text(encoding="utf-8"))
    return path


@dataclass
class Network:
    """A running proxy. `requests` lists each URL in the order of the requests."""

    answers: Mapping[str, bytes]
    authority: Path
    broken: Broken | None = None
    requests: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.context: ssl.SSLContext = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(self.authority)
        self.server: socket.socket = socket.create_server(("127.0.0.1", 0))
        self.lock: threading.Lock = threading.Lock()

    def environment(self) -> dict[str, str]:
        address = cast("tuple[str, int]", self.server.getsockname())
        proxy = f"http://{address[0]}:{address[1]}"
        names = ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")
        authorities = ("SSL_CERT_FILE", "CURL_CA_BUNDLE")
        return dict.fromkeys(names, proxy) | dict.fromkeys(authorities, str(self.authority))

    def __enter__(self) -> Self:
        threading.Thread(target=self.accept, daemon=True).start()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        with contextlib.suppress(OSError):
            self.server.shutdown(socket.SHUT_RDWR)
        self.server.close()

    def accept(self) -> None:
        while True:
            try:
                connection, _ = self.server.accept()
            except OSError:
                return  # the run ended
            threading.Thread(target=self.serve, args=(connection,), daemon=True).start()

    def serve(self, connection: socket.socket) -> None:
        """Answer one connection. The program can close it at any time, and that is no failure."""
        with contextlib.suppress(OSError), connection:
            stream = cast("BinaryIO", connection.makefile("rwb"))
            method, target = head(stream)
            if method != "CONNECT":
                self.answer(stream, method, target)
                return
            _ = stream.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            stream.flush()
            with self.context.wrap_socket(connection, server_side=True) as secure:
                stream = cast("BinaryIO", secure.makefile("rwb"))
                method, path = head(stream)
                self.answer(stream, method, f"https://{target.removesuffix(':443')}{path}")

    def answer(self, stream: BinaryIO, method: str, url: str) -> None:
        with self.lock:
            self.requests.append(url)
            nth = self.requests.count(url)
        broken = self.broken
        how = broken.how if broken and (broken.url, broken.nth) == (url, nth) else None
        body = self.answers.get(url)
        status = b"404 Not Found" if body is None or how is Break.MISSING else b"200 OK"
        status = b"500 Internal Server Error" if how is Break.BROKEN else status
        sent = body if body is not None and status == b"200 OK" else b"no content\n"
        declared = len(sent)
        match how:
            case Break.RESET:
                return
            case Break.GARBAGE:
                _ = stream.write(b"\x00\xff this is not HTTP\r\n\r\n")
                stream.flush()
                return
            case Break.TRUNCATED:
                sent = sent[: len(sent) // 2]
            case Break.CORRUPT:
                sent = bytes(byte ^ 1 for byte in sent)
            case Break.MISSING | Break.BROKEN | None:
                pass
        fields = b"Content-Length: %d\r\nConnection: close\r\n" % declared
        _ = stream.write(b"HTTP/1.1 " + status + b"\r\n" + fields + b"\r\n")
        _ = stream.write(b"" if method == "HEAD" else sent)
        stream.flush()


def head(stream: BinaryIO) -> tuple[str, str]:
    """Read one request up to its body, and return its method and its target."""
    line = stream.readline(LARGEST_LINE).decode("latin-1").split()
    while stream.readline(LARGEST_LINE) not in {b"\r\n", b"\n", b""}:
        pass
    if len(line) < 2:  # noqa: PLR2004 -- a request line has a method and a target
        message = "the client closed the connection"
        raise ConnectionError(message)
    return line[0], line[1]


def hosts(urls: Mapping[str, bytes]) -> frozenset[str]:
    return frozenset(urlsplit(url).hostname or "" for url in urls)
