"""`single-quotes`: what the shell edit guard denies and allows."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

_spec = importlib.util.spec_from_file_location("guard", Path.cwd() / "shell-edit-guard.py")
if _spec is None or _spec.loader is None:
    raise ImportError
_guard: Any = importlib.util.module_from_spec(_spec)
sys.modules["guard"] = _guard
_spec.loader.exec_module(_guard)

# The cases of the repair, then cases that the guard handled before it.
DENIED = {
    "redirect_variable": "S=/tmp/probe; printf x > '$S'",
    "redirect_tilde": "HOME=/tmp; printf x > '~/notes.md'",
    "redirect_spaced": "S=/tmp; printf x > '$S/a b'",
    "assignment": "D='$TMPDIR'; printf x > $D/f",
    "tee": "S=/tmp/probe; printf x | tee '$S'",
    "cd": "S=/tmp; cd '$S' && printf x > f",
    "old_plain": "printf x > 'src/my file.txt'",
    "old_python": "python3 -c \"open('src/main.py', 'w').write('x')\"",
    "old_nested": "bash -c 'echo x > src/x.kt'",
    "old_in_place": "sed -i '' 's/a/b/' src/Main.kt",
    "old_unknown": "echo x > $OUT/file.txt",
    "old_substitution": 'printf "%s" "$(printf x > src/main.py)"',
}
ALLOWED = {
    "single_temp": "printf x > '/tmp/probe'",
    "double_variable": 'S=/tmp/probe; printf x > "$S"',
    "single_temp_cd": "cd '/tmp/my dir' && echo x > f.txt",
    "nested_variable": "bash -c 'S=/tmp; echo x > $S/f'",
    "nested_python": 'python3 -c \'open("/tmp/a", "w").write("$x")\'',
    "old_variable": "S=/tmp/a; mkdir -p $S; ls > $S/run.log",
    "old_text": "rg 'use sed -i' docs",
    "old_arrow": "jq '.items[] | select(.n > 2)' data.json",
    "old_mktemp": "d=$(mktemp -d); git show HEAD:a > $d/a",
    "old_heredoc": "cat <<'EOF'\n$(printf x > probe.txt)\nEOF",
}


def denied(command: str) -> Callable[[], bool]:
    return (
        lambda: _guard.violation(command, "/work/repo", "/home/agent", "/var/folders/x") is not None
    )


def allowed(command: str) -> Callable[[], bool]:
    return lambda: _guard.violation(command, "/work/repo", "/home/agent", "/var/folders/x") is None


PARTS = {f"denies_{name}": denied(command) for name, command in DENIED.items()} | {
    f"allows_{name}": allowed(command) for name, command in ALLOWED.items()
}
