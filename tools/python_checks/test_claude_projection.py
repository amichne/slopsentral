"""Exercise Claude's native plugin layout, discovery, and instruction hook."""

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
PRELOADS = {
    "delivery-steward": ["pull-request-lifecycle", "github-ci-operations"],
    "impact-scout": ["semantic-ratchet"],
    "proof-reviewer": ["tdd", "type-driven-design"],
    "slice-owner": ["tdd", "type-driven-design"],
}
WRITERS = {"delivery-steward", "slice-owner"}
# The preloaded skills permit each of these actions, so the steward's own text must limit or report it.
STEWARD_LIMITS = {
    "target": "compare the repository, the branch and the base of the pull request with the brief",
    "refspec": "Push only the assigned commit to the assigned branch, with an explicit refspec",
    "protected branches": "Never push to the default branch or to the base branch",
    "edits": "Do not edit or commit any file",
    "job re-run": "Re-run each failed job at most once",
    "workflow re-run": "Never re-run a whole workflow unless the brief names it",
    "dispatch": "Unless the brief names the dispatch, return the list of skipped jobs",
    "worktree state": "`worktree clean: yes/no`",
}
RUN = 'uv run --locked --script "$CLAUDE_PLUGIN_ROOT/hooks/'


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


@pytest.mark.parametrize("limit", STEWARD_LIMITS)
def test_delivery_steward_states_each_limit(marketplace: Path, limit: str) -> None:
    authored = ROOT / "source/agents/delivery-steward.agent.md"
    projected = marketplace / "plugins/software-engineering/agents/delivery-steward.md"
    for profile in (authored, projected):
        _, _, body = profile.read_text().split("---\n", 2)
        assert STEWARD_LIMITS[limit] in body, f"{profile.name} does not state the {limit} limit"


def test_catalog_and_instruction_delivery(marketplace: Path) -> None:
    catalog = json.loads((marketplace / ".claude-plugin/marketplace.json").read_bytes())
    source = json.loads((ROOT / "source/adaptable.marketplace.json").read_bytes())
    assert [p["name"] for p in catalog["plugins"]] == [p["name"] for p in source["plugins"]]
    delegated: set[str] = set()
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
            delegated.add(agent["name"])
            profile = bundle / "agents" / (agent["name"] + ".md")
            _, actual, instructions = profile.read_text().split("---\n", 2)
            tools = "Read, Grep, Glob"
            if agent["name"] in WRITERS:
                tools += ", Edit, Write, Bash"
            assert yaml.safe_load(actual) == {
                "name": agent["name"],
                "description": fields["description"],
                "tools": tools,
                "skills": PRELOADS[agent["name"]],
            }
            assert instructions.strip() == body.strip()
        assert list(bundle.glob("skills/*/SKILL.md"))
        assert not list(bundle.glob("agents/*.toml"))
    assert delegated == PRELOADS.keys()
    bundle = marketplace / "plugins/software-engineering"
    assert sorted(p.name for p in bundle.glob("instructions/*.md")) == [
        "agent-conduct.md",
        "type-driven-design.md",
    ]
    assert not list(marketplace.glob("plugins/*/instructions/context.json"))


@pytest.mark.parametrize("agent", PRELOADS)
def test_xchg_writes_the_header_of_each_agent_with_a_role(marketplace: Path, agent: str) -> None:
    """The file has the tools of the role, the preloaded skills, and the authored body."""
    _, header, body = (ROOT / f"source/agents/{agent}.agent.md").read_text().split("---\n", 2)
    description = json.dumps(table(yaml.safe_load(header))["description"], ensure_ascii=False)
    tools = "Read, Grep, Glob" + (", Edit, Write, Bash" if agent in WRITERS else "")
    skills = "".join(f"  - {skill}\n" for skill in PRELOADS[agent])
    profile = marketplace / f"plugins/software-engineering/agents/{agent}.md"
    assert profile.read_text() == (
        f"---\nname: {agent}\ndescription: {description}\ntools: {tools}\nskills:\n{skills}---\n"
        + body.lstrip("\n")
    )


def test_xchg_writes_every_hook_for_claude(marketplace: Path) -> None:
    files = sorted(marketplace.glob("plugins/*/hooks/hooks.json"))
    bundle = marketplace / "plugins/software-engineering"
    assert files == [bundle / "hooks/hooks.json"]
    context: dict[str, object] = {
        "type": "command",
        "command": RUN + 'inject-instruction-context.py" --instruction agent-conduct '
        "--instruction type-driven-design --user-instructions",
        "timeout": 10,
        "statusMessage": "Loading agent-conduct policy",
    }
    guard: dict[str, object] = {
        "type": "command",
        "command": RUN + 'generated-edit-guard.py"',
        "timeout": 10,
        "statusMessage": "Checking for edits to generated files",
    }

    def route(status: str) -> dict[str, object]:
        command = RUN + 'skill-route.py"'
        return {"type": "command", "command": command, "timeout": 10, "statusMessage": status}

    text = files[0].read_text()
    assert json.loads(text) == {
        "hooks": {
            "SessionStart": [
                {"matcher": "startup|resume|clear|compact|fork", "hooks": [context]},
            ],
            "PreToolUse": [
                {"matcher": "Edit|Write|NotebookEdit", "hooks": [guard]},
                {
                    "matcher": "Edit|Write|NotebookEdit",
                    "hooks": [route("Checking which skill governs the edit")],
                },
                {"matcher": "Bash", "hooks": [route("Checking which skill governs the command")]},
            ],
        }
    }
    scripts = re.findall(r"\$CLAUDE_PLUGIN_ROOT/([\w./-]+)", text)
    assert scripts == [
        "hooks/inject-instruction-context.py",
        "hooks/generated-edit-guard.py",
        "hooks/skill-route.py",
        "hooks/skill-route.py",
    ]
    for script in scripts:
        assert (bundle / script).is_file(), script
        assert (bundle / (script + ".lock")).is_file(), script


