"""`xchg check` findings for the published trees are exact data, and a new one fails the run."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import xchg_check
import xchg_project
from xchg_ir import Harness

ROOT = Path(__file__).resolve().parents[2]
# An xchg whose projection writes no file and prints `PROJECT_OUTPUT`; its check prints
# `CHECK_OUTPUT`.
STUB = """
import sys
report = PROJECT_OUTPUT if sys.argv[1] == "project" else CHECK_OUTPUT
_ = sys.stdout.buffer.write(report)
"""
FINDING = {"plugin": "a", "code": "DERIVED", "subject": "HOOK hooks/a.json", "detail": "Example"}
OPENAI_EXPLICIT = "policy:\n  allow_implicit_invocation: false\n"


@pytest.fixture
def xchg_home() -> Path:
    return xchg_project.checkout().home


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


def test_a_tree_in_normal_form_has_no_findings(xchg_home: Path, tmp_path: Path) -> None:
    tree = _codex_tree(tmp_path, {"a": "one", "b": "two"})
    assert xchg_check.check(Harness.CODEX, xchg_home, tree) == ()


def test_a_skill_name_that_two_plugins_register_changes_the_check(
    xchg_home: Path, tmp_path: Path
) -> None:
    tree = _codex_tree(tmp_path, {"a": "one", "b": "one"})
    found = xchg_check.check(Harness.CODEX, xchg_home, tree)
    assert [finding.code for finding in found] == ["DUPLICATE_NAME"]
    observed = {
        name: tuple(xchg_check.Finding("", code, "", "") for code in codes)
        for name, codes in xchg_check.CHECK_FINDINGS.items()
    }
    assert xchg_check.changed_checks(observed) == {}
    assert xchg_check.changed_checks(observed | {Harness.CODEX: found}) == {
        Harness.CODEX: ["DUPLICATE_NAME"]
    }


def test_a_tree_whose_policy_files_disagree_is_rejected(xchg_home: Path, tmp_path: Path) -> None:
    tree = _codex_tree(tmp_path, {"a": "one"}, OPENAI_EXPLICIT)
    with pytest.raises(
        xchg_check.XchgError, match=r"xchg check rejected codex: .*CONFLICTING_POLICY"
    ):
        _ = xchg_check.check(Harness.CODEX, xchg_home, tree)


def test_a_plugin_directory_inside_another_is_rejected(xchg_home: Path, tmp_path: Path) -> None:
    tree = _codex_tree(tmp_path, {"a": "one", "b": "two"})
    bundles = tree / ".agents/plugins"
    _ = (bundles / "b").rename(bundles / "a/b")
    catalog = bundles / "marketplace.json"
    _ = catalog.write_text(catalog.read_text().replace("plugins/b", "plugins/a/b"))
    with pytest.raises(xchg_check.XchgError, match=r"xchg check rejected codex: .*UNSAFE_PATH"):
        _ = xchg_check.check(Harness.CODEX, xchg_home, tree)


def test_every_host_has_expected_check_findings() -> None:
    assert xchg_check.CHECK_FINDINGS.keys() == set(Harness)


def test_the_run_checks_the_published_tree_of_every_host() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools/xchg_check.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode, result.stderr) == (0, "")
    report: dict[str, dict[str, object]] = json.loads(result.stdout)
    assert report["type"] == "FINDINGS_MATCHED"
    assert report["checks"].keys() == set(Harness)


def test_the_run_takes_no_argument(capsys: pytest.CaptureFixture[str]) -> None:
    assert xchg_check.main(["--update-baseline"]) == 2
    assert capsys.readouterr() == ("", xchg_check.USAGE + "\n")


def test_every_host_has_expected_hook_findings() -> None:
    assert xchg_check.HOOK_FINDINGS.keys() == set(Harness)


@pytest.mark.parametrize(
    ("subject", "hook"),
    [
        ("hooks.json", True),
        ("hooks/hooks.json:PreToolUse[0].hooks[0].command", True),
        ("HOOKS hooks/hooks.json", True),
        ("claude.manifest.hooks", True),
        ("agents/slice-owner.agent.md", False),
        ("description", False),
    ],
)
def test_a_finding_belongs_to_a_hook_by_its_subject(subject: str, *, hook: bool) -> None:
    found = xchg_check.Finding("a", "DROPPED", subject, "Example")
    assert xchg_check.hook_findings((found,)) == ((found,) if hook else ())


def test_every_host_has_expected_preload_findings() -> None:
    assert xchg_check.PRELOAD_FINDINGS.keys() == set(Harness)


# The agents whose list xchg drops, and the hosts that it drops it for.
PRELOADS = {
    "agents/delivery-steward.agent.md": "pull-request-lifecycle, github-ci-operations",
    "agents/impact-scout.agent.md": "semantic-ratchet",
    "agents/proof-reviewer.agent.md": "tdd, type-driven-design",
    "agents/slice-owner.agent.md": "tdd, type-driven-design",
}
DROPPING = {Harness.CODEX, Harness.AMP}


@pytest.mark.parametrize("harness", Harness)
def test_xchg_drops_each_preload_list_on_exactly_these_hosts(harness: Harness) -> None:
    found = [
        (finding.code, finding.subject, finding.detail.partition(": ")[0])
        for finding in xchg_check.PRELOAD_FINDINGS[harness]
    ]
    lost = [
        ("DROPPED", path, f"Agent '{Path(path).name.partition('.')[0]}' preloads {skills}")
        for path, skills in PRELOADS.items()
    ]
    assert found == (lost if harness in DROPPING else [])


@pytest.mark.parametrize(
    ("code", "detail", "preload"),
    [
        ("DROPPED", "Agent 'scout' preloads tdd: xchg knows no codex field for this list", True),
        ("REWRITTEN", "States the skills that the agent preloads as tdd", True),
        ("REFERENCE_ONLY", "Codex plugins do not register AGENT components", False),
    ],
)
def test_a_finding_belongs_to_a_preload_by_its_detail(
    code: str, detail: str, *, preload: bool
) -> None:
    found = xchg_check.Finding("a", code, "agents/scout.agent.md", detail)
    assert xchg_check.preload_findings((found,)) == ((found,) if preload else ())


def test_each_lost_new_or_repeated_hook_finding_is_named() -> None:
    expected = dict(xchg_check.HOOK_FINDINGS)
    assert xchg_check.changed_hooks(expected) == {}
    kept, lost = expected[Harness.GITHUB_COPILOT][:-1], expected[Harness.GITHUB_COPILOT][-1]
    new = xchg_check.Finding("a", "DROPPED", "hooks/hooks.json:Stop[0]", "Example")
    observed = expected | {Harness.GITHUB_COPILOT: (new, *kept), Harness.CLAUDE: (new, new)}
    assert xchg_check.changed_hooks(observed) == {
        Harness.GITHUB_COPILOT: xchg_check.FindingChange(missing=(lost,), unexpected=(new,)),
        Harness.CLAUDE: xchg_check.FindingChange(
            missing=expected[Harness.CLAUDE], unexpected=(new, new)
        ),
    }


def _stub(home: Path, output: bytes, projected: bytes = b'{"findings": []}') -> Path:
    home.mkdir()
    script = STUB.replace("CHECK_OUTPUT", repr(output)).replace("PROJECT_OUTPUT", repr(projected))
    _ = (home / "launch.py").write_text(script)
    return home


def _run(home: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "tools/xchg_check.py")],
        env={**os.environ, "XCHG_HOME": str(home)},
        capture_output=True,
        text=True,
        check=False,
    )


def _report(**changes: object) -> bytes:
    return json.dumps({"type": "CHECKED", "findings": [FINDING], **changes}).encode()


def test_a_finding_keeps_every_field_that_xchg_reports(tmp_path: Path) -> None:
    found = xchg_check.check(Harness.CODEX, _stub(tmp_path / "xchg", _report()), tmp_path)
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
    tmp_path: Path, output: bytes, fault: str
) -> None:
    home = _stub(tmp_path / "xchg", output)
    with pytest.raises(xchg_check.XchgError, match=f"^xchg check of codex is malformed: .*{fault}"):
        _ = xchg_check.check(Harness.CODEX, home, tmp_path)


@pytest.mark.parametrize("output", [b"", b'{"type": "CHECKED"}'], ids=["empty", "no-findings"])
def test_a_malformed_check_report_ends_the_run_by_name(tmp_path: Path, output: bytes) -> None:
    home = _stub(tmp_path / "xchg", output)
    result = _run(home)
    assert (result.returncode, result.stdout) == (1, "")
    report: dict[str, object] = json.loads(result.stderr)
    assert report["type"] == "CHECK_FAILED"
    assert report["xchg"] == {"type": "OVERRIDE_WITHOUT_COMMIT", "directory": str(home)}
    assert "xchg check of codex is malformed" in str(report["message"])


def test_a_dropped_hook_ends_the_run_by_name(tmp_path: Path) -> None:
    clean = json.dumps({"type": "CHECKED", "findings": []}).encode()
    dropped = FINDING | {"code": "DROPPED", "subject": "hooks/a.json:PreToolUse[0]"}
    other = FINDING | {"code": "DROPPED", "subject": "description"}
    projected = json.dumps({"findings": [dropped, other]}).encode()
    result = _run(_stub(tmp_path / "xchg", clean, projected))
    report: dict[str, dict[str, object]] = json.loads(result.stdout)
    assert (result.returncode, report["type"]) == (1, "HOOK_FINDINGS_CHANGED")
    assert report["changedHooks"]["codex"] == {"missing": [], "unexpected": [dropped]}


def test_a_changed_preload_ends_the_run_by_name(tmp_path: Path) -> None:
    clean = json.dumps({"type": "CHECKED", "findings": []}).encode()
    lost = FINDING | {
        "code": "DROPPED",
        "subject": "agents/a.agent.md",
        "detail": "Agent 'a' preloads b: no field",
    }
    projected = json.dumps({"findings": [lost]}).encode()
    result = _run(_stub(tmp_path / "xchg", clean, projected))
    report: dict[str, dict[str, dict[str, object]]] = json.loads(result.stdout)
    assert result.returncode == 1
    assert report["changedPreloads"]["claude"] == {"missing": [], "unexpected": [lost]}
    missing = xchg_check.PRELOAD_FINDINGS[Harness.CODEX]
    assert report["changedPreloads"]["codex"] == {
        "missing": [finding.to_json() for finding in missing],
        "unexpected": [lost],
    }


def test_a_malformed_projection_finding_ends_the_run_by_name(tmp_path: Path) -> None:
    projected = json.dumps({"findings": [FINDING, "a"]}).encode()
    result = _run(_stub(tmp_path / "xchg", _report(), projected))
    assert (result.returncode, result.stdout) == (1, "")
    report: dict[str, object] = json.loads(result.stderr)
    assert report["type"] == "CHECK_FAILED"
    assert report["message"] == "xchg project of codex is malformed: findings[1] is not a finding"
