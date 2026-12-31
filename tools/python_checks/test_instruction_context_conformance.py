"""Every harness receives identical instruction context.

Claude Code and Codex run hooks/inject-instruction-context.py at SessionStart; Pi and
Amp load hooks/instruction-context.mjs in process. For the same plugin, environment,
and user file, both must produce the same context text and the same warning.
"""

from __future__ import annotations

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
        input=json.dumps(event),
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


CASES = {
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
