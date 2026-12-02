"""Shell edit guard: deny in-place rewrites of repository files, allow temporary writes.

Each case reproduces a command shape observed in agent sessions. The allowed cases
were all denied by the guard's predecessor, which could not follow variables, `cd`,
or the host's working directory.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path
from typing import cast

import pytest

HOOK = Path(__file__).resolve().parents[2] / "source/hooks/shell-edit-guard.py"
_loader = SourceFileLoader("shell_edit_guard", str(HOOK))
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
assert _spec is not None
guard = importlib.util.module_from_spec(_spec)
sys.modules[_loader.name] = guard
_loader.exec_module(guard)

REPO = "/work/repo"
HOME = "/home/agent"
SCRATCH = "/private/tmp/agent/scratchpad"

ALLOWED = {
    "variable-scratch": f"S={SCRATCH}; mkdir -p $S; gh api runs/1/logs > $S/run.log",
    "braced-variable": f"S={SCRATCH}; jq . in.json > ${{S}}/out.json",
    "quoted-variable": f"S=\"{SCRATCH}\"; cat > $S/note.md <<'EOF'\nbody\nEOF",
    "loop-variable-under-scratch": f"S={SCRATCH}; for n in 1 2; do gh pr view $n > $S/$n.json; done",
    "mktemp-variable": "d=$(mktemp -d); git show HEAD:install.sh > $d/install.sh",
    "mktemp-with-template": "R=$(mktemp -d /tmp/repro.XXXX); cat > $R/settings.gradle.kts <<E\nx\nE",
    "cd-into-scratch-relative": f"cd {SCRATCH} && cat > notes.md <<'EOF'\nx\nEOF",
    "cd-dollar-underscore": f"mkdir -p {SCRATCH}/issues && cd $_ && cat > 1.md <<'EOF'\nx\nEOF",
    "cd-variable": f"W={SCRATCH}/ws; mkdir -p $W && cd $W\ncat > settings.gradle.kts <<'EOF'\nx\nEOF",
    "nested-variables": f"S={SCRATCH}; D=$S/drift; cd $D/dev; printf 'a' > app.txt",
    "tmpdir": "jq . a.json > $TMPDIR/a.json",
    "dev-null": "make check > /dev/null 2>&1",
    "stderr-dup": "make check 2>&1 | tail -5",
    "absolute-temp": "git diff > /tmp/change.patch",
    "pwd-in-temp-cwd": "printf x > $PWD/out.txt",
    "saved-python-script": (
        "cat > /tmp/edit.py <<'E'\nfrom pathlib import Path\np = Path('x'); p.write_text('y')\nE\n"
        "python3 /tmp/edit.py /tmp/wt/file.yml"
    ),
    "python-in-temp-cwd": f"cd {SCRATCH} && python3 - <<'EOF'\nopen('probe.py', 'w').write('x')\nEOF",
    "read-only": "grep -n hooks ~/.claude/settings.json | head",
    "quoted-arrow": "jq '.items[] | select(.n > 2)' data.json",
    "quoted-text-arrow": 'echo "a > b"',
    "quoted-temp-target-with-space": 'printf x > "/tmp/my file.txt"',
    "cd-quoted-temp-dir": 'cd "/tmp/my dir" && echo x > f.txt',
    "subshell-temp-write": "(cd /tmp && printf x > probe)",
    "search-for-sed-text": "rg 'use sed -i' docs",
    "heredoc-mentions-sed": "cat <<'EOF'\nRun sed -i to patch.\nEOF",
    "commit-message-mentions-sed": 'git commit -m "explain sed -i usage"',
    "tee-all-temporary": "printf x | tee -a /tmp/a /tmp/b",
    "python-redirect-to-temp": "python3 gen.py > /tmp/out.txt",
    "search-for-tee": "rg tee source",
    "search-for-cd-then-temp-write": "grep -rn cd docs; printf x > /tmp/probe",
    "if-cd-temp": "if cd /tmp; then printf x > probe; fi",
    "quoted-substitution-cd-is-scoped": 'printf "%s" "$(cd /tmp)"; printf x > /tmp/probe',
    "quoted-substitution-temp-write": 'printf "%s" "$(printf x > /tmp/probe)"',
    "comment-mentions-redirect": "printf ok # example > probe.txt",
    "comment-line-mentions-in-place": "# sed -i would be wrong here\ngit status",
    "quoted-heredoc-substitution-is-data": "cat <<'EOF'\n$(printf x > probe.txt)\nEOF",
    "here-string-is-not-heredoc": 'grep -c x <<< "$v"\nprintf x > /tmp/probe',
    "assignment-substitution-temp": "out=$(printf x > /tmp/probe) && echo $out",
    "single-quoted-temp-target": "printf x > '/tmp/probe'",
    "double-quoted-variable-target": 'S=/tmp/probe; printf x > "$S"',
}

DENIED = {
    "sed-in-place": "sed -i '' 's/a/b/' src/Main.kt",
    "perl-in-place": "perl -pi -e 's/a/b/' README.md",
    "relative-redirect": "cat > settings.gradle.kts <<'EOF'\nx\nEOF",
    "repository-path": "cat > protocol/src/Record.kt <<'EOF'\nx\nEOF",
    "append-home-file": f"cd {HOME}/.claude/memory && printf '%s\\n' '- x' >> MEMORY.md",
    "absolute-home": f"echo x > {HOME}/notes.md",
    "cd-back-to-repo": f"cd {SCRATCH} && ls; cd {REPO} && echo x > go.mod",
    "tee-relative": "make profile | tee profile.txt",
    "unknown-variable": "echo x > $OUT/file.txt",
    "pwd-in-repo": "cat > $PWD/.issue.md <<EOF\nx\nEOF",
    "python-path-write": "python3 - <<'EOF'\nfrom pathlib import Path\nPath('ship.py').write_text('x')\nEOF",
    # Review findings on PR #188: a quoted target and a subshell cd must not hide a write.
    "quoted-target-with-space": 'printf x > "src/my file.txt"',
    "single-quoted-target": "printf x > 'src/my file.txt'",
    "tee-quoted-target": 'make profile | tee "profile out.txt"',
    "subshell-cd-does-not-leak": "(cd /tmp && printf x > probe); printf x > src/main.py",
    "command-substitution-cd-does-not-leak": "echo $(cd /tmp; pwd) > out.txt",
    # Second review round: every tee operand, per-invocation Python cwd, nested shells.
    "tee-second-operand": "printf x | tee /tmp/log src/main.py",
    "second-python-in-repo": (
        "cd /tmp && python3 -c \"print('ok')\"; "
        f"cd {REPO} && python3 -c \"open('src/main.py', 'w').write('x')\""
    ),
    "bash-c-in-place": "bash -c \"sed -i 's/a/b/' src/x.kt\"",
    "bash-heredoc-redirect": "bash <<'EOF'\necho x > src/x.kt\nEOF",
    "python-redirect-to-repo": "python3 gen.py > src/generated.py",
    "sed-long-in-place": "sed --in-place 's/a/b/' src/x.kt",
    # Third review round: command positions and substitutions inside double quotes.
    "cd-as-printf-argument": "printf '%s\\n' cd /tmp; printf x > src/main.py",
    "assignment-as-echo-argument": "echo OUT=/tmp; printf x > $OUT/y",
    "quoted-substitution-write": 'printf "%s" "$(printf x > src/main.py)"',
    "quoted-backtick-write": 'echo "`printf x > src/main.py`"',
    "backtick-write": "echo `printf x > src/main.py`",
    "sudo-in-place": "sudo sed -i 's/a/b/' src/x.kt",
    "xargs-in-place": "git ls-files | xargs -0 sed -i 's/a/b/'",
    "assignment-prefixed-tee": "printf x | LC_ALL=C tee src/x.kt",
    # Fourth review round: assignment substitutions, expanding heredocs, comments.
    "assignment-substitution-write": "result=$(printf changed > probe.txt)",
    "unquoted-heredoc-substitution": "cat <<EOF\n$(printf changed > probe.txt)\nEOF",
    "redirect-before-comment": "printf x > src/x.kt # done",
    "here-string-then-repo-write": 'grep -c x <<< "$v"\nprintf x > src/x.kt',
    # Issue #189: single quotes stop expansion, so these name literal repository paths.
    "single-quoted-variable-target": "S=/tmp/probe; printf x > '$S'",
    "single-quoted-tilde-target": "printf x > '~/notes.md'",
    "single-quoted-spaced-variable-target": "S=/tmp; printf x > '$S/a b'",
    "single-quoted-variable-assignment": "D='$TMPDIR'; printf x > $D/f",
    "python-object-write": (
        f"cd {REPO}/ci && python3 - <<'EOF'\nfrom pathlib import Path\n"
        "p = Path('ship.py')\ns = p.read_text()\np.write_text(s)\nEOF"
    ),
}


def decide(command: str, cwd: str = REPO, tool: str = "Bash") -> dict[str, object] | None:
    event = {"tool_name": tool, "tool_input": {"command": command}, "cwd": cwd}
    return guard.decide(event, {"HOME": HOME, "TMPDIR": "/var/folders/xy/T/"})


@pytest.mark.parametrize("case", sorted(ALLOWED))
def test_allows_temporary_and_read_only_commands(case: str) -> None:
    cwd = "/tmp/run" if case == "pwd-in-temp-cwd" else REPO  # noqa: S108 - a path to classify
    assert decide(ALLOWED[case], cwd) is None


@pytest.mark.parametrize("case", sorted(DENIED))
def test_denies_repository_rewrites(case: str) -> None:
    decision = decide(DENIED[case])
    assert decision is not None
    output = cast("dict[str, object]", decision["hookSpecificOutput"])
    assert output["permissionDecision"] == "deny"
    assert "Edit or Write" in str(output["permissionDecisionReason"])


def test_relative_redirect_follows_the_host_working_directory() -> None:
    assert decide("echo x > out.txt", cwd=SCRATCH) is None
    assert decide("echo x > out.txt", cwd=REPO) is not None


def test_reason_names_the_resolved_path() -> None:
    decision = decide("cd sub && echo x > f.txt")
    assert decision is not None
    assert "/work/repo/sub/f.txt" in json.dumps(decision)


def test_quoted_and_subshell_targets_resolve_to_the_real_path() -> None:
    quoted = decide('printf x > "src/my file.txt"')
    assert quoted is not None
    assert "/work/repo/src/my file.txt" in json.dumps(quoted)
    leaked = decide("(cd /tmp && printf x > probe); printf x > src/main.py")
    assert leaked is not None
    assert "/work/repo/src/main.py" in json.dumps(leaked)


def test_ignores_other_tools() -> None:
    assert decide("sed -i s/a/b/ x", tool="Edit") is None


def test_script_reads_the_event_from_stdin() -> None:
    event = {"tool_name": "Bash", "tool_input": {"command": "sed -i s/a/b/ x"}, "cwd": REPO}
    result = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    quiet = subprocess.run(
        [sys.executable, str(HOOK)], input="not json", capture_output=True, text=True, check=True
    )
    assert quiet.stdout == ""