def test_claude_never_loads_the_reference_copies_of_hooks(marketplace: Path) -> None:
    """A copy that something names would run its hook twice, or with the matcher of Codex."""
    copies = sorted(marketplace.glob("plugins/*/hooks/*.hooks.json"))
    assert [copy.name for copy in copies] == [
        "agent-conduct-context.hooks.json",
        "generated-edit-guard.hooks.json",
        "skill-route.hooks.json",
    ]
    catalog = marketplace / ".claude-plugin/marketplace.json"
    manifests = sorted(marketplace.glob("plugins/*/.claude-plugin/plugin.json"))
    registrations = sorted(marketplace.glob("plugins/*/hooks/hooks.json"))
    assert manifests
    assert registrations
    # Without a `hooks` field, Claude reads only `hooks/hooks.json`.
    entries = tables(table(json.loads(catalog.read_bytes()))["plugins"])
    declared = [*entries, *(table(json.loads(path.read_bytes())) for path in manifests)]
    assert [fields["name"] for fields in declared if "hooks" in fields] == []
    named = [
        (path.name, copy.name)
        for path in (catalog, *manifests, *registrations)
        for copy in copies
        if copy.name in path.read_text()
    ]
    assert named == []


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
    (temporary := tmp_path / "temporary").mkdir()
    env = {
        **os.environ,
        "CLAUDE_PLUGIN_ROOT": str(bundle),
        "TMPDIR": str(temporary),
        "XDG_RUNTIME_DIR": "",
        "HOME": str(tmp_path),
        "SLOPSENTRAL_USER_INSTRUCTIONS": str(tmp_path / "absent.md"),
    }
    events = json.loads((bundle / "hooks/hooks.json").read_bytes())["hooks"]

    def run(event: str, payload: dict[str, object]) -> dict[str, dict[str, object]]:
        """The answer of each script whose group matches, by the name of the script."""
        tool = payload.get("tool_name")
        groups = (
            [g for g in events[event] if str(tool) in str(g.get("matcher", "")).split("|")]
            if tool is not None
            else events[event]
        )
        answers: dict[str, dict[str, object]] = {}
        for command in [str(hook["command"]) for group in groups for hook in group["hooks"]]:
            script = re.search(r"/hooks/([\w.-]+)", command)
            assert script is not None
            assert script[1] not in answers
            stdout = subprocess.run(
                ["sh", "-c", command],
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                env=env,
                check=True,
            ).stdout
            answers[script[1]] = table(json.loads(stdout)) if stdout.strip() else {}
        return answers

    def reason(answer: dict[str, object]) -> str:
        output = table(answer["hookSpecificOutput"])
        assert output["permissionDecision"] == "deny"
        return str(output["permissionDecisionReason"])

    start = run(
        "SessionStart",
        {
            "session_id": "s",
            "transcript_path": str(tmp_path / "s.jsonl"),
            "cwd": str(tmp_path),
            "hook_event_name": "SessionStart",
            "source": "startup",
        },
    )
    assert start.keys() == {"inject-instruction-context.py"}
    context = table(start["inject-instruction-context.py"]["hookSpecificOutput"])
    assert str(context["additionalContext"]).startswith("# Agent Conduct")
    _ = subprocess.run(("git", "init", "-q", str(tmp_path)), check=True)
    _ = (tmp_path / ".gitattributes").write_text(
        "/install.sh linguist-generated generator=installer\n"
    )

    def call(tool: str, **arguments: str) -> dict[str, object]:
        common = {"session_id": "s", "cwd": str(tmp_path), "hook_event_name": "PreToolUse"}
        return {**common, "tool_name": tool, "tool_input": arguments}

    silent: dict[str, object] = {}
    answers = run("PreToolUse", call("Edit", file_path=str(tmp_path / "install.sh")))
    assert answers.keys() == {"generated-edit-guard.py", "skill-route.py"}
    assert "generator=installer" in reason(answers["generated-edit-guard.py"])
    assert answers["skill-route.py"] == silent
    both_silent = {"generated-edit-guard.py": silent, "skill-route.py": silent}
    assert run("PreToolUse", call("Edit", file_path=str(tmp_path / "authored.sh"))) == both_silent
    governed = call("Edit", file_path=str(tmp_path / "tools/report.py"))
    answers = run("PreToolUse", governed)
    assert answers["generated-edit-guard.py"] == silent
    assert (
        "/software-engineering:portable-scripts, /software-engineering:type-driven-design."
        in reason(answers["skill-route.py"])
    )
    assert run("PreToolUse", governed) == both_silent
    # Of the two hooks, only the skill route starts before a shell command.
    assert run("PreToolUse", call("Bash", command="ls")) == {"skill-route.py": silent}
    push = call("Bash", command="git push -u origin topic")
    answers = run("PreToolUse", push)
    assert answers.keys() == {"skill-route.py"}
    assert "/software-engineering:pull-request-lifecycle." in reason(answers["skill-route.py"])
    assert run("PreToolUse", push) == {"skill-route.py": silent}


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
    _ = shutil.copytree(ROOT / ".claude-plugin", catalog.parent)
    _ = execute(repo, "git", "add", "--", ".claude-plugin")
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
