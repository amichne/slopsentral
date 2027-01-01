"""Every harness receives identical instruction context.

Claude Code, Codex, and GitHub Copilot run hooks/inject-instruction-context.py at SessionStart;
Pi and Amp load hooks/instruction-context.mjs in process. For the same plugin, environment,
and user file, both must produce the same context text and the same warning.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
# The injector reads the plugin that holds it, so each plugin gets its own copy.
INJECTOR = ROOT / "source/hooks/inject-instruction-context.py"
LOADER = ROOT / "source/hooks/pi/instruction-context.mjs"
POLICY = "# Agent Conduct\n\nLead with the result.\n\n"
NODE: str | None = shutil.which("node")

pytestmark: pytest.MarkDecorator = pytest.mark.skipif(NODE is None, reason="Node.js unavailable")


def python_output(plugin: Path, env: dict[str, str]) -> dict[str, Any]:
    event = {"hook_event_name": "SessionStart", "source": "startup", "session_id": "s"}
    result = subprocess.run(
        [
            sys.executable,
            str(plugin / "hooks" / INJECTOR.name),
            *("--instruction", "agent-conduct", "--user-instructions"),
        ],
        input=json.dumps({**event, "transcript_path": None}),
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return json.loads(result.stdout)


def python_context(plugin: Path, env: dict[str, str]) -> tuple[str, str | None]:
    output = python_output(plugin, env)
    return output["hookSpecificOutput"]["additionalContext"], output.get("systemMessage")


def node_context(plugin: Path, env: dict[str, str]) -> tuple[str, str | None]:
    script = (
        f"import {{ loadInstructionContext }} from {json.dumps(LOADER.as_uri())};\n"
        f"const r = loadInstructionContext({json.dumps(str(plugin))}, "
        "['instructions/agent-conduct.md']);\n"
        "console.log(JSON.stringify({ text: r.blocks.join('\\n\\n'), warning: r.warning }));\n"
    )
    assert NODE is not None
    result = subprocess.run(
        [NODE, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    output = json.loads(result.stdout)
    return output["text"], output["warning"]


@pytest.fixture
def plugin(tmp_path: Path) -> Path:
    root = tmp_path / "plugin"
    (root / "instructions").mkdir(parents=True)
    (root / "hooks").mkdir()
    _ = shutil.copy(INJECTOR, root / "hooks" / INJECTOR.name)
    _ = (root / "instructions/agent-conduct.md").write_text(POLICY, encoding="utf-8")
    _ = (root / "instructions/context.json").write_text('{"userInstructions": true}\n')
    return root


def environment(tmp_path: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "SLOPSENTRAL_"))}
    env["HOME"] = str(tmp_path / "home")
    env.update(extra)
    return env


MARK = b"\xef\xbb\xbf"  # U+FEFF, the byte order mark.

# File content with characters at an edge that the languages' own trim functions treat differently.
EDGES: dict[str, bytes] = {
    "leading-mark": MARK + b"Rule.\n",
    "two-leading-marks": MARK + MARK + b"Rule.\n",
    "trailing-mark": b"Rule." + MARK,
    "space-before-mark": b" " + MARK + b"Rule.\n",
    "trailing-u0085": "Rule.\u0085".encode(),
    "trailing-u001c": b"Rule.\x1c",
    "trailing-u00a0": "Rule.\u00a0".encode(),
    "trailing-u2028": "Rule.\u2028".encode(),
}
ONLY_MARK = MARK

CASES: dict[str, bytes | None] = {
    **EDGES,
    "only-mark": ONLY_MARK,
    "no-user-file": None,
    "user-file": b"Merge personal pull requests once checks pass.\n",
    "multibyte": "Prefer élégance — and brevity.\n".encode(),
    "empty": b"  \n",
    "too-large": b"x" * (8 * 1024 + 1),
    "not-utf8": b"\xff\xfe",
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_command_and_in_process_hosts_agree(case: str, plugin: Path, tmp_path: Path) -> None:
    user = tmp_path / "personal.md"
    content = CASES[case]
    if content is not None:
        _ = user.write_bytes(content)
    env = environment(tmp_path, SLOPSENTRAL_USER_INSTRUCTIONS=str(user))
    expected = python_context(plugin, env)
    assert node_context(plugin, env) == expected
    assert expected[0].startswith("# Agent Conduct\n\nLead with the result.")


@pytest.mark.parametrize("case", sorted(EDGES))
def test_both_read_the_same_policy_text(case: str, plugin: Path, tmp_path: Path) -> None:
    _ = (plugin / "instructions/agent-conduct.md").write_bytes(EDGES[case])
    env = environment(tmp_path)
    assert node_context(plugin, env) == python_context(plugin, env)


def test_both_remove_the_same_characters_from_each_edge(tmp_path: Path) -> None:
    """Try every Unicode scalar value at the start of a text, at its end, and after a mark."""
    spec = importlib.util.spec_from_file_location("inject_instruction_context", INJECTOR)
    assert spec is not None
    assert spec.loader is not None
    injector = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = injector
    spec.loader.exec_module(injector)
    scalars = (chr(p) for p in range(0x110000) if not 0xD800 <= p <= 0xDFFF)
    removed: dict[str, list[int]] = {"start": [], "end": [], "marked": []}
    for c in scalars:
        for edge, content in (("start", f"{c}x"), ("end", f"x{c}"), ("marked", f"\ufeff{c}x")):
            text = injector.file_text(content.encode())
            assert text in ("x", content.removeprefix("\ufeff"))
            if text == "x":
                removed[edge].append(ord(c))
    script = tmp_path / "edges.mjs"
    _ = script.write_text(
        f"import {{ fileText }} from {json.dumps(LOADER.as_uri())};\n"
        "const removed = { start: [], end: [], marked: [] };\n"
        "for (let p = 0; p < 0x110000; p += 1) {\n"
        "  if (p >= 0xd800 && p <= 0xdfff) continue;\n"
        "  const c = String.fromCodePoint(p);\n"
        "  const contents = { start: `${c}x`, end: `x${c}`, marked: `\\ufeff${c}x` };\n"
        "  for (const [edge, content] of Object.entries(contents))\n"
        "    if (fileText(Buffer.from(content)) === 'x') removed[edge].push(p);\n"
        "}\n"
        "console.log(JSON.stringify(removed));\n",
        encoding="utf-8",
    )
    assert NODE is not None
    result = subprocess.run([NODE, str(script)], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == removed
    assert len(removed["end"]) == 25


def test_both_refuse_a_policy_that_is_only_a_mark(plugin: Path, tmp_path: Path) -> None:
    _ = (plugin / "instructions/agent-conduct.md").write_bytes(ONLY_MARK)
    env = environment(tmp_path)
    output = python_output(plugin, env)
    assert "INVALID_POLICY" in output.get("stopReason", ""), output
    with pytest.raises(subprocess.CalledProcessError) as refused:
        _ = node_context(plugin, env)
    assert "Instruction context unavailable: INVALID_POLICY" in refused.value.stderr


def test_both_default_to_the_same_xdg_and_home_locations(plugin: Path, tmp_path: Path) -> None:
    home_file = tmp_path / "home/.config/slopsentral/instructions.md"
    home_file.parent.mkdir(parents=True)
    _ = home_file.write_text("From HOME.\n")
    env = environment(tmp_path)
    assert node_context(plugin, env) == python_context(plugin, env)
    assert "From HOME." in python_context(plugin, env)[0]
    xdg = tmp_path / "xdg"
    (xdg / "slopsentral").mkdir(parents=True)
    _ = (xdg / "slopsentral/instructions.md").write_text("From XDG.\n")
    env = environment(tmp_path, XDG_CONFIG_HOME=str(xdg))
    assert node_context(plugin, env) == python_context(plugin, env)
    assert "From XDG." in python_context(plugin, env)[0]


def test_in_process_hosts_skip_the_user_file_without_the_plugin_opt_in(
    plugin: Path, tmp_path: Path
) -> None:
    (plugin / "instructions/context.json").unlink()
    user = tmp_path / "personal.md"
    _ = user.write_text("Private.\n")
    text, warning = node_context(
        plugin, environment(tmp_path, SLOPSENTRAL_USER_INSTRUCTIONS=str(user))
    )
    assert text == POLICY.strip()
    assert warning is None


# The heading and blank lines between the policy and the user text.
SEPARATOR_BYTES: int = len("\n\n## User instructions\n\n")


@pytest.mark.parametrize(
    ("policy", "user_text"),
    [
        # Under 10,000 characters and over 10,000 UTF-8 bytes: only a byte limit skips the file.
        ("# Agent Conduct\n\n" + "\N{GRINNING FACE}" * 1500, "x" * 3980),
        ("p" * 4000, "\N{LATIN SMALL LETTER E WITH ACUTE}" * 3500),
        # One ASCII byte over the limit.
        ("p" * 4000, "x" * (10_001 - 4000 - SEPARATOR_BYTES)),
    ],
    ids=["non-ascii-policy", "non-ascii-user-file", "one-byte-over"],
)
def test_both_skip_user_instructions_that_would_pass_the_context_limit(
    policy: str, user_text: str, plugin: Path, tmp_path: Path
) -> None:
    assert (
        len(policy.encode())
        < 10_000
        < len(policy.encode()) + SEPARATOR_BYTES + len(user_text.encode())
    )
    _ = (plugin / "instructions/agent-conduct.md").write_text(policy, encoding="utf-8")
    user = tmp_path / "personal.md"
    _ = user.write_text(user_text, encoding="utf-8")
    env = environment(tmp_path, SLOPSENTRAL_USER_INSTRUCTIONS=str(user))
    expected = python_context(plugin, env)
    assert node_context(plugin, env) == expected
    assert expected[0] == policy
    assert expected[1] is not None
    assert "CONTEXT_OVER_LIMIT" in expected[1]


def test_both_deliver_a_context_of_exactly_the_limit(plugin: Path, tmp_path: Path) -> None:
    policy = "p" * 4000
    _ = (plugin / "instructions/agent-conduct.md").write_text(policy, encoding="utf-8")
    user = tmp_path / "personal.md"
    _ = user.write_text("x" * (10_000 - 4000 - SEPARATOR_BYTES))
    env = environment(tmp_path, SLOPSENTRAL_USER_INSTRUCTIONS=str(user))
    expected = python_context(plugin, env)
    assert node_context(plugin, env) == expected
    assert len(expected[0].encode()) == 10_000
    assert expected[1] is None


@pytest.mark.parametrize(
    "length",
    [5_974, 5_976, 5_977],
    ids=["under-the-limit", "at-the-limit", "one-byte-over"],
)
def test_the_mark_does_not_count_toward_the_context_limit(
    length: int, plugin: Path, tmp_path: Path
) -> None:
    policy = "p" * 4000
    delivered = len(policy) + SEPARATOR_BYTES + length <= 10_000
    _ = (plugin / "instructions/agent-conduct.md").write_text(policy, encoding="utf-8")
    user = tmp_path / "personal.md"
    _ = user.write_bytes(MARK + b"x" * length)
    env = environment(tmp_path, SLOPSENTRAL_USER_INSTRUCTIONS=str(user))
    text, warning = python_context(plugin, env)
    assert node_context(plugin, env) == (text, warning)
    assert (warning is None) is delivered
    assert text.endswith("x" * length) is delivered


def test_both_refuse_a_bundled_policy_over_the_limit(plugin: Path, tmp_path: Path) -> None:
    # 5,001 characters and 10,002 UTF-8 bytes.
    policy = "\N{LATIN SMALL LETTER E WITH ACUTE}" * 5001
    _ = (plugin / "instructions/agent-conduct.md").write_text(policy, encoding="utf-8")
    env = environment(tmp_path)
    output = python_output(plugin, env)
    assert output["continue"] is False
    assert "CONTEXT_TOO_LARGE" in output["stopReason"]
    with pytest.raises(subprocess.CalledProcessError) as refused:
        _ = node_context(plugin, env)
    assert "Instruction context unavailable: CONTEXT_TOO_LARGE" in refused.value.stderr
