"""The installer copies the verified Codex tree into a Codex home, and reports every file."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import codex_tree
import pytest
import source_admission
from codex_tree import CodexTree, Origin, TreeError, TreeFault, resolve
from install_skill import Done, Reason, Refusal, Refused, exit_code, main
from source_admission import snapshot, source_sha

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

ROOT = Path(__file__).resolve().parents[2]
# A hook of the user's own Git configuration must not run on a commit of a test.
IDENTITY = (
    *("-c", "user.name=Test", "-c", "user.email=test@example.org"),
    *("-c", f"core.hooksPath={os.devnull}"),
)
# An xchg that writes one plugin with one skill, as the projection of any source.
WRITER = """
import hashlib, json, pathlib, sys
out = pathlib.Path(sys.argv[sys.argv.index("--out") + 1]) / ".agents/plugins"
body = b"projected\\n"
skill = out / "kit/skills/s/SKILL.md"
skill.parent.mkdir(parents=True)
skill.write_bytes(body)
(out / "xchg-lock.json").write_text(json.dumps({
    "type": "XCHG_LOCK", "schemaVersion": 1, "host": "codex",
    "provenance": {"sourceDigest": "any"},
    "plugins": [{"name": "kit", "path": ".agents/plugins/kit", "files": {
        "skills/s/SKILL.md": "sha256:" + hashlib.sha256(body).hexdigest()}}],
}))
print('{"findings": []}')
"""

# Files that decide the bytes of a projection without a place below `source/`.
PROJECTOR = ("tools/xchg_ir.py", "tools/xchg.json", "tools/source-admission.mjs")

type Files = Mapping[str, str]


def _role(name: str, body: str = "Work.") -> str:
    lines = {"name": name, "description": "A role.", "developer_instructions": body}
    return "".join(f"{key} = {json.dumps(value)}\n" for key, value in lines.items())


def _tree(root: Path, plugins: Mapping[str, Files], source: str = "0") -> Path:
    """Write a Codex tree and its lock, in the form that xchg gives them."""
    entries: list[dict[str, object]] = []
    for plugin, files in plugins.items():
        where = f".agents/plugins/{plugin}"
        digests: dict[str, str] = {}
        for name, text in files.items():
            path = root / where / name
            path.parent.mkdir(parents=True, exist_ok=True)
            _ = path.write_text(text)
            digests[name] = "sha256:" + hashlib.sha256(text.encode()).hexdigest()
        entries.append({"name": plugin, "path": where, "files": digests})
    lock = {
        "type": "XCHG_LOCK",
        "schemaVersion": 1,
        "host": "codex",
        "provenance": {"sourceDigest": source},
        "plugins": entries,
    }
    path = root / codex_tree.LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(json.dumps(lock))
    return root


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    return _tree(
        tmp_path / "tree",
        {
            "one": {
                "agents/scout.agent.toml": _role("scout"),
                "agents/owner.agent.toml": _role("owner"),
                "skills/s/SKILL.md": "a skill of the tree\n",
            },
            "two": {"agents/rater.agent.toml": _role("rater")},
            "three": {"skills/t/SKILL.md": "another\n"},
        },
    )


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


def _agents(tree: Path, home: Path, *options: str) -> int:
    return main(["--agents", *options, "--codex-home", str(home), "--tree", str(tree)])


def _installed(home: Path) -> dict[str, str]:
    """Every entry below `agents`, so that a staging directory left behind is visible."""
    agents = home / "agents"
    return {
        path.relative_to(agents).as_posix(): path.read_text() if path.is_file() else "DIRECTORY"
        for path in agents.rglob("*")
    }


def _put(home: Path, name: str, text: str) -> Path:
    path = home / "agents" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text)
    return path


def test_a_skill_has_the_bytes_of_the_tree(
    tree: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["s", "--codex-home", str(home), "--tree", str(tree)]) == 0
    assert (home / "skills/s/SKILL.md").read_text() == "a skill of the tree\n"
    assert [path.name for path in (home / "skills").iterdir()] == ["s"]
    report = capsys.readouterr().out
    assert "status: installed" in report
    assert "tree: supplied" in report


def _snapshot(home: Path) -> dict[str, str]:
    return {
        path.relative_to(home).as_posix(): path.read_text() if path.is_file() else "DIRECTORY"
        for path in home.rglob("*")
    }


def _nothing(_skill: Path) -> None:
    pass


def _cache(skill: Path) -> None:
    (skill / "__pycache__").mkdir()
    _ = (skill / "__pycache__/a.pyc").write_text("of Python\n")


def _extra(skill: Path) -> None:
    _ = (skill / "tags").write_text("of the user\n")


def _edited(skill: Path) -> None:
    _ = (skill / "SKILL.md").write_text("of the user\n")


def _executable(skill: Path) -> None:
    (skill / "SKILL.md").chmod(0o755)


def _linked(skill: Path) -> None:
    _ = (skill / "SKILL.md").rename(skill.parent / "elsewhere")
    (skill / "SKILL.md").symlink_to(skill.parent / "elsewhere")


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (_nothing, "status: unchanged"),
        (_cache, "status: unchanged"),
        (_extra, "code: SKILL_DIFFERS"),
        (_edited, "code: SKILL_DIFFERS"),
        (_executable, "code: SKILL_DIFFERS"),
        (_linked, "code: SKILL_DIFFERS"),
    ],
)
def test_a_check_compares_and_writes_nothing(
    tree: Path,
    home: Path,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[Path], None],
    expected: str,
) -> None:
    arguments = ["s", "--codex-home", str(home), "--tree", str(tree)]
    assert main([*arguments, "--check"]) == 1
    assert "code: SKILL_NOT_INSTALLED" in capsys.readouterr().out
    assert not home.exists()
    assert main(arguments) == 0
    change(home / "skills/s")
    before = _snapshot(home)
    _ = capsys.readouterr()
    assert main([*arguments, "--check"]) == (0 if expected.startswith("status") else 1)
    assert expected in capsys.readouterr().out
    assert _snapshot(home) == before
    # The installation has the same rule, so the help of a refused check repairs the skill.
    assert main(arguments) == (0 if expected.startswith("status") else 1)
    assert expected in capsys.readouterr().out
    assert main([*arguments, "--force"]) == 0
    assert main([*arguments, "--check"]) == 0


def test_a_check_of_an_unreadable_file_reports_no_difference(
    tree: Path, home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    arguments = ["s", "--codex-home", str(home), "--tree", str(tree)]
    assert main(arguments) == 0
    read = Path.read_bytes

    def unreadable(path: Path) -> bytes:
        if path.is_relative_to(home):
            raise PermissionError(13, "Permission denied", str(path))
        return read(path)

    # A mode cannot do this, because it does not stop root.
    monkeypatch.setattr(Path, "read_bytes", unreadable)
    _ = capsys.readouterr()
    assert main([*arguments, "--check"]) == 1
    report = capsys.readouterr().out
    assert "code: FILE_SYSTEM" in report
    assert "SKILL_DIFFERS" not in report


@pytest.mark.parametrize("arguments", [("--agents", "--check"), ("s", "--check", "--force")])
def test_a_check_is_for_one_skill_and_forces_nothing(arguments: tuple[str, ...]) -> None:
    with pytest.raises(SystemExit) as stopped:
        _ = main(list(arguments))
    assert stopped.value.code == 2


def test_the_published_tree_holds_every_listed_skill() -> None:
    model = json.loads((ROOT / "source/adaptable.marketplace.json").read_text())
    listed = {skill["name"] for skill in model["skills"]}
    tree = CodexTree(ROOT, Origin.PUBLISHED)
    if tree.source_digest != source_sha(snapshot(ROOT)):
        pytest.skip("the source changed after the last publication")
    assert tree.skills() == listed


def test_an_empty_home_gets_the_agents_of_every_plugin(
    tree: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _agents(tree, home) == 0
    assert _installed(home) == {
        f"{name}.agent.toml": _role(name) for name in ("owner", "rater", "scout")
    }
    assert capsys.readouterr().out.count("installed: ") == 3


def test_one_plugin_gives_only_its_agents(tree: Path, home: Path) -> None:
    assert _agents(tree, home, "two") == 0
    assert set(_installed(home)) == {"rater.agent.toml"}


def test_a_plugin_without_agents_changes_nothing(
    tree: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _agents(tree, home, "three") == 0
    assert not home.exists()
    assert "agents: 0" in capsys.readouterr().out


def test_codex_home_comes_from_the_environment(
    tree: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_HOME", str(home))
    assert main(["--agents", "two", "--tree", str(tree)]) == 0
    assert set(_installed(home)) == {"rater.agent.toml"}


def test_an_empty_codex_home_selects_the_documented_default(
    tree: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_HOME", "")
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    assert main(["--agents", "two", "--tree", str(tree)]) == 0
    assert set(_installed(tmp_path / "user/.codex")) == {"rater.agent.toml"}


def test_a_second_install_changes_no_file(
    tree: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _agents(tree, home) == 0
    before = {path: path.stat().st_ino for path in (home / "agents").iterdir()}
    _ = capsys.readouterr()
    assert _agents(tree, home) == 0
    assert {path: path.stat().st_ino for path in (home / "agents").iterdir()} == before
    assert capsys.readouterr().out.count("unchanged: ") == 3


def test_a_different_file_is_refused_and_no_other_file_is_written(
    tree: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    edited = _role("scout", "Edited by the user.")
    _ = _put(home, "scout.agent.toml", edited)
    assert _agents(tree, home) == 1
    assert _installed(home) == {"scout.agent.toml": edited}
    report = capsys.readouterr().out
    assert "code: AGENT_DIFFERS" in report
    assert "--force" in report


def test_force_replaces_a_different_file(
    tree: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _ = _put(home, "scout.agent.toml", _role("scout", "Edited by the user."))
    assert _agents(tree, home, "one", "--force") == 0
    assert _installed(home) == {f"{name}.agent.toml": _role(name) for name in ("owner", "scout")}
    report = capsys.readouterr().out
    assert 'replaced: "scout.agent.toml"' in report
    assert 'installed: "owner.agent.toml"' in report


def test_a_link_is_different_and_force_keeps_its_target(
    tree: Path, home: Path, tmp_path: Path
) -> None:
    target = tmp_path / "dotfiles.toml"
    _ = target.write_text(_role("rater"))
    (home / "agents").mkdir(parents=True)
    link = home / "agents/rater.agent.toml"
    link.symlink_to(target)
    _ = target.write_text("mine = true\n")
    assert _agents(tree, home, "two") == 1
    assert link.is_symlink()
    assert _agents(tree, home, "two", "--force") == 0
    assert not link.is_symlink()
    assert target.read_text() == "mine = true\n"


@pytest.mark.parametrize("force", [(), ("--force",)])
def test_a_directory_in_place_of_an_agent_is_refused(
    force: tuple[str, ...], tree: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / "agents/rater.agent.toml").mkdir(parents=True)
    assert _agents(tree, home, *force) == 1
    assert _installed(home) == {"rater.agent.toml": "DIRECTORY"}
    assert "code: AGENT_TARGET_NOT_A_FILE" in capsys.readouterr().out


@pytest.mark.parametrize("other", ["mine.toml", "team/mine.toml"])
@pytest.mark.parametrize("force", [(), ("--force",)])
def test_a_role_name_in_another_file_is_a_conflict(
    force: tuple[str, ...],
    other: str,
    tree: Path,
    home: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mine = _put(home, other, _role(" scout ", "Mine."))
    assert _agents(tree, home, *force) == 1
    assert [path for path in (home / "agents").rglob("*") if path.is_file()] == [mine]
    report = capsys.readouterr().out
    assert "code: ROLE_NAME_CONFLICT" in report
    assert other in report


def test_every_reason_is_reported(
    tree: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _ = _put(home, "mine.toml", _role("scout"))
    _ = _put(home, "rater.agent.toml", _role("rater", "Edited."))
    assert _agents(tree, home) == 1
    report = capsys.readouterr().out
    assert "code: ROLE_NAME_CONFLICT" in report
    assert "code: AGENT_DIFFERS" in report


def test_a_role_that_the_tree_does_not_have_is_kept_and_named(
    tree: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _agents(tree, home) == 0
    old = _put(home, "retired.agent.toml", _role("retired"))
    _ = capsys.readouterr()
    assert _agents(tree, home, "one", "--force") == 0
    assert old.read_text() == _role("retired")
    report = capsys.readouterr().out
    assert 'kept: "retired.agent.toml"' in report
    # The role of a plugin that was not selected is still a role of the tree.
    assert "rater" not in report


def test_a_file_that_defines_no_role_is_named(
    tree: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = _put(home, "broken.toml", "name = \n")
    assert _agents(tree, home) == 0
    assert broken.read_text() == "name = \n"
    assert 'no-role: "broken.toml"' in capsys.readouterr().out


@pytest.mark.parametrize(
    "bad",
    [
        "name = \n",
        'name = "bad"\n',
        _role(""),
        _role("bad", ""),
        'name = 1\ndescription = "d"\ndeveloper_instructions = "i"\n',
    ],
)
def test_one_malformed_agent_stops_the_whole_install(
    bad: str, tmp_path: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files = {"agents/a.agent.toml": _role("a"), "agents/bad.agent.toml": bad}
    assert _agents(_tree(tmp_path / "bad", {"kit": files}), home) == 1
    assert not home.exists()
    assert "code: AGENT_MALFORMED" in capsys.readouterr().out


def test_a_failed_write_restores_every_file(
    tree: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    edited = {
        "owner.agent.toml": _role("owner", "Edited."),
        "scout.agent.toml": _role("scout", "Edited."),
    }
    for name, text in edited.items():
        _ = _put(home, name, text)
    replace = Path.replace

    def fail(self: Path, target: Path) -> Path:
        # `scout` is the last of the three, so a replaced and a new file are in place by then.
        if target.name == "scout.agent.toml" and self.name.endswith(".new"):
            raise OSError(28, "No space left on device")
        return replace(self, target)

    monkeypatch.setattr(Path, "replace", fail)
    assert _agents(tree, home, "--force") == 1
    assert _installed(home) == edited
    assert "code: FILE_SYSTEM" in capsys.readouterr().out


def _fail_moves(monkeypatch: pytest.MonkeyPatch, *broken: str) -> None:
    """Fail each move with one of these names, such as `scout.agent.toml.new`."""
    replace = Path.replace

    def fail(self: Path, target: Path) -> Path:
        if self.name in broken:
            raise OSError(28, "No space left on device")
        return replace(self, target)

    monkeypatch.setattr(Path, "replace", fail)


def test_each_restore_is_tried_and_a_failed_one_is_named(
    tree: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    edited = {f"{name}.agent.toml": _role(name, "Edited.") for name in ("owner", "rater", "scout")}
    for name, text in edited.items():
        _ = _put(home, name, text)
    _fail_moves(monkeypatch, "scout.agent.toml.new", "rater.agent.toml.old")
    assert _agents(tree, home, "--force") == 1
    agents = home / "agents"
    # `rater` is restored first. Its failure must not stop the restore of `owner`.
    assert (agents / "owner.agent.toml").read_text() == edited["owner.agent.toml"]
    assert (agents / "scout.agent.toml").read_text() == edited["scout.agent.toml"]
    assert (agents / "rater.agent.toml").read_text() == _role("rater")
    (recovery,) = agents.glob(".install-agents.*")
    assert (recovery / "rater.agent.toml.old").read_text() == edited["rater.agent.toml"]
    report = capsys.readouterr().out
    assert "code: ROLLBACK_INCOMPLETE" in report
    assert "code: FILE_SYSTEM" not in report
    assert f"changed: {json.dumps(str(agents / 'rater.agent.toml'))}" in report
    assert report.count("changed: ") == 1
    assert f"recovery: {json.dumps(str(recovery))}" in report


def _keep_directories(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_arguments: object, **_options: object) -> None:
        raise OSError(16, "Device or resource busy")

    monkeypatch.setattr(shutil, "rmtree", fail)


@pytest.mark.parametrize("arguments", [("s",), ("--agents",)])
def test_a_failed_cleanup_does_not_deny_the_install(
    arguments: tuple[str, ...],
    tree: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _keep_directories(monkeypatch)
    assert main([*arguments, "--codex-home", str(home), "--tree", str(tree)]) == 0
    (left,) = home.glob("*/.install-*")
    report = capsys.readouterr().out
    assert "installed" in report
    assert f"leftover: {json.dumps(str(left))}" in report
    assert "code: " not in report


def test_a_failed_cleanup_after_a_rollback_is_named(
    tree: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _keep_directories(monkeypatch)
    _fail_moves(monkeypatch, "scout.agent.toml.new")
    assert _agents(tree, home) == 1
    (left,) = (home / "agents").iterdir()
    report = capsys.readouterr().out
    assert "code: FILE_SYSTEM" in report
    assert "No space left" in report
    assert str(left) in report


@pytest.mark.parametrize("restored", [True, False])
def test_a_failed_skill_replacement_reports_the_destination(
    restored: bool,  # noqa: FBT001 -- the parameter selects one of the two reports
    tree: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    skill = home / "skills/s/SKILL.md"
    skill.parent.mkdir(parents=True)
    _ = skill.write_text("edited\n")
    rename = Path.rename

    def fail(self: Path, target: Path) -> Path:
        if target == home / "skills/s" and not (restored and self.name == "previous"):
            raise OSError(28, "No space left on device")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", fail)
    assert main(["s", "--codex-home", str(home), "--tree", str(tree), "--force"]) == 1
    report = capsys.readouterr().out
    if restored:
        assert skill.read_text() == "edited\n"
        assert "code: FILE_SYSTEM" in report
        assert [path.name for path in (home / "skills").iterdir()] == ["s"]
    else:
        assert "code: ROLLBACK_INCOMPLETE" in report
        (recovery,) = (home / "skills").iterdir()
        assert (recovery / "previous/SKILL.md").read_text() == "edited\n"
        assert f"recovery: {json.dumps(str(recovery))}" in report


def test_a_directory_in_place_of_a_skill_file_is_a_difference(
    tree: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / "skills/s/SKILL.md").mkdir(parents=True)
    assert main(["s", "--codex-home", str(home), "--tree", str(tree)]) == 1
    assert "code: SKILL_DIFFERS" in capsys.readouterr().out


def _digest(tree: Path) -> None:
    _ = (tree / ".agents/plugins/one/skills/s/SKILL.md").write_text("edited by hand\n")


def _missing(tree: Path) -> None:
    (tree / ".agents/plugins/one/skills/s/SKILL.md").unlink()


def _linked(tree: Path) -> None:
    path = tree / ".agents/plugins/one/skills/s/SKILL.md"
    _ = path.rename(tree / "elsewhere")
    path.symlink_to(tree / "elsewhere")


def _unlocked(tree: Path) -> None:
    (tree / codex_tree.LOCK).unlink()


def _rewrite(tree: Path, old: str, new: str) -> None:
    lock = tree / codex_tree.LOCK
    text = lock.read_text()
    assert old in text
    _ = lock.write_text(text.replace(old, new))


def _host(tree: Path) -> None:
    _rewrite(tree, '"codex"', '"claude"')


def _escape(tree: Path) -> None:
    _rewrite(tree, "skills/s/SKILL.md", "../SKILL.md")


@pytest.mark.parametrize("damage", [_digest, _missing, _linked, _unlocked, _host, _escape])
def test_a_tree_that_its_lock_does_not_prove_is_refused(
    damage: Callable[[Path], None], tree: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    damage(tree)
    assert main(["s", "--codex-home", str(home), "--tree", str(tree)]) == 1
    assert not home.exists()
    assert "code: TREE_INVALID" in capsys.readouterr().out


def test_a_file_that_the_lock_does_not_record_is_not_installed(tree: Path, home: Path) -> None:
    _ = (tree / ".agents/plugins/one/skills/s/extra.txt").write_text("extra\n")
    assert main(["s", "--codex-home", str(home), "--tree", str(tree)]) == 0
    assert [path.name for path in (home / "skills/s").iterdir()] == ["SKILL.md"]


@pytest.mark.parametrize(
    "second",
    [
        {"agents/a.agent.toml": _role("a", "Different.")},
        {"agents/b.agent.toml": _role("a")},
        {"agents/a.agent.toml": _role("b")},
    ],
)
def test_two_plugins_that_disagree_on_a_role_are_refused(second: Files, tmp_path: Path) -> None:
    root = _tree(tmp_path / "t", {"x": {"agents/a.agent.toml": _role("a")}, "y": second})
    with pytest.raises(TreeError) as refused:
        _ = CodexTree(root, Origin.SUPPLIED)
    assert refused.value.fault is TreeFault.ROLE_DUPLICATED


def test_two_plugins_can_carry_the_same_agent_and_skill(tmp_path: Path, home: Path) -> None:
    files = {"agents/a.agent.toml": _role("a"), "skills/s/SKILL.md": "s\n"}
    tree = _tree(tmp_path / "t", {"x": files, "y": files})
    assert _agents(tree, home) == 0
    assert set(_installed(home)) == {"a.agent.toml"}
    assert main(["s", "--codex-home", str(home), "--tree", str(tree)]) == 0


def test_two_plugins_that_disagree_on_a_skill_are_refused(
    tmp_path: Path, home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    plugins = {"x": {"skills/s/SKILL.md": "x\n"}, "y": {"skills/s/SKILL.md": "y\n"}}
    tree = _tree(tmp_path / "t", plugins)
    assert main(["s", "--codex-home", str(home), "--tree", str(tree)]) == 1
    assert not home.exists()
    assert "code: SKILL_AMBIGUOUS" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("arguments", "code"),
    [
        (("../s",), "SKILL_NAME_INVALID"),
        (("absent",), "SKILL_NOT_LISTED"),
        (("--agents", "absent"), "PLUGIN_NOT_LISTED"),
    ],
)
def test_an_unknown_name_is_a_usage_error(
    arguments: tuple[str, ...],
    code: str,
    tree: Path,
    home: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([*arguments, "--codex-home", str(home), "--tree", str(tree)]) == 2
    assert not home.exists()
    assert f"code: {code}" in capsys.readouterr().out


@pytest.mark.parametrize("arguments", [(), ("s", "--agents")])
def test_the_command_needs_a_skill_or_agents(arguments: tuple[str, ...]) -> None:
    with pytest.raises(SystemExit) as stopped:
        _ = main([*arguments])
    assert stopped.value.code == 2


def test_each_refusal_has_an_exit_code() -> None:
    usage = {Refusal.SKILL_NAME_INVALID, Refusal.SKILL_NOT_LISTED, Refusal.PLUGIN_NOT_LISTED}
    for code in (*Refusal, *TreeFault):
        assert exit_code(Refused((Reason(code, "why"),))) == (2 if code in usage else 1)
    assert exit_code(Done(())) == 0


def _commit(root: Path, message: str) -> None:
    for command in (("add", "-A"), (*IDENTITY, "commit", "--allow-empty", "-qm", message)):
        _ = subprocess.run(("git", *command), cwd=root, check=True)


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    """A repository whose last commit publishes the projection of its source."""
    root = tmp_path / "repository"
    for name in ("source/skills/s/SKILL.md", *PROJECTOR, "tools/tests/a.test.mjs"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text("authored\n")
    _ = subprocess.run(("git", "init", "-q"), cwd=root, check=True)
    _commit(root, "source")
    _ = _tree(root, {"kit": {"skills/s/SKILL.md": "published\n"}}, source_sha(snapshot(root)))
    _commit(root, "chore: publish main\n\nSource-Commit: " + "0" * 40)
    return root


def _skill(tree: CodexTree) -> bytes:
    (plugin,) = tree.plugins
    return plugin.files["skills/s/SKILL.md"].data


@pytest.fixture
def no_projection(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected() -> object:
        raise AssertionError

    monkeypatch.setattr(codex_tree, "checkout", unexpected)


@pytest.mark.usefixtures("no_projection")
def test_the_published_tree_serves_the_source_that_it_was_made_from(repository: Path) -> None:
    # Neither a later commit nor a test of a tool changes what the projection gives.
    _ = (repository / "tools/tests/a.test.mjs").write_text("changed\n")
    _commit(repository, "test: change")
    tree = resolve(repository, None)
    assert (tree.origin, _skill(tree)) == (Origin.PUBLISHED, b"published\n")


@pytest.mark.usefixtures("no_projection")
def test_a_shallow_clone_of_a_publication_serves_it(repository: Path, tmp_path: Path) -> None:
    clone = tmp_path / "clone"
    command = ("git", "clone", "-q", "--depth", "1", repository.as_uri(), str(clone))
    _ = subprocess.run(command, check=True)
    assert resolve(clone, None).origin is Origin.PUBLISHED


@pytest.mark.usefixtures("no_projection")
def test_a_damaged_tree_of_the_current_source_is_refused(repository: Path) -> None:
    _ = (repository / ".agents/plugins/kit/skills/s/SKILL.md").write_text("damaged\n")
    with pytest.raises(TreeError) as refused:
        _ = resolve(repository, None)
    assert refused.value.fault is TreeFault.TREE_INVALID


def _graph(monkeypatch: pytest.MonkeyPatch) -> None:
    def graph(_frozen: Path) -> object:
        owner = {"name": "Owner", "email": "owner@example.org"}
        return {
            "name": "kit",
            "description": "Kit.",
            "owner": owner,
            "plugins": list[object](),
        }

    monkeypatch.setattr(source_admission, "resolve", graph)


@pytest.fixture
def projector(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _graph(monkeypatch)
    xchg = tmp_path / "xchg"
    xchg.mkdir()
    _ = (xchg / "launch.py").write_text(WRITER)
    monkeypatch.setenv("XCHG_HOME", str(xchg))


@pytest.mark.usefixtures("projector")
@pytest.mark.parametrize("committed", ["committed", "edited"])
@pytest.mark.parametrize("name", ["source/skills/s/SKILL.md", *PROJECTOR])
def test_a_change_of_a_projection_input_is_projected(
    name: str, committed: str, repository: Path
) -> None:
    _ = (repository / name).write_text("changed\n")
    if committed == "committed":
        _commit(repository, "change")
    tree = resolve(repository, None)
    assert (tree.origin, _skill(tree)) == (Origin.PROJECTED, b"projected\n")


@pytest.mark.usefixtures("projector")
def test_a_damaged_tree_of_an_older_source_is_not_read(repository: Path) -> None:
    _ = (repository / "source/skills/s/SKILL.md").write_text("changed\n")
    _ = (repository / ".agents/plugins/kit/skills/s/SKILL.md").write_text("damaged\n")
    assert resolve(repository, None).origin is Origin.PROJECTED


@pytest.mark.usefixtures("projector")
def test_a_tree_without_its_publication_commit_is_projected(repository: Path) -> None:
    command = ("git", *IDENTITY, "commit", "--amend", "-qm", "no publication")
    _ = subprocess.run(command, cwd=repository, check=True)
    assert resolve(repository, None).origin is Origin.PROJECTED


def test_a_projection_that_cannot_run_is_refused(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XCHG_HOME", str(tmp_path / "absent"))
    _ = (repository / "source/skills/s/SKILL.md").write_text("changed\n")
    with pytest.raises(TreeError) as refused:
        _ = resolve(repository, None)
    assert refused.value.fault is TreeFault.PROJECTION_FAILED
