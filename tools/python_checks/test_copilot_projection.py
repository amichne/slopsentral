"""Exercise the GitHub Copilot tree that xchg publishes: catalog, delivery, and hooks."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from .decoded import table, tables

ROOT = Path(__file__).resolve().parents[2]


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
            assert "\ndelegation:" not in profile.split("---\n", 2)[1], agent["name"]


def test_xchg_writes_the_lock_of_the_tree(marketplace: Path) -> None:
    lock = table(json.loads((marketplace / "xchg-lock.json").read_bytes()))
    assert (lock["type"], lock["host"]) == ("XCHG_LOCK", "copilot")


def test_xchg_writes_both_hooks_for_copilot(marketplace: Path) -> None:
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
                }
            ],
        },
    }


def test_projected_hooks_run_from_the_bundle(marketplace: Path, tmp_path: Path) -> None:
    if shutil.which("uv") is None:
        pytest.skip("uv unavailable")
    bundle = marketplace / "software-engineering"
    assert json.loads((bundle / "plugin.json").read_bytes())["hooks"] == "./hooks.json"
    events = table(table(json.loads((bundle / "hooks.json").read_bytes()))["hooks"])
    environment = {
        **os.environ,
        "PLUGIN_ROOT": str(bundle),
        "HOME": str(tmp_path),
        "SLOPSENTRAL_USER_INSTRUCTIONS": str(tmp_path / "absent.md"),
    }

    def run(event: str, payload: dict[str, object]) -> dict[str, object]:
        hooks = tables(events[event])
        assert len(hooks) == 1, hooks
        common = {
            "hook_event_name": event,
            "session_id": "s",
            "timestamp": "2026-12-31T00:00:00.000Z",
            "cwd": str(tmp_path),
        }
        stdout = subprocess.run(
            ["bash", "-c", str(hooks[0]["bash"])],
            input=json.dumps({**common, **payload}),
            capture_output=True,
            text=True,
            env=environment,
            check=True,
        ).stdout
        return table(json.loads(stdout)) if stdout.strip() else {}

    policy = "\n\n".join(
        (bundle / "instructions" / f"{name}.md").read_text().strip()
        for name in ("agent-conduct", "type-driven-design")
    )
    # Copilot reads only a top-level `additionalContext` for this event.
    for source in ("startup", "resume", "new"):
        assert run("SessionStart", {"source": source}) == {"additionalContext": policy}, source
    _ = subprocess.run(("git", "init", "-q", str(tmp_path)), check=True)
    _ = (tmp_path / ".gitattributes").write_text(
        "/install.sh linguist-generated generator=installer\n"
    )

    def edit(name: str) -> dict[str, object]:
        return {"tool_name": "Edit", "tool_input": {"file_path": str(tmp_path / name)}}

    # Copilot reads the nested denial only when the event name has the spelling `PreToolUse`.
    assert sorted(events) == ["PreToolUse", "SessionStart"]
    denial = table(run("PreToolUse", edit("install.sh"))["hookSpecificOutput"])
    assert denial["permissionDecision"] == "deny"
    assert str(denial["permissionDecisionReason"]).strip()
    assert run("PreToolUse", edit("authored.sh")) == {}
