"""Acceptance evidence for the distributable local Vale setup."""

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import TypeGuard

import install_vale as installer
import pytest

SKILL = Path(__file__).resolve().parents[2]


def test_skill_supplies_a_local_vale_setup() -> None:
    assert (SKILL / "scripts/install_vale.py").is_file(), (
        "The skill supplies no installer for the local Vale CLI."
    )
    assert (SKILL / "assets/vale/.vale.ini").is_file(), "The skill supplies no Vale configuration."


@pytest.mark.parametrize(
    ("system", "machine", "name"),
    [
        ("Darwin", "arm64", "macOS_arm64.tar.gz"),
        ("Darwin", "x86_64", "macOS_64-bit.tar.gz"),
        ("Linux", "aarch64", "Linux_arm64.tar.gz"),
        ("Linux", "x86_64", "Linux_64-bit.tar.gz"),
        ("Windows", "ARM64", "Windows_arm64.zip"),
        ("Windows", "AMD64", "Windows_64-bit.zip"),
    ],
)
def test_platform_selects_a_pinned_release(system: str, machine: str, name: str) -> None:
    release = installer.select_release(system, machine)
    assert not isinstance(release, installer.Failure)
    assert release.name == f"vale_3.24.0_{name}"


def test_unknown_platform_fails_closed() -> None:
    assert installer.select_release("Linux", "riscv64") == installer.Failure(
        installer.FailureCode.UNSUPPORTED_PLATFORM
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://vale.sh/cms",
        "https://docs.vale.sh/mcp",
        "http://github.com/vale-cli/vale",
        "https://github.com.evil.example/vale",
        "https://github.com@evil.example/vale",
        "https://github.com:8443/vale",
        "file:///tmp/archive",
        "https://[invalid-host/archive",
    ],
)
def test_download_policy_rejects_non_artifact_endpoints(url: str) -> None:
    assert not installer.allowed_download(url)


def test_download_policy_allows_github_artifact_redirects() -> None:
    assert installer.allowed_download("https://release-assets.githubusercontent.com/file?sig=123")


def test_rejected_destination_never_downloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden_download(_release: object) -> bytes:
        pytest.fail("The installer downloaded after it rejected the destination.")

    monkeypatch.setattr(installer, "download", forbidden_download)
    assert installer.setup(tmp_path, None) == installer.Failure(
        installer.FailureCode.DESTINATION_EXISTS
    )


@pytest.mark.parametrize("damage", ["changed", "extra", "duplicate", "traversal", "boolean"])
def test_bundle_rejects_policy_drift(tmp_path: Path, damage: str) -> None:
    bundle = tmp_path / "bundle"
    _ = shutil.copytree(SKILL / "assets/vale", bundle)
    lock = bundle / "resources.lock.json"
    text = lock.read_text()
    if damage == "changed":
        _ = (bundle / ".vale.ini").write_text("Packages = Microsoft\n")
    elif damage == "extra":
        _ = (bundle / "styles/untracked.yml").write_text("extends: existence\n")
    elif damage == "duplicate":
        _ = lock.write_text(
            text.replace('"schemaVersion": 1', '"schemaVersion": 1, "schemaVersion": 1')
        )
    elif damage == "traversal":
        _ = lock.write_text(text.replace('".vale.ini":', '"../.vale.ini":'))
    elif damage == "boolean":
        _ = lock.write_text(text.replace('"schemaVersion": 1', '"schemaVersion": true'))
    assert installer.load_bundle(bundle) == installer.Failure(installer.FailureCode.INVALID_BUNDLE)


def test_config_has_no_remote_resolution() -> None:
    config = (SKILL / "assets/vale/.vale.ini").read_text()
    assert "Packages" not in config
    assert "https://" not in config
    assert "http://" not in config
    assert not list((SKILL / "assets/vale").rglob(".mcp.json"))


@pytest.fixture(scope="module")
def archive_path() -> Path:
    supplied = os.environ.get("TEST_VALE_ARCHIVE")
    if supplied is None:
        pytest.skip("Set TEST_VALE_ARCHIVE to the pinned archive for real CLI evidence.")
    path = Path(supplied)
    assert path.is_file()
    return path


@pytest.fixture(scope="module")
def installed(tmp_path_factory: pytest.TempPathFactory, archive_path: Path) -> installer.Installed:
    destination = tmp_path_factory.mktemp("vale") / "literal $(name); with spaces"
    outcome = installer.setup(destination, archive_path)
    assert isinstance(outcome, installer.Installed), outcome
    return outcome


def _is_mapping(value: object) -> TypeGuard[Mapping[object, object]]:
    return isinstance(value, Mapping)


