"""`xchg check` findings for the published trees are exact data, and a new one fails the run."""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parents[2]
# An xchg whose projection holds no files and whose check prints `CHECK_OUTPUT`.
STUB = """
import sys
report = b'{"findings": []}' if sys.argv[1] == "project" else CHECK_OUTPUT
_ = sys.stdout.buffer.write(report)
"""
FINDING = {"plugin": "a", "code": "DERIVED", "subject": "HOOK hooks/a.json", "detail": "Example"}
OPENAI_EXPLICIT = "policy:\n  allow_implicit_invocation: false\n"


class Checkout(Protocol):
    home: Path


class Finding(Protocol):
    code: str

    def to_json(self) -> dict[str, str]: ...


class Shadow(Protocol):
    CHECK_FINDINGS: dict[str, tuple[str, ...]]
    XchgError: type[Exception]
    check: Callable[[str, Path, Path], tuple[Finding, ...]]
    changed_checks: Callable[[dict[str, tuple[Finding, ...]]], dict[str, list[str]]]
    Finding: Callable[[str, str, str, str], Finding]
    HOSTS: dict[str, str]


@pytest.fixture
def shadow(monkeypatch: pytest.MonkeyPatch) -> Shadow:
    monkeypatch.setattr(sys, "path", [str(ROOT / "tools"), *sys.path])
    return cast("Shadow", cast("object", importlib.import_module("xchg_shadow")))


@pytest.fixture
def xchg_home(shadow: Shadow) -> Path:
    """The xchg checkout; `shadow` has put its module on the path."""
    assert shadow
    module = importlib.import_module("xchg_project")
    return cast("Callable[[], Checkout]", module.checkout)().home


def _codex_tree(root: Path, plugins: dict[str, str], openai: str = "") -> Path:
    """A Codex marketplace in which each plugin registers one skill."""
    bundles = root / ".agents/plugins"
    entries: list[dict[str, object]] = []
    for plugin, skill in plugins.items():
        manifest = bundles / plugin / ".codex-plugin/plugin.json"
        manifest.parent.mkdir(parents=True)
        interface = {
            "displayName": plugin,
            "shortDescription": "Example",
            "longDescription": "Example",
            "developerName": "Owner",
            "category": "Coding",
        }
        _ = manifest.write_text(
            json.dumps({"name": plugin, "skills": "./skills/", "interface": interface})
        )
        folder = bundles / plugin / "skills" / skill
        folder.mkdir(parents=True)
        _ = (folder / "SKILL.md").write_text(f"---\nname: {skill}\ndescription: Example\n---\n")
        facts: dict[str, object] = {
            "type": "SKILL_FACTS",
            "schemaVersion": 1,
            "invocation": "IMPLICIT",
            "governs": list[object](),
        }
        _ = (folder / "skill.json").write_text(json.dumps(facts))
        if openai:
            (folder / "agents").mkdir()
            _ = (folder / "agents/openai.yaml").write_text(openai)
        entries.append(
            {
                "name": plugin,
                "source": {"source": "local", "path": "./.agents/plugins/" + plugin},
                "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                "category": "Coding",
            }
        )
    catalog = {"name": "kit", "interface": {"displayName": "Kit"}, "plugins": entries}
    _ = (bundles / "marketplace.json").write_text(json.dumps(catalog))
    return root


def test_a_tree_in_normal_form_has_no_findings(
    shadow: Shadow, xchg_home: Path, tmp_path: Path
) -> None:
    tree = _codex_tree(tmp_path, {"a": "one", "b": "two"})
    assert shadow.check("codex", xchg_home, tree) == ()


def test_a_skill_name_that_two_plugins_register_changes_the_check(
    shadow: Shadow, xchg_home: Path, tmp_path: Path
) -> None:
    tree = _codex_tree(tmp_path, {"a": "one", "b": "one"})
    found = shadow.check("codex", xchg_home, tree)
    assert [finding.code for finding in found] == ["DUPLICATE_NAME"]
    observed = {
        name: tuple(shadow.Finding("", code, "", "") for code in codes)
        for name, codes in shadow.CHECK_FINDINGS.items()
    }
    assert shadow.changed_checks(observed) == {}
    assert shadow.changed_checks(observed | {"codex": found}) == {"codex": ["DUPLICATE_NAME"]}


