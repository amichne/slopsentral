"""Exercise Claude's native plugin layout, discovery, and instruction hook."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import cast

import pytest
import yaml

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
            raw = authored.read_text()
            _, header, body = raw.split("---\n", 2)
            fields: dict[str, str] = yaml.safe_load(header)
            if "delegation" not in fields:
                assert (bundle / "agents" / authored.name).read_bytes() == authored.read_bytes()
                continue
            profile = bundle / "agents" / (agent["name"] + ".md")
            _, actual, instructions = profile.read_text().split("---\n", 2)
            tools = "Read, Grep, Glob"
            if agent["name"] == "slice-owner":
                tools += ", Edit, Write, Bash"
            assert yaml.safe_load(actual) == {
                "name": agent["name"],
                "description": fields["description"],
                "tools": tools,
            }
            assert instructions.strip() == body.strip()
        assert list(bundle.glob("skills/*/SKILL.md"))
        assert not list(bundle.glob("agents/*.toml"))
    registered = {
        p.parent.parent.name: json.loads(p.read_bytes())["hooks"]
        for p in marketplace.glob("plugins/*/hooks/hooks.json")
    }
    assert sorted(registered) == ["software-engineering"]
    events = registered["software-engineering"]
    assert sorted(events) == ["PreToolUse", "SessionStart"]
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


def test_every_projected_skill_keeps_its_facts(marketplace: Path) -> None:
    projected = sorted(marketplace.glob("plugins/*/skills/*"))
    assert {skill.parents[1].name for skill in projected} == {
        plugin.parent.name for plugin in (ROOT / "source/plugins").glob("*/plugin.json")
    }
    drifted = [
        str(skill.relative_to(marketplace))
        for skill in projected
        if not (skill / "skill.json").is_file()
        or (skill / "skill.json").read_bytes()
        != (ROOT / "source/skills" / skill.name / "skill.json").read_bytes()
    ]
    assert drifted == []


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

    def run(event: str, payload: dict[str, object]) -> dict[str, object]:
        # The host runs the group whose matcher names the tool; groups have no meaningful order.
        tool = payload.get("tool_name")
        groups = (
            [g for g in events[event] if str(tool) in str(g.get("matcher", "")).split("|")]
            if tool is not None
            else events[event][:1]
        )
        assert len(groups) == 1, groups
        command = groups[0]["hooks"][0]["command"]
        result = subprocess.run(
            ["sh", "-c", command],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        return json.loads(result.stdout) if result.stdout.strip() else {}

    start = run(
        "SessionStart", {"hook_event_name": "SessionStart", "source": "startup", "session_id": "s"}
    )
    context = cast("dict[str, object]", start["hookSpecificOutput"])
    assert str(context["additionalContext"]).startswith("# Agent Conduct")
    # Shell commands run unguarded: no PreToolUse group matches Bash.
    assert not [g for g in events["PreToolUse"] if "Bash" in str(g.get("matcher", "")).split("|")]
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
    assert "deny" in json.dumps(run("PreToolUse", edit))


@pytest.mark.parametrize("ref", ["", "#harness/claude"], ids=["default-branch", "harness-branch"])
def test_native_install(marketplace: Path, tmp_path: Path, ref: str) -> None:
    cli = shutil.which("claude")
    if cli is None:
        pytest.skip("Claude Code CLI unavailable")
    claude: str = cli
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

    _ = execute(tmp_path, "git", "init", "-q", "--bare", "-b", "main", str(remote))
    _ = execute(tmp_path, "git", "init", "-q", "-b", "main", str(repo))
    # The default branch holds only the catalog, whose entries fetch bundles from harness/claude.
    catalog = repo / ".claude-plugin/marketplace.json"
    catalog.parent.mkdir()
    _ = shutil.copyfile(ROOT / ".claude-plugin/marketplace.json", catalog)
    _ = execute(repo, "git", "add", "--", ".claude-plugin/marketplace.json")
    _ = execute(
        repo,
        "git",
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.org",
        "commit",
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
        return execute(tmp_path, claude, "plugin", *args)

    _ = run("validate", str(marketplace), "--strict")
    _ = run("validate", str(catalog), "--strict")
    _ = run("marketplace", "add", release_url + ref)
    expected: set[str] = set()
    for bundle in sorted((marketplace / "plugins").iterdir()):
        _ = run("validate", str(bundle), "--strict")
        plugin = bundle.name + "@slopsentral"
        _ = run("install", plugin)
        expected.add(plugin)
    installed = json.loads(run("list", "--json"))
    active = {p["id"] for p in installed if p["enabled"] and p["id"].endswith("@slopsentral")}
    assert active == expected
