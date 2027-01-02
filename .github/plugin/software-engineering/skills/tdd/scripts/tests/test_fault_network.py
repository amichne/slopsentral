"""The stand-in for the network gives each answer, and each break of an answer, to a real client."""

import ssl
import urllib.error
import urllib.request
from http.client import BadStatusLine, IncompleteRead
from pathlib import Path

import pytest
from fault_network import Break, Broken, CertificateError, Network, certificate, hosts

URL = "https://example.com/a"
ANSWERS = {URL: b"the content", "http://plain.example.com/b": b"plain"}


@pytest.fixture(scope="module")
def authority(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return certificate(tmp_path_factory.mktemp("authority"), hosts(ANSWERS))


def get(network: Network, url: str) -> bytes:
    environment = network.environment()
    proxies = {"http": environment["HTTP_PROXY"], "https": environment["HTTPS_PROXY"]}
    context = ssl.create_default_context(cafile=environment["SSL_CERT_FILE"])
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler(proxies), urllib.request.HTTPSHandler(context=context)
    )
    with opener.open(url, timeout=10) as response:
        content: bytes = response.read()
    return content


def test_each_url_has_its_answer_and_every_other_url_is_missing(authority: Path) -> None:
    with Network(ANSWERS, authority) as network:
        assert {url: get(network, url) for url in ANSWERS} == ANSWERS
        with pytest.raises(urllib.error.HTTPError, match="404"):
            _ = get(network, "https://example.com/other")
        assert network.requests == [*ANSWERS, "https://example.com/other"]


@pytest.mark.parametrize(
    ("how", "error"),
    [
        (Break.RESET, ConnectionError),
        (Break.GARBAGE, BadStatusLine),
        (Break.TRUNCATED, IncompleteRead),
        (Break.MISSING, urllib.error.HTTPError),
        (Break.BROKEN, urllib.error.HTTPError),
    ],
)
def test_a_break_changes_one_answer(authority: Path, how: Break, error: type[Exception]) -> None:
    with Network(ANSWERS, authority, Broken(URL, 2, how)) as network:
        assert get(network, URL) == ANSWERS[URL]
        with pytest.raises(error):
            _ = get(network, URL)
        assert get(network, URL) == ANSWERS[URL]


def test_a_corrupt_answer_has_the_same_length(authority: Path) -> None:
    with Network(ANSWERS, authority, Broken(URL, 1, Break.CORRUPT)) as network:
        found = get(network, URL)
    assert found != ANSWERS[URL]
    assert len(found) == len(ANSWERS[URL])


def test_a_missing_openssl_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(CertificateError, match="openssl"):
        _ = certificate(tmp_path, hosts(ANSWERS))
