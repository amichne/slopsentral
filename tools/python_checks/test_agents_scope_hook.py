from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "source/hooks/agents-md-scope.py"


def test_optional_hooks_have_no_default_checkout_registration() -> None:
    plugin = json.loads((ROOT / "source/plugins/software-engineering/plugin.json").read_text())
    assert "agents-md-scope" in {hook["name"] for hook in plugin["hooks"]}
    config = ROOT / ".codex/hooks.json"
    if config.exists():
        local = json.loads(config.read_text())
        commands = [
            item.get("command", "")
            for groups in local["hooks"].values()
            for group in groups
            for item in group["hooks"]
        ]
        optional = ("agents-md-scope.py", "code-knowledge-drift.py", "knowledge-overlay.py")
        assert all(script not in command for command in commands for script in optional)


def git(root: Path, *args: str) -> None:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
    assert result.returncode == 0, result.stderr


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    repo = tmp_path / "repo with spaces;literal"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "fixture@example.com")
    git(repo, "config", "user.name", "Fixture")
    _ = (repo / "AGENTS.md").write_text("# Repository\nUse the root command.\n")
    (repo / "module").mkdir()
    _ = (repo / "module/main.py").write_text("original\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "fixture")
    return repo


def invoke(
    repo: Path,
    event: str = "PostToolUse",
    *,
    session: str = "session-a",
    arguments: tuple[str, ...] = (),
    raw: str | None = None,
) -> dict[str, object]:
    payload = {
        "hook_event_name": event,
        "session_id": session,
        "cwd": str(repo),
        "turn_id": "turn-a",
        "tool_name": "Bash",
        "tool_input": {},
        "tool_response": {"exit_code": 1},
        "stop_hook_active": False,
    }
    environment = {
        **os.environ,
        "CODEX_HOME": str(repo.parent / "codex"),
        "PLUGIN_DATA": str(repo.parent / "data"),
    }
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *arguments],
        input=json.dumps(payload) if raw is None else raw,
        text=True,
        cwd=repo.parent,
        env=environment,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def review(repo: Path, session: str = "session-a") -> dict[str, object]:
    return invoke(
        repo,
        arguments=(
            "review",
            "--cwd",
            str(repo),
            "--session-id",
            session,
            "--note",
            "The root instructions still describe this source.",
        ),
    )


