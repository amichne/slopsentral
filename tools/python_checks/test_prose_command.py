from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import TypeGuard

ROOT = Path(__file__).resolve().parents[2]
COMMAND = ROOT / "bin/slopsentral-prose"


def policy_command(tmp_path: Path) -> Path:
    # Run the command from a separate policy tree, so the candidate cannot supply its own rules.
    policy = tmp_path.parent / (tmp_path.name + "-policy")
    (policy / "tools").mkdir(parents=True)
    (policy / "docs").mkdir()
    script = policy / "tools/prose.py"
    _ = shutil.copy2(COMMAND.resolve(), script)
    _ = shutil.copy2(ROOT / "tools/prose.py.lock", policy / "tools/prose.py.lock")
    skill = Path("source/skills/controlled-technical-writing")
    _ = shutil.copytree(
        ROOT / skill,
        policy / skill,
        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", ".venv"),
    )
    glossary = json.loads((ROOT / "docs/glossary.json").read_text())
    glossary["entries"][0]["rejectedForms"] = [
        {
            "type": "REPLACE",
            "form": "testwidget",
            "reason": "Reserved fixture alias.",
            "evidence": [{"type": "JUSTIFICATION", "text": "Test fixture."}],
        }
    ]
    _ = (policy / "docs/glossary.json").write_text(json.dumps(glossary))
    return script


class Repository:
    path: Path
    script: Path

    def __init__(self, path: Path) -> None:
        self.path = path
        self.script = policy_command(path)
        _ = self.git("init", "-q")
        _ = self.git("config", "user.name", "Prose Test")
        _ = self.git("config", "user.email", "prose@example.invalid")

    def git(self, *args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=self.path, text=True).strip()

    def commit(self, files: dict[str, str], message: str) -> str:
        for name, text in files.items():
            target = self.path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            _ = target.write_text(text)
        _ = self.git("add", "-A")
        _ = self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def assess(
        self, base: str, head: str, *, github: bool = False, archive: str | None = None
    ) -> tuple[int, dict[str, object], str, str]:
        result = subprocess.run(
            [
                "uv",
                "run",
                "--locked",
                "--script",
                str(self.script),
                "changed",
                "--base",
                base,
                "--head",
                head,
                *(["--github"] if github else []),
            ],
            cwd=self.path,
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, **({"TEST_VALE_ARCHIVE": archive} if archive else {})},
        )
        return result.returncode, json.loads(result.stdout), result.stdout, result.stderr


def is_list(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def objects(value: object) -> list[dict[str, object]]:
    assert is_list(value)
    items: list[dict[str, object]] = []
    for item in value:
        assert is_object(item)
        items.append(item)
    return items


def rules(findings: object) -> list[tuple[object, object, object]]:
    return [(f["path"], f["line"], f["rule"]) for f in objects(findings)]


def test_only_added_lines_are_assessed_and_only_blocking_fails(tmp_path: Path) -> None:
    repo = Repository(tmp_path)
    base = repo.commit(
        {
            "guide.md": "Utilize the tool.\nKeep the file.\n",
            ".gitattributes": "/generated.md linguist-generated\n",
        },
        "base",
    )
    _ = repo.git("mv", "guide.md", "how to.md")
    head = repo.commit(
        {
            "how to.md": "Utilize the tool.\nKeep the file.\n\nYou should save it.\n",
            "example.mdx": "Use the tool.\n\n```html\n<!-- vale off -->\n```\n",
            "code.md": "```sh\nutilize the the cache\n```\n",
            "CHANGELOG.md": "* Utilize the the cache\n",
            "generated.md": "Utilize the tool.\n",
        },
        "candidate",
    )

    code, report, _, _ = repo.assess(base, base)
    assert (code, report["type"]) == (0, "NO_PROSE_CHANGES")

    code, report, _, _ = repo.assess(base, head)
    assert (code, report["type"]) == (0, "PASSED"), report
    # The pre-existing BLOCKING hit on line 1 is outside the change; the added advisory is reported.
    assert report["blocking"] == []
    assert rules(report["advisory"]) == [("how to.md", 4, "Slopsentral.Modals")]
    files = {item["path"]: item for item in objects(report["files"])}
    assert files["CHANGELOG.md"]["reason"] == "release notes written by Release Please"
    assert files["generated.md"]["reason"] == "generated"
    assert files["code.md"] == {"path": "code.md", "type": "ASSESSED", "findings": 0}

    code, report, _, _ = repo.assess(base, head, archive=str(tmp_path / "missing-archive"))
    assert (code, report["type"]) == (2, "REJECTED")


def test_blocking_findings_annotate_and_repeat_byte_for_byte(tmp_path: Path) -> None:
    repo = Repository(tmp_path)
    base = repo.commit({"guide.md": "Keep the file.\n"}, "base")
    head = repo.commit(
        {
            "new.md": "You should run it.\n\nUtilize the tool.\n",
            "docs/guide.md": "Start the testwidget.\n",
        },
        "new diction and forbidden terminology",
    )
    code, report, first, _ = repo.assess(base, head)
    assert (code, report["type"]) == (1, "BLOCKED")
    assert rules(report["blocking"]) == [
        ("docs/guide.md", 1, "Slopsentral.Terminology"),
        ("new.md", 3, "Slopsentral.Diction"),
    ]
    _, _, second, _ = repo.assess(base, head)
    assert first == second

    code, report, _, stderr = repo.assess(base, head, github=True)
    assert code == 1
    assert "advisory" not in report
    assert stderr.splitlines() == [
        "::error file=docs/guide.md,line=1,col=11::Slopsentral.Terminology: "
        "Use 'agent profile' instead of the recorded incorrect form 'testwidget'. Examine its scope.",
        "::error file=new.md,line=3,col=1::Slopsentral.Diction: Use 'use' instead of 'Utilize'.",
    ]


def test_markers_and_inline_overrides_fail_closed(tmp_path: Path) -> None:
    repo = Repository(tmp_path)
    base = repo.commit({"guide.md": "Keep the file.\n"}, "base")
    head = repo.commit(
        {
            "bad.md": "Send §REQUEST§.\n",
            "off.mdx": "Use the tool.\n\n{/* vale off */}\nUtilize the tool.\n",
        },
        "forbidden",
    )
    # A clean worktree at another revision cannot change an exact-head decision.
    _ = repo.git("checkout", "-q", "--detach", base)
    code, report, _, _ = repo.assess(base, head)
    assert code == 2, report
    assert rules(report["blocking"]) == [("bad.md", 1, "Slopsentral.GlossaryMarker")]
    assert "POLICY_OVERRIDE" in json.dumps(report["files"])
