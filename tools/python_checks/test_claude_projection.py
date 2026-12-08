"""Exercise Claude's native plugin layout, discovery, and instruction hook."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import cast

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def marketplace(tmp_path_factory: pytest.TempPathFactory) -> Path:
    supplied = os.environ.get("SLOPSENTRAL_CLAUDE_PROJECTION")
    if supplied:
        return Path(supplied)
    out = tmp_path_factory.mktemp("claude projection") / "marketplace"
    _ = subprocess.run(
        [
            "python3",
            "tools/xchg_project.py",
            "--source",
            ".",
            "--harness",
            "claude",
            "--out",
            str(out),
        ],
        cwd=ROOT,
        check=True,
    )
    return out


def test_catalog_and_instruction_delivery(marketplace: Path) -> None:
    catalog = json.loads((marketplace / ".claude-plugin/marketplace.json").read_bytes())
    source = json.loads((ROOT / "source/adaptable.marketplace.json").read_bytes())
    assert [p["name"] for p in catalog["plugins"]] == [p["name"] for p in source["plugins"]]
    for entry in catalog["plugins"]:
        bundle = marketplace / entry["source"]
        name = entry["name"]
        original = json.loads((ROOT / "source/plugins" / name / "plugin.json").read_bytes())
        manifest = json.loads((bundle / ".claude-plugin/plugin.json").read_bytes())
        assert entry["source"] == "./plugins/" + name
        assert manifest["version"] == original["version"]
        assert manifest["name"] == name
        for agent in original["agents"]:
            authored = ROOT / "source" / agent["path"]
            assert (bundle / "agents" / authored.name).read_bytes() == authored.read_bytes()
        assert list(bundle.glob("skills/*/SKILL.md"))
        assert not list(bundle.glob("agents/*.toml"))
    registered = {
        p.parent.parent.name: json.loads(p.read_bytes())["hooks"]
        for p in marketplace.glob("plugins/*/hooks/hooks.json")
    }
    assert sorted(registered) == ["software-engineering"]
    events = registered["software-engineering"]
    assert sorted(events) == ["PreToolUse", "SessionStart", "UserPromptSubmit"]
    bundle = marketplace / "plugins/software-engineering"
    for groups in events.values():
        for command in (c["command"] for g in groups for c in g["hooks"]):
            assert command.startswith(
                'PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT}" uv run --locked --script'
            )
            script = command.split('"${CLAUDE_PLUGIN_ROOT}/', 1)[1].split('"', 1)[0]
            assert (bundle / script).is_file(), script
            assert (bundle / (script + ".lock")).is_file(), script
    assert sorted(p.name for p in bundle.glob("instructions/*.md")) == [
        "agent-conduct.md",
        "type-driven-design.md",
    ]
    assert not list(marketplace.glob("plugins/*/instructions/context.json"))


def test_projected_hooks_run_from_the_bundle(marketplace: Path, tmp_path: Path) -> None:
    bundle = marketplace / "plugins/software-engineering"
    if shutil.which("uv") is None:
        pytest.skip("uv unavailable")
    env = {
        **os.environ,
        "CLAUDE_PLUGIN_ROOT": str(bundle),
        "HOME": str(tmp_path),
        "SLOPSENTRAL_USER_INSTRUCTIONS": str(tmp_path / "absent.md"),
    }
    events = json.loads((bundle / "hooks/hooks.json").read_bytes())["hooks"]

    def run(event: str, script: str, payload: dict[str, object]) -> dict[str, object]:
        # The host runs every group whose matcher names the tool; groups have no meaningful order.
        tool = payload.get("tool_name")
        commands = [
            c["command"]
            for g in events[event]
            if tool is None or str(tool) in str(g.get("matcher", "")).split("|")
            for c in g["hooks"]
            if f"/hooks/{script}" in c["command"]
        ]
        assert len(commands) == 1, commands
        command = commands[0]
        result = subprocess.run(
            ["sh", "-c", command],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        return json.loads(result.stdout) if result.stdout.strip() else {}

    session: dict[str, object] = {
        "hook_event_name": "SessionStart",
        "source": "startup",
        "session_id": "s",
    }
    start = run("SessionStart", "inject-instruction-context.py", session)
    context = cast("dict[str, object]", start["hookSpecificOutput"])
    assert str(context["additionalContext"]).startswith("# Agent Conduct")
    # The edit guard leaves shell commands alone; only the work loop watches Bash.
    bash = [g for g in events["PreToolUse"] if "Bash" in str(g.get("matcher", "")).split("|")]
    assert ["work-loop.py" in json.dumps(g) for g in bash] == [True]
    _ = subprocess.run(("git", "init", "-q", str(tmp_path)), check=True)
    _ = (tmp_path / ".gitattributes").write_text(
        "/install.sh linguist-generated generator=installer\n"
    )
    output = tmp_path / "install.sh"
    edit: dict[str, object] = {
        "tool_name": "Edit",
        "tool_input": {"file_path": str(output)},
        "cwd": str(tmp_path),
    }
    assert "deny" in json.dumps(run("PreToolUse", "generated-edit-guard.py", edit))
    env["CLAUDE_PLUGIN_DATA"] = str(tmp_path / "data")
    commit: dict[str, object] = {
        "hook_event_name": "PreToolUse",
        "session_id": "s",
        "tool_name": "Bash",
        "tool_input": {"command": "git commit -m change"},
        "cwd": str(tmp_path),
    }
    gated = cast("dict[str, str]", run("PreToolUse", "work-loop.py", commit)["hookSpecificOutput"])
    assert gated["permissionDecision"] == "deny"
    assert "`git-change-flow`" in gated["permissionDecisionReason"]
    entered = cast(
        "dict[str, str]", run("PreToolUse", "work-loop.py", commit)["hookSpecificOutput"]
    )
    assert "Now Deliver" in entered["additionalContext"]


def test_native_install(marketplace: Path, tmp_path: Path) -> None:
    cli = shutil.which("claude")
    if cli is None:
        pytest.skip("Claude Code CLI unavailable")
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "CLAUDE_CONFIG_DIR": str(tmp_path / "claude"),
        "GIT_CONFIG_GLOBAL": str(tmp_path / ".gitconfig"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_ALLOW_PROTOCOL": "file",
        "GIT_TERMINAL_PROMPT": "0",
    }
    remote = tmp_path / "origin.git"
    repo = tmp_path / "source"
    release_url = "https://github.com/amichne/slopsentral.git"

    def execute(cwd: Path, *args: str) -> str:
        return subprocess.run(
            args, cwd=cwd, env=env, check=True, text=True, capture_output=True
        ).stdout.strip()

    _ = execute(tmp_path, "git", "init", "-q", "--bare", str(remote))
    _ = execute(tmp_path, "git", "init", "-q", "-b", "main", str(repo))
    _ = execute(
        repo,
        "git",
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.org",
        "commit",
        "--allow-empty",
        "-qm",
        "source",
    )
    _ = execute(repo, "git", "remote", "add", "origin", str(remote))
    _ = execute(repo, "git", "push", "-q", "origin", "main")
    revision = execute(repo, "git", "rev-parse", "HEAD")
    _ = execute(
        repo,
        "python3",
        str(ROOT / "tools/publish.py"),
        "harness",
        str(marketplace),
        "harness/claude",
        "main",
        revision,
    )
    assert (
        execute(
            remote,
            "git",
            "log",
            "-1",
            "--format=%(trailers:key=Source-Commit,valueonly)",
            "harness/claude",
        )
        == revision
    )
    _ = execute(repo, "git", "config", "--global", f"url.{remote.as_uri()}.insteadOf", release_url)

    def run(*args: str) -> str:
        return execute(tmp_path, cli, "plugin", *args)

    _ = run("validate", str(marketplace), "--strict")
    _ = run("marketplace", "add", release_url + "#harness/claude")
    expected: set[str] = set()
    for bundle in sorted((marketplace / "plugins").iterdir()):
        _ = run("validate", str(bundle), "--strict")
        plugin = bundle.name + "@slopsentral"
        _ = run("install", plugin)
        expected.add(plugin)
    installed = json.loads(run("list", "--json"))
    active = {p["id"] for p in installed if p["enabled"] and p["id"].endswith("@slopsentral")}
    assert active == expected
