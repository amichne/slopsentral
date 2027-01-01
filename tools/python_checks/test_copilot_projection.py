"""Exercise the GitHub Copilot tree that xchg publishes: catalog, delivery, and hooks."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from .decoded import table, tables

ROOT = Path(__file__).resolve().parents[2]
# The skills that each agent file states; an agent without a list has no key.
PRELOADS = {
    "delivery-steward": ["pull-request-lifecycle", "github-ci-operations"],
    "impact-scout": ["semantic-ratchet"],
    "openapi-contract-rater": None,
    "proof-reviewer": ["tdd", "type-driven-design"],
    "schema-type-enforcer": None,
    "slice-owner": ["tdd", "type-driven-design"],
}


@pytest.fixture(scope="module")
def marketplace(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("copilot projection") / "marketplace"
    result = subprocess.run(
        [
            "python3",
            "tools/xchg_project.py",
            "--source",
            ".",
            "--harness",
            "github-copilot",
            "--out",
            str(out),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return out / ".github/plugin"


def test_catalog_and_payload_delivery(marketplace: Path) -> None:
    catalog = table(json.loads((marketplace / "marketplace.json").read_bytes()))
    source = json.loads((ROOT / "source/adaptable.marketplace.json").read_bytes())
    entries = tables(catalog["plugins"])
    projected: set[str] = set()
    assert [entry["name"] for entry in entries] == [plugin["name"] for plugin in source["plugins"]]
    for entry in entries:
        name = str(entry["name"])
        bundle = marketplace / str(entry["source"])
        original = json.loads((ROOT / "source/plugins" / name / "plugin.json").read_bytes())
        manifest = json.loads((bundle / "plugin.json").read_bytes())
        assert (manifest["name"], manifest["version"]) == (name, original["version"])
        assert {skill.name for skill in (bundle / "skills").iterdir()} >= {
            skill["name"] for skill in original["skills"]
        }
        for skill in (bundle / "skills").iterdir():
            for file in ("SKILL.md", "skill.json"):
                authored = ROOT / "source/skills" / skill.name / file
                assert (skill / file).read_bytes() == authored.read_bytes(), skill
        for agent in original["agents"]:
            profile = (bundle / "agents" / Path(agent["path"]).name).read_text()
            header = profile.split("---\n", 2)[1]
            assert "\ndelegation:" not in header, agent["name"]
            fields: dict[str, object] = yaml.safe_load(header)
            assert fields.get("skills") == PRELOADS[agent["name"]]
            projected.add(agent["name"])
        registered = [f"./agents/{path.name}" for path in sorted((bundle / "agents").glob("*"))]
        assert manifest.get("agents", []) == registered
        assert len(registered) == len(original["agents"])
    assert projected == PRELOADS.keys()


def test_xchg_writes_the_lock_of_the_tree(marketplace: Path) -> None:
    lock = table(json.loads((marketplace / "xchg-lock.json").read_bytes()))
    assert (lock["type"], lock["host"]) == ("XCHG_LOCK", "copilot")


def test_xchg_writes_every_hook_for_copilot(marketplace: Path) -> None:
    """Copilot has no session source filter, so the context hook has no matcher."""
    files = sorted(marketplace.glob("*/hooks.json"))
    bundle = marketplace / "software-engineering"
    assert files == [bundle / "hooks.json"]
    run = 'uv run --locked --script "$PLUGIN_ROOT/hooks/'
    context = (
        'inject-instruction-context.py" --instruction agent-conduct '
        "--instruction type-driven-design --user-instructions"
    )
    assert json.loads(files[0].read_bytes()) == {
        "version": 1,
        "hooks": {
            "SessionStart": [{"type": "command", "bash": run + context, "timeoutSec": 10}],
            "PreToolUse": [
                {
                    "type": "command",
                    "bash": run + 'generated-edit-guard.py"',
                    "timeoutSec": 10,
                    "matcher": "Edit|Write",
                },
                {
                    "type": "command",
                    "bash": run + 'skill-route.py"',
                    "timeoutSec": 10,
                    "matcher": "Edit|Write",
                },
                {
                    "type": "command",
                    "bash": run + 'skill-route.py"',
                    "timeoutSec": 10,
                    "matcher": "Bash",
                },
            ],
        },
    }


def test_projected_hooks_run_from_the_bundle(marketplace: Path, tmp_path: Path) -> None:
    if shutil.which("uv") is None:
        pytest.skip("uv unavailable")
    bundle = marketplace / "software-engineering"
    assert json.loads((bundle / "plugin.json").read_bytes())["hooks"] == "./hooks.json"
    events = table(table(json.loads((bundle / "hooks.json").read_bytes()))["hooks"])
    (temporary := tmp_path / "temporary").mkdir()
    environment = {
        **os.environ,
        "TMPDIR": str(temporary),
        "XDG_RUNTIME_DIR": "",
        "PLUGIN_ROOT": str(bundle),
        "HOME": str(tmp_path),
        "SLOPSENTRAL_USER_INSTRUCTIONS": str(tmp_path / "absent.md"),
    }

    def run(event: str, payload: dict[str, object]) -> dict[str, dict[str, object]]:
        """The answer of each script whose matcher names the tool, by the name of the script."""
        tool = payload.get("tool_name")
        hooks = [
            hook
            for hook in tables(events[event])
            if tool is None or str(tool) in str(hook["matcher"]).split("|")
        ]
        common = {
            "hook_event_name": event,
            "session_id": "s",
            "timestamp": "2026-12-31T00:00:00.000Z",
            "cwd": str(tmp_path),
        }
        answers: dict[str, dict[str, object]] = {}
        for command in [str(hook["bash"]) for hook in hooks]:
            script = re.search(r"/hooks/([\w.-]+)", command)
            assert script is not None
            assert script[1] not in answers
            stdout = subprocess.run(
                ["bash", "-c", command],
                input=json.dumps({**common, **payload}),
                capture_output=True,
                text=True,
                env=environment,
                check=True,
            ).stdout
            answers[script[1]] = table(json.loads(stdout)) if stdout.strip() else {}
        return answers

    def reason(answer: dict[str, object]) -> str:
        output = table(answer["hookSpecificOutput"])
        assert output["permissionDecision"] == "deny"
        return str(output["permissionDecisionReason"])

    policy = "\n\n".join(
        (bundle / "instructions" / f"{name}.md").read_text().strip()
        for name in ("agent-conduct", "type-driven-design")
    )
    # Copilot reads only a top-level `additionalContext` for this event.
    for source in ("startup", "resume", "new"):
        assert run("SessionStart", {"source": source}) == {
            "inject-instruction-context.py": {"additionalContext": policy}
        }, source
    _ = subprocess.run(("git", "init", "-q", str(tmp_path)), check=True)
    _ = (tmp_path / ".gitattributes").write_text(
        "/install.sh linguist-generated generator=installer\n"
    )

    def edit(name: str) -> dict[str, object]:
        return {"tool_name": "Edit", "tool_input": {"file_path": str(tmp_path / name)}}

    # Copilot reads the nested denial only when the event name has the spelling `PreToolUse`.
    assert sorted(events) == ["PreToolUse", "SessionStart"]
    silent: dict[str, object] = {}
    answers = run("PreToolUse", edit("install.sh"))
    assert answers.keys() == {"generated-edit-guard.py", "skill-route.py"}
    assert "generator=installer" in reason(answers["generated-edit-guard.py"])
    assert answers["skill-route.py"] == silent
    both_silent = {"generated-edit-guard.py": silent, "skill-route.py": silent}
    assert run("PreToolUse", edit("authored.sh")) == both_silent
    answers = run("PreToolUse", edit("tools/report.py"))
    assert answers["generated-edit-guard.py"] == silent
    assert "/portable-scripts, /type-driven-design." in reason(answers["skill-route.py"])
    assert run("PreToolUse", edit("tools/report.py")) == both_silent
    push: dict[str, object] = {"tool_name": "Bash", "tool_input": {"command": "git push"}}
    answers = run("PreToolUse", push)
    assert answers.keys() == {"skill-route.py"}
    assert "/pull-request-lifecycle." in reason(answers["skill-route.py"])
    assert run("PreToolUse", push) == {"skill-route.py": silent}