def _is_list(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def lint(installed: installer.Installed, path: str, text: str) -> tuple[int, set[str]]:
    result = subprocess.run(
        [
            str(installed.executable),
            "--no-global",
            f"--config={installed.destination / '.vale.ini'}",
            "--output=JSON",
            f"--path={path}",
        ],
        input=text,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert result.returncode in {0, 1}, result.stderr
    payload: object = json.loads(result.stdout)
    assert _is_mapping(payload)
    checks: set[str] = set()
    for alerts in payload.values():
        assert _is_list(alerts)
        for alert in alerts:
            assert _is_mapping(alert)
            check = alert["Check"]
            assert isinstance(check, str)
            checks.add(check)
    return result.returncode, checks


def test_archive_mismatch_has_no_install_effect(tmp_path: Path, archive_path: Path) -> None:
    damaged = tmp_path / "damaged.tar.gz"
    raw = archive_path.read_bytes()
    _ = damaged.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    destination = tmp_path / "install"
    assert installer.setup(destination, damaged) == installer.Failure(
        installer.FailureCode.DIGEST_MISMATCH
    )
    assert not destination.exists()


@pytest.mark.parametrize(
    ("text", "expected", "code"),
    [
        ("Utilize the cache.\n", "Slopsentral.Diction", 1),
        ("Run the the check.\n", "Slopsentral.Repetition", 1),
        ("The check passed. I hope this helps.\n", "Slopsentral.Chatbot", 0),
        ("Send the \u00a7REQUEST\u00a7.\n", "Slopsentral.GlossaryMarker", 1),
        ("You should run the check.\n", "Slopsentral.Modals", 0),
        ("The tool integrates seamlessly.\n", "Slopsentral.Vocabulary", 0),
    ],
)
def test_each_tier_reaches_the_real_cli(
    installed: installer.Installed, text: str, expected: str, code: int
) -> None:
    # A BLOCKING rule is an error, which fails the run; an ADVISORY rule never does.
    assert lint(installed, "docs/guide.md", text) == (code, {expected})


@pytest.mark.parametrize("path", ["docs/tutorials/start.md", "docs/how-to/start.md"])
def test_no_path_selects_a_second_rule_set(installed: installer.Installed, path: str) -> None:
    assert lint(installed, path, "# Start\n\nThe server has features.\n") == (0, set())


def test_explicit_config_ignores_global_policy(
    installed: installer.Installed, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    _ = (tmp_path / ".vale.ini").write_text("[*]\nBasedOnStyles = DoesNotExist\n")
    assert lint(installed, "review-comment.md", "Use the file.\n") == (0, set())


def test_review_comment_uses_plain_rules_and_keeps_code(installed: installer.Installed) -> None:
    assert lint(installed, "review-comment.md", "Use `utilize()` here.\n") == (0, set())
    _, checks = lint(installed, "review-comment.md", "Utilize the file.\n")
    assert checks == {"Slopsentral.Diction"}


def test_offline_install_and_lint_under_network_denial(tmp_path: Path, archive_path: Path) -> None:
    sandbox = Path("/usr/bin/sandbox-exec")
    if not sandbox.is_file():
        pytest.skip("The network-denial oracle uses the macOS sandbox.")
    profile = "(version 1) (allow default) (deny network*)"
    probe = subprocess.run(
        [
            str(sandbox),
            "-p",
            profile,
            sys.executable,
            "-c",
            "import socket; socket.create_connection(('127.0.0.1', 9), timeout=1)",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert probe.returncode != 0
    assert "Operation not permitted" in probe.stderr
    destination = tmp_path / "offline"
    result = subprocess.run(
        [
            str(sandbox),
            "-p",
            profile,
            sys.executable,
            str(SKILL / "scripts/install_vale.py"),
            "--destination",
            str(destination),
            "--archive",
            str(archive_path),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    lint_result = subprocess.run(
        [
            str(sandbox),
            "-p",
            profile,
            str(destination / "bin/vale"),
            "--no-global",
            f"--config={destination / '.vale.ini'}",
            "--path=docs/cache.md",
            "--output=JSON",
        ],
        input="# Cache\n\nThe cache keeps files because reads take time.\n",
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert lint_result.returncode == 0
    assert json.loads(lint_result.stdout) == {}


def test_archive_cache_rechecks_bytes_before_install(
    tmp_path: Path, archive_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = tmp_path / "cache"
    raw = archive_path.read_bytes()

    def download(_release: object) -> bytes:
        return raw

    def unexpected(_release: object) -> bytes:
        pytest.fail("unexpected download")

    monkeypatch.setattr(installer, "download", download)
    assert isinstance(installer.setup(tmp_path / "first", None, cache), installer.Installed)
    monkeypatch.setattr(installer, "download", unexpected)
    assert isinstance(installer.setup(tmp_path / "second", None, cache), installer.Installed)
    (cached,) = cache.iterdir()
    _ = cached.write_bytes(b"damaged")
    output = tmp_path / "third"
    assert installer.setup(output, None, cache) == installer.Failure(
        installer.FailureCode.DIGEST_MISMATCH
    )
    assert not output.exists()
