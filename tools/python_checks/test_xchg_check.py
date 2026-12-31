"""`xchg check` findings for the published trees are exact data, and a new one fails the run."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parents[2]
OPENAI_EXPLICIT = "policy:\n  allow_implicit_invocation: false\n"


class Checkout(Protocol):
    home: Path


class Shadow(Protocol):
    CHECK_FINDINGS: dict[str, tuple[str, ...]]
    UNCHECKED: dict[str, str]
    XchgError: type[Exception]
    check: Callable[[str, Path, Path], list[dict[str, str]]]
    changed_checks: Callable[[dict[str, list[dict[str, str]]]], dict[str, list[str]]]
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
    assert shadow.check("codex", xchg_home, tree) == []


def test_a_skill_name_that_two_plugins_register_changes_the_check(
    shadow: Shadow, xchg_home: Path, tmp_path: Path
) -> None:
    tree = _codex_tree(tmp_path, {"a": "one", "b": "one"})
    found = shadow.check("codex", xchg_home, tree)
    assert [item["code"] for item in found] == ["DUPLICATE_NAME"]
    observed = {
        name: [{"code": code} for code in codes] for name, codes in shadow.CHECK_FINDINGS.items()
    }
    assert shadow.changed_checks(observed) == {}
    assert shadow.changed_checks(observed | {"codex": found}) == {"codex": ["DUPLICATE_NAME"]}


def test_a_tree_whose_policy_files_disagree_is_rejected(
    shadow: Shadow, xchg_home: Path, tmp_path: Path
) -> None:
    tree = _codex_tree(tmp_path, {"a": "one"}, OPENAI_EXPLICIT)
    with pytest.raises(shadow.XchgError, match=r"xchg check rejected codex: .*CONFLICTING_POLICY"):
        _ = shadow.check("codex", xchg_home, tree)


def test_every_host_is_checked_or_left_out_with_a_reason(shadow: Shadow) -> None:
    assert shadow.CHECK_FINDINGS.keys() ^ shadow.UNCHECKED.keys() == shadow.HOSTS.keys()
    assert all(shadow.UNCHECKED.values())