def test_a_tree_whose_policy_files_disagree_is_rejected(
    shadow: Shadow, xchg_home: Path, tmp_path: Path
) -> None:
    tree = _codex_tree(tmp_path, {"a": "one"}, OPENAI_EXPLICIT)
    with pytest.raises(shadow.XchgError, match=r"xchg check rejected codex: .*CONFLICTING_POLICY"):
        _ = shadow.check("codex", xchg_home, tree)


def test_a_plugin_directory_inside_another_is_rejected(
    shadow: Shadow, xchg_home: Path, tmp_path: Path
) -> None:
    tree = _codex_tree(tmp_path, {"a": "one", "b": "two"})
    bundles = tree / ".agents/plugins"
    _ = (bundles / "b").rename(bundles / "a/b")
    catalog = bundles / "marketplace.json"
    _ = catalog.write_text(catalog.read_text().replace("plugins/b", "plugins/a/b"))
    with pytest.raises(shadow.XchgError, match=r"xchg check rejected codex: .*UNSAFE_PATH"):
        _ = shadow.check("codex", xchg_home, tree)


def test_every_host_has_expected_check_findings(shadow: Shadow) -> None:
    assert shadow.CHECK_FINDINGS.keys() == shadow.HOSTS.keys()


def test_the_run_checks_the_published_tree_of_every_host(shadow: Shadow) -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools/xchg_shadow.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode, result.stderr) == (0, "")
    report: dict[str, dict[str, object]] = json.loads(result.stdout)
    assert report["type"] == "SHADOW_MATCHED"
    assert report["checks"].keys() == shadow.HOSTS.keys()


def _stub(home: Path, output: bytes) -> Path:
    home.mkdir()
    _ = (home / "launch.py").write_text(STUB.replace("CHECK_OUTPUT", repr(output)))
    return home


def _report(**changes: object) -> bytes:
    return json.dumps({"type": "CHECKED", "findings": [FINDING], **changes}).encode()


def test_a_finding_keeps_every_field_that_xchg_reports(shadow: Shadow, tmp_path: Path) -> None:
    found = shadow.check("codex", _stub(tmp_path / "xchg", _report()), tmp_path)
    assert [finding.to_json() for finding in found] == [FINDING]


@pytest.mark.parametrize(
    ("output", "fault"),
    [
        pytest.param(b"", "not JSON", id="empty"),
        pytest.param(b'{"type": "CHECKED"', "not JSON", id="cut-off"),
        pytest.param(b'{"type": "\xff"}', "not JSON", id="not-utf-8"),
        pytest.param(b"[]", "not an object", id="list"),
        pytest.param(b'{"findings": []}', "its type is not CHECKED", id="no-type"),
        pytest.param(_report(type="PROJECTED"), "its type is not CHECKED", id="another-type"),
        pytest.param(b'{"type": "CHECKED"}', "findings is not a list", id="no-findings"),
        pytest.param(_report(findings={}), "findings is not a list", id="findings-object"),
        pytest.param(_report(findings=["a"]), r"findings\[0\] is not", id="text-finding"),
        pytest.param(
            _report(findings=[FINDING, {"code": "DERIVED"}]),
            r"findings\[1\] is not",
            id="finding-without-a-key",
        ),
        pytest.param(
            _report(findings=[FINDING | {"code": 1}]), r"findings\[0\] is not", id="number-code"
        ),
    ],
)
def test_a_malformed_check_report_is_an_error_with_its_fault(
    shadow: Shadow, tmp_path: Path, output: bytes, fault: str
) -> None:
    home = _stub(tmp_path / "xchg", output)
    with pytest.raises(shadow.XchgError, match=f"^xchg check of codex is malformed: .*{fault}"):
        _ = shadow.check("codex", home, tmp_path)


@pytest.mark.parametrize("output", [b"", b'{"type": "CHECKED"}'], ids=["empty", "no-findings"])
def test_a_malformed_check_report_ends_the_run_by_name(tmp_path: Path, output: bytes) -> None:
    home = _stub(tmp_path / "xchg", output)
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools/xchg_shadow.py")],
        env={**os.environ, "XCHG_HOME": str(home)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode, result.stdout) == (1, "")
    report: dict[str, object] = json.loads(result.stderr)
    assert report["type"] == "SHADOW_FAILED"
    assert report["xchg"] == {"type": "OVERRIDE_WITHOUT_COMMIT", "directory": str(home)}
    assert "xchg check of codex is malformed" in str(report["message"])
