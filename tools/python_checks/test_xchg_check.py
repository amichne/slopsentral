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
from xchg_check import FindingKind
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
# An xchg that replays `findings.json`, which holds the projection findings of each host.
REPLAY = """
import json, sys
from pathlib import Path
findings = json.loads((Path(__file__).parent / "findings.json").read_bytes())
if sys.argv[1] == "project":
    print(json.dumps({"findings": findings[sys.argv[sys.argv.index("--to") + 1]]}))
else:
    print(json.dumps({"type": "CHECKED", "findings": []}))
"""
# The report type and the report field of a difference, for each kind of finding.
REPORTED = {
    FindingKind.HOOK: ("HOOK_FINDINGS_CHANGED", "changedHooks"),
    FindingKind.PRELOAD: ("PRELOAD_FINDINGS_CHANGED", "changedPreloads"),
    FindingKind.AGENT: ("AGENT_FINDINGS_CHANGED", "changedAgents"),
    FindingKind.ELSEWHERE: ("ELSEWHERE_FINDINGS_CHANGED", "changedElsewhere"),
    FindingKind.OTHER: ("OTHER_FINDINGS_CHANGED", "changedOthers"),
}
type Observed = dict[str, list[dict[str, str]]]
# One `changed…` field of the report: the missing and the unexpected findings of each host.
type Changes = dict[str, Observed]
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