def test_emitted_private_runtime_review_runs_without_uv(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = workspace.parent / "private home"
    home.mkdir()
    tools = workspace.parent / "only git"
    tools.mkdir()
    (tools / "git").symlink_to("/usr/bin/git")
    scope = home / "pi agent"
    scope.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", str(tools))
    monkeypatch.setenv("SLOPSENTRAL_SCOPE_HOME", str(scope))
    monkeypatch.setenv("SLOPSENTRAL_PYTHON", sys.executable)
    assert invoke(workspace, "UserPromptSubmit") == {}
    _ = (workspace / "module/main.py").write_text("changed source\n")
    stopped = invoke(workspace, "Stop")
    inventory = str(stopped["reason"]).split("Full path inventory:\n", 1)[1].splitlines()[0]
    inspected = subprocess.run(
        ["/bin/sh", "-c", inventory],
        cwd=workspace.parent,
        env={"HOME": str(home), "PATH": str(tools)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert inspected.returncode == 0, inspected.stderr
    status = json.loads(inspected.stdout)
    command = status["reviewCommand"]
    assert isinstance(command, str)
    completed = subprocess.run(
        [
            "/bin/sh",
            "-c",
            command.replace(
                "REPLACE WITH SOURCE-BACKED REVIEW RESULT",
                "The root instructions still describe this source.",
            ),
        ],
        cwd=workspace.parent,
        env={"HOME": str(home), "PATH": str(tools)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["type"] == "REVIEW_RECORDED"
    assert invoke(workspace, "Stop") == {}


def test_preexisting_dirt_and_read_only_tools_do_not_need_edits(workspace: Path) -> None:
    _ = (workspace / "module/main.py").write_text("preexisting\n")
    assert invoke(workspace, "UserPromptSubmit") == {}
    assert invoke(workspace) == {}
    assert invoke(workspace, "Stop") == {}


def test_committing_unchanged_preexisting_edits_does_not_create_review(workspace: Path) -> None:
    _ = (workspace / "module/main.py").write_text("preexisting\n")
    assert invoke(workspace, "UserPromptSubmit") == {}
    git(workspace, "add", ".")
    git(workspace, "commit", "-qm", "retain preexisting bytes")
    assert invoke(workspace, "Stop") == {}


def test_source_changes_gate_completion_and_no_change_review_is_valid(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    _ = (workspace / "module/main.py").write_text("new source\n")
    output = invoke(workspace)
    assert "module/main.py" in json.dumps(output)
    stopped = invoke(workspace, "Stop")
    assert stopped["decision"] == "block"
    assert "AGENTS.md" in str(stopped["reason"])
    assert not (workspace / "module/AGENTS.md").exists()
    assert review(workspace)["type"] == "REVIEW_RECORDED"
    assert invoke(workspace, "Stop") == {}
    _ = (workspace / "module/main.py").write_text("later source\n")
    assert invoke(workspace, "Stop")["decision"] == "block"


def test_instruction_changes_refresh_once_without_blanket_descendant_review(
    workspace: Path,
) -> None:
    _ = (workspace / "module/AGENTS.md").write_text("# Local\nUse the module command.\n")
    git(workspace, "add", ".")
    git(workspace, "commit", "-qm", "child guidance")
    assert invoke(workspace, "UserPromptSubmit") == {}
    _ = (workspace / "AGENTS.md").write_text("# Repository\nUse the new root command.\n")
    output = json.dumps(invoke(workspace))
    assert "Use the new root command." in output
    assert "module/AGENTS.md" not in output
    assert "Review descendants" not in output
    assert invoke(workspace) == {}
    stopped = invoke(workspace, "Stop")
    assert stopped["decision"] == "block"
    assert "Use the new root command." not in str(stopped["reason"])


def test_new_scope_and_deleted_instruction_need_review(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    _ = (workspace / "module/pyproject.toml").write_text('[project]\nname = "module"\n')
    output = json.dumps(invoke(workspace))
    assert "module/pyproject.toml" in output
    assert "module/AGENTS.md" not in output
    _ = (workspace / "module/AGENTS.md").write_text("# Module\nUse the module test command.\n")
    assert review(workspace)["type"] == "REVIEW_RECORDED"
    assert invoke(workspace, "Stop") == {}
    (workspace / "module/AGENTS.md").unlink()
    assert "module/AGENTS.md" in json.dumps(invoke(workspace))
    assert invoke(workspace, "Stop")["decision"] == "block"


def test_committed_edits_and_sessions_remain_distinct(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    _ = (workspace / "module/main.py").write_text("committed source\n")
    git(workspace, "add", ".")
    git(workspace, "commit", "-qm", "source change")
    assert invoke(workspace, "Stop")["decision"] == "block"
    assert invoke(workspace, "UserPromptSubmit", session="session-b") == {}
    assert invoke(workspace, "Stop", session="session-b") == {}
    assert invoke(workspace, "Stop")["decision"] == "block"


def test_generated_files_do_not_request_authored_instruction_edits(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    generated = workspace / ".agents/plugins/generated"
    generated.mkdir(parents=True)
    _ = (generated / "AGENTS.md").write_text("generated\n")
    assert invoke(workspace) == {}
    assert invoke(workspace, "Stop") == {}


@pytest.mark.parametrize("raw", ["not-json", "[]", "{}"])
def test_malformed_events_reject_without_repository_writes(workspace: Path, raw: str) -> None:
    output = invoke(workspace, raw=raw)
    assert "INVALID_EVENT" in json.dumps(output)
    assert not (workspace / ".agent-turn").exists()


def test_symlinked_instructions_cannot_deliver_outside_content(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    secret = workspace.parent / "private.md"
    _ = secret.write_text("private-source-payload")
    (workspace / "module/AGENTS.md").symlink_to(secret)
    output = json.dumps(invoke(workspace))
    assert "UNSAFE_INSTRUCTION" in output
    assert "private-source-payload" not in output


def test_linked_ancestor_instructions_refresh_their_target(workspace: Path) -> None:
    checkout = workspace.parent / "dotfiles"
    checkout.mkdir()
    _ = (checkout / "AGENTS.md").write_text("Home guidance.\n")
    (workspace.parent / "AGENTS.md").symlink_to(checkout / "AGENTS.md")
    assert invoke(workspace, "UserPromptSubmit") == {}
    _ = (checkout / "AGENTS.md").write_text("Revised home guidance.\n")
    output = json.dumps(invoke(workspace, "UserPromptSubmit"))
    assert "UNSAFE_INSTRUCTION" not in output
    assert "Revised home guidance." in output


def test_linked_ancestor_instructions_cannot_deliver_other_files(workspace: Path) -> None:
    secret = workspace.parent / "private.md"
    _ = secret.write_text("private-source-payload")
    (workspace.parent / "AGENTS.md").symlink_to(secret)
    output = json.dumps(invoke(workspace, "UserPromptSubmit"))
    assert "UNSAFE_INSTRUCTION" in output
    assert "private-source-payload" not in output


def test_absent_start_never_reports_silent_success(workspace: Path) -> None:
    output = invoke(workspace, "Stop")
    assert "BASELINE_CREATED" in json.dumps(output)
    assert "unproved" in json.dumps(output)


def test_rename_tracks_both_owners_and_repeated_stop_keeps_the_gate(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    (workspace / "other").mkdir()
    git(workspace, "mv", "module/main.py", "other/main.py")
    output = json.dumps(invoke(workspace))
    assert "module/main.py" in output
    assert "other/main.py" in output
    first = invoke(workspace, "Stop")
    assert first["decision"] == "block"
    assert invoke(workspace, "Stop") == first


def test_no_change_receipt_needs_a_real_note(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    _ = (workspace / "module/main.py").write_text("changed\n")
    result = invoke(
        workspace,
        arguments=("review", "--cwd", str(workspace), "--session-id", "session-a", "--note", " "),
    )
    assert "MISSING_REVIEW" in json.dumps(result)
    assert invoke(workspace, "Stop")["decision"] == "block"


def test_corrupt_state_cannot_silently_release_the_stop_gate(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    state = next((workspace.parent / "codex/state/agents-md-scope").glob("*.json"))
    _ = state.write_text('{"version":1}')
    output = invoke(workspace, "Stop")
    assert output["decision"] == "block"
    assert "INVALID_STATE" in str(output["reason"])


def test_changes_between_user_prompts_keep_the_review_obligation(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    _ = (workspace / "module/main.py").write_text("external editor change\n")
    assert "module/main.py" in json.dumps(invoke(workspace, "UserPromptSubmit"))
    assert invoke(workspace, "Stop")["decision"] == "block"


def test_global_install_preserves_other_hooks_and_uses_immutable_code(tmp_path: Path) -> None:
    codex_home = tmp_path / "home with spaces"
    codex_home.mkdir()
    _ = (codex_home / "config.toml").write_text("[features]\nhooks = true\n")
    other = {"matcher": "Bash", "hooks": [{"type": "command", "command": "existing-hook"}]}
    original = json.dumps(
        {
            "hooks": {
                "Stop": [other],
                "PostToolUse": [
                    other,
                    {"hooks": [{"type": "command", "command": "old/agents-md-scope.py"}]},
                ],
            }
        }
    )
    _ = (codex_home / "hooks.json").write_text(original)
    command = [
        sys.executable,
        str(ROOT / "tools/install_agents_hook.py"),
        "--codex-home",
        str(codex_home),
    ]
    for expected_change in (True, False):
        result = subprocess.run(command, text=True, capture_output=True, check=False)
        assert result.returncode == 0, result.stderr
        output = json.loads(result.stdout)
        assert output["changed"] is expected_change
        assert Path(output["runtime"]).read_bytes() == SCRIPT.read_bytes()
        assert (
            Path(output["runtime"] + ".lock").read_bytes()
            == Path(str(SCRIPT) + ".lock").read_bytes()
        )
    installed = json.loads((codex_home / "hooks.json").read_text())
    assert installed["hooks"]["PostToolUse"] == [other]
    assert installed["hooks"]["Stop"][0] == other
    assert len(installed["hooks"]["Stop"]) == 2
    backup = next(codex_home.glob("hooks.json.before-agents-md-scope-*"))
    assert backup.read_text() == original


def test_disabled_host_install_does_not_change_configuration(tmp_path: Path) -> None:
    _ = (tmp_path / "config.toml").write_text("[features]\nhooks = false\n")
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools/install_agents_hook.py"), "--codex-home", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "HOOKS_DISABLED" in result.stdout
    assert not (tmp_path / "hooks.json").exists()


def test_first_commit_in_an_unborn_repository_keeps_source_changes(tmp_path: Path) -> None:
    repo = tmp_path / "unborn"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "fixture@example.com")
    git(repo, "config", "user.name", "Fixture")
    _ = (repo / "main.py").write_text("baseline\n")
    assert invoke(repo, "UserPromptSubmit") == {}
    _ = (repo / "main.py").write_text("changed before first commit\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "first commit")
    output = invoke(repo, "Stop")
    assert output["decision"] == "block"
    assert "AGENTS.md" in str(output["reason"])


def test_native_host_scope_uses_its_own_instructions_and_review_store(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = workspace.parent / "pi agent"
    home.mkdir()
    _ = (home / "AGENTS.md").write_text("Pi global policy.\n")
    monkeypatch.setenv("SLOPSENTRAL_SCOPE_HOME", str(home))
    assert invoke(workspace, "UserPromptSubmit") == {}
    assert list((home / "state/agents-md-scope").glob("*.json"))
    assert not (workspace.parent / "codex/state").exists()
    _ = (workspace / "module/main.py").write_text("changed source\n")
    _ = (home / "AGENTS.md").write_text("Revised Pi global policy.\n")
    stopped = invoke(workspace, "Stop")
    assert stopped["decision"] == "block"
    assert str(home / "AGENTS.md") in str(stopped["reason"])
    assert "SLOPSENTRAL_SCOPE_HOME=" in str(stopped["reason"])
    assert review(workspace)["type"] == "REVIEW_RECORDED"
    assert invoke(workspace, "Stop") == {}


def remote_change(repo: Path, *, instructions: bool = False) -> None:
    upstream = repo.parent / "upstream"
    git(repo, "clone", "-q", str(repo), str(upstream))
    git(upstream, "config", "user.email", "upstream@example.com")
    git(upstream, "config", "user.name", "Upstream")
    _ = (upstream / "upstream.py").write_text("upstream source\n")
    if instructions:
        _ = (upstream / "AGENTS.md").write_text("# Updated\nUse the upstream command.\n")
    git(upstream, "add", ".")
    git(upstream, "commit", "-qm", "upstream change")
    git(repo, "remote", "add", "upstream", str(upstream))
    git(repo, "fetch", "-q", "upstream", "HEAD:refs/remotes/upstream/main")


@pytest.mark.parametrize(
    "transition", [("merge", "--ff-only"), ("checkout", "--detach"), ("reset", "--hard")]
)
def test_remote_refresh_does_not_create_task_review(
    workspace: Path, transition: tuple[str, ...]
) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    remote_change(workspace)
    git(workspace, *transition, "refs/remotes/upstream/main")
    assert invoke(workspace, "Stop") == {}
    assert invoke(workspace, "Stop") == {}


def test_remote_refresh_keeps_task_dirt_and_existing_pending(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    _ = (workspace / "module/main.py").write_text("task edit\n")
    assert invoke(workspace, "Stop")["decision"] == "block"
    remote_change(workspace)
    git(workspace, "merge", "--ff-only", "refs/remotes/upstream/main")
    status = invoke(
        workspace, arguments=("status", "--cwd", str(workspace), "--session-id", "session-a")
    )
    assert status["pending"] == ["module/main.py"]
    assert invoke(workspace, "Stop")["decision"] == "block"


def test_remote_refresh_keeps_preexisting_dirt_without_new_obligation(workspace: Path) -> None:
    _ = (workspace / "module/main.py").write_text("preexisting edit\n")
    assert invoke(workspace, "UserPromptSubmit") == {}
    remote_change(workspace)
    git(workspace, "merge", "--ff-only", "refs/remotes/upstream/main")
    assert invoke(workspace, "Stop") == {}


def test_remote_refresh_with_new_task_edit_reviews_only_the_edit(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    remote_change(workspace)
    git(workspace, "merge", "--ff-only", "refs/remotes/upstream/main")
    _ = (workspace / "module/main.py").write_text("task edit after refresh\n")
    status = invoke(
        workspace, arguments=("status", "--cwd", str(workspace), "--session-id", "session-a")
    )
    assert status["pending"] == ["module/main.py"]


def test_remote_instruction_refresh_is_context_not_a_review(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    remote_change(workspace, instructions=True)
    git(workspace, "merge", "--ff-only", "refs/remotes/upstream/main")
    output = invoke(workspace, "Stop")
    assert "decision" not in output
    assert "Use the upstream command." in json.dumps(output)
    assert "reviewCommand" not in json.dumps(output)
    status = invoke(
        workspace, arguments=("status", "--cwd", str(workspace), "--session-id", "session-a")
    )
    assert status["pending"] == []
    assert invoke(workspace, "Stop") == {}


def test_pushed_task_commit_is_not_a_remote_refresh(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    _ = (workspace / "module/main.py").write_text("committed task edit\n")
    git(workspace, "add", ".")
    git(workspace, "commit", "-qm", "task edit")
    git(workspace, "update-ref", "refs/remotes/upstream/main", "HEAD")
    assert invoke(workspace, "Stop")["decision"] == "block"


def test_missing_refresh_history_cannot_remove_review(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    remote_change(workspace)
    git(workspace, "merge", "--ff-only", "refs/remotes/upstream/main")
    git(workspace, "reflog", "expire", "--expire=all", "--all")
    output = invoke(workspace, "Stop")
    assert output["decision"] == "block"
    assert "upstream.py" in str(output["reason"])


@pytest.mark.parametrize("path_count", [209, 911, 1005])
def test_bulk_remote_refresh_has_no_task_path_inventory(workspace: Path, path_count: int) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    remote_change(workspace)
    upstream = workspace.parent / "upstream"
    for index in range(path_count):
        _ = (upstream / f"source-{index}.py").write_text("upstream\n")
    git(upstream, "add", ".")
    git(upstream, "commit", "-qm", "bulk upstream changes")
    git(workspace, "fetch", "-q", "upstream", "HEAD:refs/remotes/upstream/main")
    git(workspace, "merge", "--ff-only", "refs/remotes/upstream/main")
    assert invoke(workspace, "Stop") == {}
    status = invoke(
        workspace, arguments=("status", "--cwd", str(workspace), "--session-id", "session-a")
    )
    assert status["pending"] == []


def test_old_state_without_history_keeps_conservative_review(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    file = next((workspace.parent / "codex/state/agents-md-scope").glob("*.json"))
    state = json.loads(file.read_text())
    del state["snapshot"]["history"]
    _ = file.write_text(json.dumps(state))
    remote_change(workspace)
    git(workspace, "merge", "--ff-only", "refs/remotes/upstream/main")
    assert invoke(workspace, "Stop")["decision"] == "block"


def test_checkout_to_local_only_commit_keeps_review(workspace: Path) -> None:
    git(workspace, "checkout", "-qb", "local-only")
    _ = (workspace / "local.py").write_text("local source\n")
    git(workspace, "add", ".")
    git(workspace, "commit", "-qm", "local source")
    git(workspace, "checkout", "--detach", "HEAD~1")
    assert invoke(workspace, "UserPromptSubmit") == {}
    git(workspace, "checkout", "local-only")
    assert invoke(workspace, "Stop")["decision"] == "block"


def test_linked_worktree_refresh_uses_its_own_reflog(workspace: Path) -> None:
    linked = workspace.parent / "linked worktree"
    git(workspace, "worktree", "add", "--detach", str(linked), "HEAD")
    assert invoke(linked, "UserPromptSubmit") == {}
    remote_change(workspace)
    git(linked, "checkout", "--detach", "refs/remotes/upstream/main")
    assert invoke(linked, "Stop") == {}


def test_installed_command_accepts_refresh_and_blocks_task_edit(workspace: Path) -> None:
    codex_home = workspace.parent / "codex"
    codex_home.mkdir()
    _ = (codex_home / "config.toml").write_text("[features]\nhooks = true\n")
    installed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/install_agents_hook.py"),
            "--codex-home",
            str(codex_home),
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    assert installed.returncode == 0, installed.stderr
    hooks = json.loads((codex_home / "hooks.json").read_text())["hooks"]

    def event(name: str) -> dict[str, object]:
        command = hooks[name][0]["hooks"][0]["command"]
        result = subprocess.run(
            shlex.split(command),
            input=json.dumps(
                {"hook_event_name": name, "session_id": "installed", "cwd": str(workspace)}
            ),
            text=True,
            env={**os.environ, "CODEX_HOME": str(codex_home)},
            capture_output=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    assert event("UserPromptSubmit") == {}
    remote_change(workspace)
    git(workspace, "merge", "--ff-only", "refs/remotes/upstream/main")
    assert event("Stop") == {}
    _ = (workspace / "module/main.py").write_text("installed task edit\n")
    assert event("Stop")["decision"] == "block"


def status(repo: Path) -> dict[str, object]:
    return invoke(repo, arguments=("status", "--cwd", str(repo), "--session-id", "session-a"))


def scoped_stop(repo: Path, *paths: Path) -> dict[str, object]:
    return invoke(
        repo,
        raw=json.dumps(
            {
                "hook_event_name": "Stop",
                "cwd": str(repo),
                "session_id": "session-a",
                "scope_paths": [str(path) for path in paths],
            }
        ),
    )


def test_remote_child_guides_are_deferred_until_their_scope_is_used(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    remote_change(workspace)
    upstream = workspace.parent / "upstream"
    for directory in ("module", "unrelated"):
        (upstream / directory).mkdir(exist_ok=True)
        _ = (upstream / directory / "AGENTS.md").write_text(f"{directory} upstream guidance\n")
    git(upstream, "add", ".")
    git(upstream, "commit", "-qm", "upstream guides")
    git(workspace, "fetch", "-q", "upstream", "HEAD:refs/remotes/upstream/main")
    git(workspace, "merge", "--ff-only", "refs/remotes/upstream/main")
    assert invoke(workspace, "Stop") == {}
    assert status(workspace)["pending"] == []
    assert status(workspace)["instructionRefreshes"] == ["module/AGENTS.md", "unrelated/AGENTS.md"]
    output = scoped_stop(workspace, workspace / "module/main.py")
    assert "decision" not in output
    assert "module upstream guidance" in json.dumps(output)
    assert "unrelated" not in json.dumps(output)
    assert scoped_stop(workspace, workspace / "module/main.py") == {}
    assert status(workspace)["instructionRefreshes"] == ["unrelated/AGENTS.md"]


def test_remote_instruction_refresh_preserves_local_instruction_edits(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    remote_change(workspace, instructions=True)
    git(workspace, "merge", "--ff-only", "refs/remotes/upstream/main")
    _ = (workspace / "AGENTS.md").write_text("Local override after pull\n")
    output = invoke(workspace, "Stop")
    assert output["decision"] == "block"
    assert "Local override after pull" in str(output["reason"])
    assert status(workspace)["provenance"] == {"local": ["AGENTS.md"], "unattributed": []}


def test_remote_instruction_refresh_preserves_existing_review(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    _ = (workspace / "module/main.py").write_text("local task edit\n")
    assert invoke(workspace, "Stop")["decision"] == "block"
    remote_change(workspace, instructions=True)
    git(workspace, "merge", "--ff-only", "refs/remotes/upstream/main")
    output = invoke(workspace, "Stop")
    assert output["decision"] == "block"
    assert "Use the upstream command." in str(output["reason"])
    assert status(workspace)["pending"] == ["module/main.py"]


def test_unknown_head_provenance_is_retained_after_snapshot_advances(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    _ = (workspace / "module/main.py").write_text("committed task edit\n")
    git(workspace, "add", ".")
    git(workspace, "commit", "-qm", "task edit")
    assert invoke(workspace, "Stop")["decision"] == "block"
    assert status(workspace)["provenance"] == {"local": [], "unattributed": ["module/main.py"]}
    assert invoke(workspace, "Stop")["decision"] == "block"
    assert status(workspace)["provenance"] == {"local": [], "unattributed": ["module/main.py"]}


def test_review_summary_groups_paths_and_leaves_full_inventory_on_demand(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    for index in range(1005):
        _ = (workspace / "module" / f"file-{index:04}.py").write_text("task edit\n")
    output = invoke(workspace, "Stop")
    reason = str(output["reason"])
    assert output["decision"] == "block"
    assert len(reason.encode()) < 6000
    assert reason.count('Scope "AGENTS.md"') == 1
    assert "1005 changed paths" in reason
    assert "file-1004.py" not in reason
    assert status(workspace)["pending"] == [f"module/file-{index:04}.py" for index in range(1005)]
    assert review(workspace)["paths"] == 1005


def test_large_remote_instruction_is_referenced_without_truncation_or_review(
    workspace: Path,
) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    remote_change(workspace, instructions=True)
    upstream = workspace.parent / "upstream"
    _ = (upstream / "AGENTS.md").write_text("large-private-guidance\n" * 2000)
    git(upstream, "add", ".")
    git(upstream, "commit", "-qm", "large upstream guide")
    git(workspace, "fetch", "-q", "upstream", "HEAD:refs/remotes/upstream/main")
    git(workspace, "merge", "--ff-only", "refs/remotes/upstream/main")
    output = invoke(workspace, "Stop")
    assert "decision" not in output
    assert "AGENTS.md" in json.dumps(output)
    assert "large-private-guidance" not in json.dumps(output)
    assert len(json.dumps(output)) < 2000
    assert status(workspace)["pending"] == []
    assert invoke(workspace, "Stop") == {}


@pytest.mark.parametrize(
    "paths", [None, "module/main.py", ["relative/path"], [17], ["/bad\u0000path"]]
)
def test_invalid_scope_evidence_is_rejected(workspace: Path, paths: object) -> None:
    output = invoke(
        workspace,
        raw=json.dumps(
            {
                "hook_event_name": "Stop",
                "cwd": str(workspace),
                "session_id": "session-a",
                "scope_paths": paths,
            }
        ),
    )
    assert "INVALID_EVENT" in json.dumps(output)


@pytest.mark.parametrize(
    ("field", "value"),
    [("refresh", None), ("refresh", ["main.py"]), ("pending", {"local": []}), ("version", True)],
)
def test_invalid_provenance_state_cannot_release_review(
    workspace: Path, field: str, value: object
) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    file = next((workspace.parent / "codex/state/agents-md-scope").glob("*.json"))
    state = json.loads(file.read_text())
    state[field] = value
    _ = file.write_text(json.dumps(state))
    output = invoke(workspace, "Stop")
    assert output["decision"] == "block"
    assert "INVALID_STATE" in str(output["reason"])


def test_legacy_pending_review_is_migrated_as_unattributed(workspace: Path) -> None:
    assert invoke(workspace, "UserPromptSubmit") == {}
    file = next((workspace.parent / "codex/state/agents-md-scope").glob("*.json"))
    state = json.loads(file.read_text())
    state.update(version=1, pending=["module/main.py"])
    state.pop("refresh", None)
    _ = file.write_text(json.dumps(state))
    assert invoke(workspace, "Stop")["decision"] == "block"
    assert status(workspace)["provenance"] == {"local": [], "unattributed": ["module/main.py"]}