@pytest.fixture(scope="module")
def pinned_run() -> subprocess.CompletedProcess[str]:
    """The check of this repository with the pinned xchg."""
    return subprocess.run(
        [sys.executable, str(ROOT / "tools/xchg_check.py")],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture(scope="module")
def observed(pinned_run: subprocess.CompletedProcess[str]) -> Observed:
    """Every finding that the pinned xchg reports about the projection to each host."""
    report: dict[str, Observed] = json.loads(pinned_run.stdout)
    return report["findings"]


def test_the_run_checks_the_published_tree_of_every_host(
    pinned_run: subprocess.CompletedProcess[str],
) -> None:
    assert (pinned_run.returncode, pinned_run.stderr) == (0, "")
    report: dict[str, dict[str, object]] = json.loads(pinned_run.stdout)
    assert report["type"] == "FINDINGS_MATCHED"
    assert report["checks"].keys() == set(Harness)


def test_the_run_takes_no_argument(capsys: pytest.CaptureFixture[str]) -> None:
    assert xchg_check.main(["--update-baseline"]) == 2
    assert capsys.readouterr() == ("", xchg_check.USAGE + "\n")


@pytest.mark.parametrize("kind", FindingKind)
def test_each_table_states_every_host_and_only_findings_of_its_kind(kind: FindingKind) -> None:
    table = xchg_check.gate(kind).table
    assert table.keys() == set(Harness)
    assert {xchg_check.kind_of(finding) for found in table.values() for finding in found} == {kind}


@pytest.mark.parametrize("harness", Harness)
def test_the_tables_together_are_every_finding_of_the_host(
    observed: Observed, harness: Harness
) -> None:
    stated = [
        finding.to_json()
        for kind in FindingKind
        for finding in xchg_check.gate(kind).table[harness]
    ]
    assert _sorted(stated) == _sorted(observed[harness])


@pytest.mark.parametrize(
    ("code", "subject", "detail", "kind"),
    [
        ("DROPPED", "hooks.json", "Example", FindingKind.HOOK),
        ("DROPPED", "hooks/a.json:Stop[0].hooks[0].command", "Example", FindingKind.HOOK),
        ("DERIVED", "HOOKS hooks/hooks.json", "Example", FindingKind.HOOK),
        ("DROPPED", "claude.manifest.hooks", "Example", FindingKind.HOOK),
        ("DROPPED", "agents/a.agent.md", "Agent 'a' preloads tdd: no field", FindingKind.PRELOAD),
        ("REWRITTEN", "agents/a.agent.md", "The agent preloads tdd", FindingKind.PRELOAD),
        ("REFERENCE_ONLY", "agents/a.agent.md", "No AGENT components", FindingKind.AGENT),
        ("REWRITTEN", "prompts/a.md", "Converted agents/a.agent.md", FindingKind.AGENT),
        ("REFERENCE_ONLY", "instructions/a.md", "No INSTRUCTION components", FindingKind.OTHER),
        ("DERIVED", "skills/a/agents/openai.yaml", "States a look", FindingKind.OTHER),
        ("DROPPED", "description", "No such field", FindingKind.OTHER),
        (
            "DROPPED",
            "hooks/a.mjs",
            "The IR gives b.mjs at this path only to pi",
            FindingKind.ELSEWHERE,
        ),
        ("DROPPED", "pi.package.a", "No amp field holds this pi value", FindingKind.ELSEWHERE),
        ("DROPPED", "pi.package.a", "No pi field holds this value", FindingKind.OTHER),
    ],
)
def test_a_finding_has_one_kind(code: str, subject: str, detail: str, kind: FindingKind) -> None:
    assert xchg_check.kind_of(xchg_check.Finding("a", code, subject, detail)) is kind


# The skills that each agent with a role preloads.
PRELOADS = {
    "delivery-steward": "pull-request-lifecycle, github-ci-operations",
    "impact-scout": "semantic-ratchet",
    "proof-reviewer": "tdd, type-driven-design",
    "slice-owner": "tdd, type-driven-design",
}
DROPPED_LIST = [("DROPPED", f"agents/{agent}.agent.md", agent) for agent in PRELOADS]
# What becomes of each list. The prompt of Pi loses it, and its profile names the skills.
LOST_PRELOADS: dict[Harness, list[tuple[str, str, str]]] = {
    Harness.CODEX: DROPPED_LIST,
    Harness.GITHUB_COPILOT: [],
    Harness.AMP: DROPPED_LIST,
    Harness.PI: [
        *DROPPED_LIST,
        *(("UNSUPPORTED", f"subagents/{agent}.md", agent) for agent in PRELOADS),
    ],
    Harness.CLAUDE: [],
}


@pytest.mark.parametrize("harness", Harness)
def test_xchg_reports_each_preload_list_that_a_host_cannot_hold(harness: Harness) -> None:
    found = [
        (finding.code, finding.subject, finding.detail.partition(": ")[0])
        for finding in xchg_check.PRELOAD_FINDINGS[harness]
    ]
    assert found == [
        (code, subject, f"Agent '{agent}' preloads {PRELOADS[agent]}")
        for code, subject, agent in LOST_PRELOADS[harness]
    ]


# The hosts without a field that turns app connectors off.
WITHOUT_APPS = frozenset({Harness.CLAUDE, Harness.GITHUB_COPILOT, Harness.AMP, Harness.PI})


@pytest.mark.parametrize("harness", Harness)
def test_xchg_drops_the_app_limit_of_each_role_on_exactly_these_hosts(
    observed: Observed, harness: Harness
) -> None:
    found = [
        (finding["code"], finding["subject"])
        for finding in observed[harness]
        if "has app connectors off" in finding["detail"]
    ]
    lost = (
        [("DROPPED", f"agents/{agent}.agent.md") for agent in PRELOADS]
        if harness in WITHOUT_APPS
        else []
    )
    assert sorted(found) == lost


def test_no_profile_of_pi_loses_a_tool(observed: Observed) -> None:
    """Only the prompt has no tool limit. A profile with another limit than its role is a defect."""
    lost = [
        finding["subject"] for finding in observed[Harness.PI] if "may use" in finding["detail"]
    ]
    assert sorted(lost) == [f"agents/{agent}.agent.md" for agent in PRELOADS]


def test_each_lost_new_or_repeated_hook_finding_is_named() -> None:
    expected = dict(xchg_check.HOOK_FINDINGS)
    assert xchg_check.changed_findings(expected)[FindingKind.HOOK] == {}
    kept, lost = expected[Harness.GITHUB_COPILOT][:-1], expected[Harness.GITHUB_COPILOT][-1]
    new = xchg_check.Finding("a", "DROPPED", "hooks/hooks.json:Stop[0]", "Example")
    observed = expected | {Harness.GITHUB_COPILOT: (new, *kept), Harness.CLAUDE: (new, new)}
    assert xchg_check.changed_findings(observed)[FindingKind.HOOK] == {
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


def _replay(home: Path, observed: Observed) -> tuple[int, dict[str, Changes]]:
    """Run the check with an xchg that reports `observed` for the projection to each host."""
    home.mkdir()
    _ = (home / "launch.py").write_text(REPLAY)
    by_xchg_host = {Harness(host).xchg_host: found for host, found in observed.items()}
    _ = (home / "findings.json").write_text(json.dumps(by_xchg_host))
    result = _run(home)
    assert result.stderr == ""
    report: dict[str, Changes] = json.loads(result.stdout)
    return result.returncode, report


def _finding(plugin: str, code: str, subject: str, detail: str) -> dict[str, str]:
    return {"plugin": plugin, "code": code, "subject": subject, "detail": detail}


def test_the_replayed_findings_of_the_repository_match(tmp_path: Path, observed: Observed) -> None:
    status, report = _replay(tmp_path / "xchg", observed)
    assert (status, report["type"]) == (0, "FINDINGS_MATCHED")


@pytest.mark.parametrize(
    ("harness", "new", "kind"),
    [
        pytest.param(
            Harness.CLAUDE,
            _finding("a", "REWRITTEN", "agents/scout.agent.md", "Claude gets another header"),
            FindingKind.AGENT,
            id="claude-agent-rewritten",
        ),
        pytest.param(
            Harness.CODEX,
            _finding("a", "REFERENCE_ONLY", "agents/b.agent.md", "Codex does not register AGENT"),
            FindingKind.AGENT,
            id="codex-agent-reference-only",
        ),
        pytest.param(
            Harness.CODEX,
            _finding("a", "REFERENCE_ONLY", "instructions/b.md", "Codex does not register it"),
            FindingKind.OTHER,
            id="codex-instruction-reference-only",
        ),
        pytest.param(
            Harness.PI,
            _finding("", "DROPPED", "description", "Pi catalogs have no such field"),
            FindingKind.OTHER,
            id="pi-dropped",
        ),
    ],
)
def test_an_unlisted_finding_ends_the_run_by_name(
    tmp_path: Path, observed: Observed, harness: Harness, new: dict[str, str], kind: FindingKind
) -> None:
    status, report = _replay(tmp_path / "xchg", observed | {harness: [*observed[harness], new]})
    expected, field = REPORTED[kind]
    assert (status, report["type"]) == (1, expected)
    assert report[field] == {harness: {"missing": [], "unexpected": [new]}}


@pytest.mark.parametrize("harness", Harness)
def test_each_listed_finding_that_xchg_changes_or_loses_ends_the_run(
    tmp_path: Path, observed: Observed, harness: Harness
) -> None:
    """Every finding of the host loses its last character, except the first one, which is gone."""
    lost, *rest = observed[harness]
    changed = [finding | {"detail": finding["detail"][:-1]} for finding in rest]
    status, report = _replay(tmp_path / "xchg", observed | {harness: changed})
    assert status == 1
    differences = [
        report[field][harness] for _, field in REPORTED.values() if harness in report.get(field, {})
    ]
    missing = [finding for change in differences for finding in change["missing"]]
    unexpected = [finding for change in differences for finding in change["unexpected"]]
    assert _sorted(missing) == _sorted([lost, *rest])
    assert _sorted(unexpected) == _sorted(changed)


def _sorted(findings: list[dict[str, str]]) -> list[dict[str, str]]:
    return sorted(findings, key=lambda finding: tuple(finding.values()))
