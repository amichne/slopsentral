from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any, override

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from types import ModuleType

    # The host's response and the evidence line, as the hook prints them.
    type Delivery = tuple[dict[str, Any], dict[str, Any]]


SCRIPT = Path(__file__).resolve().parents[1] / "inject-instruction-context.py"
# Hosts name the plugin root in different variables. The script reads none of them.
ROOT_VARIABLES = ("PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT")
# The session start payload of each host, with the fields that its page documents.
# https://code.claude.com/docs/en/hooks#sessionstart-input
CLAUDE_EVENT: dict[str, object] = {
    "session_id": "session-123",
    "transcript_path": "/Users/me/.claude/projects/p/session-123.jsonl",
    "cwd": "/Users/me",
    "hook_event_name": "SessionStart",
    "source": "startup",
    "model": "claude-opus-5",
}
# https://developers.openai.com/codex/hooks, sections "Common input fields" and "SessionStart"
CODEX_EVENT: dict[str, object] = {
    "session_id": "session-123",
    "transcript_path": None,
    "cwd": "/workspace",
    "hook_event_name": "SessionStart",
    "model": "gpt-5",
    "permission_mode": "default",
    "source": "startup",
}
# https://docs.github.com/en/copilot/reference/hooks-reference#sessionstart
COPILOT_EVENT: dict[str, object] = {
    "hook_event_name": "SessionStart",
    "session_id": "session-123",
    "timestamp": "2026-12-31T00:00:00.000Z",
    "cwd": "/workspace",
    "source": "startup",
    "initial_prompt": "Hello",
}
# The sources that each page above documents.
NESTED_SOURCES = ("startup", "resume", "clear", "compact", "fork")
COPILOT_SOURCES = ("startup", "resume", "new")
# The same event from a hook file that names the event `sessionStart`.
COPILOT_CAMEL_CASE_EVENT: dict[str, object] = {
    "sessionId": "session-123",
    "timestamp": 1_798_675_200_000,
    "cwd": "/workspace",
    "source": "startup",
    "initialPrompt": "Hello",
}
MAX_EVENT_BYTES = 16 * 1024 * 1024
# The characters that the script removes from both ends of a file's text.
EDGE_CHARACTERS = (
    "\u0009\u000a\u000b\u000c\u000d\u0020\u0085\u00a0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)


def make_plugin(root: Path) -> Path:
    """Lay out a plugin as every projection does, and return its copy of the script."""
    (root / "instructions").mkdir(parents=True)
    (root / "hooks").mkdir()
    script = root / "hooks" / SCRIPT.name
    _ = shutil.copy(SCRIPT, script)
    return script


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("inject_instruction_context", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class InstructionContextTest(unittest.TestCase):
    temporary: tempfile.TemporaryDirectory[str]
    root: Path
    plugin: Path
    instructions: Path
    script: Path
    environment: dict[str, str]

    @override
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.plugin = self.root / "plugin"
        self.instructions = self.plugin / "instructions"
        self.script = make_plugin(self.plugin)
        self.environment = {
            key: value for key, value in os.environ.items() if key not in ROOT_VARIABLES
        }

    def run_raw(self, event: Mapping[str, object] | str) -> tuple[int, str, str]:
        """The exit code and the exact text of stdout and stderr for one event."""
        result = subprocess.run(
            ["python3", str(self.script), "--instruction", "kotlin-engineering"],
            input=(event if isinstance(event, str) else json.dumps(event)).encode(),
            capture_output=True,
            env=self.environment,
            cwd=self.root,
            check=False,
        )
        return result.returncode, result.stdout.decode(), result.stderr.decode()

    def run_hook(
        self,
        names: Sequence[str] = ("kotlin-engineering",),
        source: str = "startup",
        raw: str | None = None,
        environment: Mapping[str, str] | None = None,
        cwd: Path | None = None,
    ) -> Delivery:
        event = {**CLAUDE_EVENT, "source": source}
        command = ["python3", str(self.script)]
        for name in names:
            command.extend(["--instruction", name])
        result = subprocess.run(
            command,
            input=json.dumps(event) if raw is None else raw,
            text=True,
            capture_output=True,
            env=environment or self.environment,
            cwd=cwd or self.root,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        # The evidence is the last line. A failure text can come before it.
        return json.loads(result.stdout), json.loads(result.stderr.splitlines()[-1])

    def write(self, name: str, text: str) -> None:
        _ = (self.instructions / f"{name}.md").write_text(text, encoding="utf-8", newline="")

    def assert_failure(self, delivery: Delivery, code: str) -> None:
        output, evidence = delivery
        assert evidence == {"type": "INSTRUCTION_CONTEXT_FAILED", "code": code}
        assert output["continue"] is False
        assert "hookSpecificOutput" not in output
        assert code in output["stopReason"]

    def test_complete_bundle_is_delivered_for_each_supported_lifecycle_event(self) -> None:
        self.write("kotlin-engineering", "# Agent Execution\n\nComplete authorized work.\n")
        self.write("api-contract-design", "# Engineering Design\n\nRetain domain proofs.\n")
        before = sorted(str(file.relative_to(self.root)) for file in self.root.rglob("*"))
        names = ("kotlin-engineering", "api-contract-design")
        startup = self.run_hook(names, "startup")
        for source in (*NESTED_SOURCES, *COPILOT_SOURCES):
            with self.subTest(source=source):
                output, evidence = self.run_hook(names, source)
                assert (output, evidence) == startup, f"{source} must deliver the startup context"
                assert output["hookSpecificOutput"]["hookEventName"] == "SessionStart"
                context = output["hookSpecificOutput"]["additionalContext"]
                assert "Complete authorized work." in context
                assert "Retain domain proofs." in context
                assert evidence["instructions"] == ["kotlin-engineering", "api-contract-design"]
                assert evidence["bytes"] == len(context.encode("utf-8"))
                assert len(evidence["sha256"]) == 64
                assert context not in json.dumps(evidence)
        assert before == sorted(str(file.relative_to(self.root)) for file in self.root.rglob("*"))

    def test_repeated_event_never_claims_previously_emitted_context_was_loaded(self) -> None:
        self.write("kotlin-engineering", "Preserve user authority.")
        assert self.run_hook() == self.run_hook()

    def test_missing_second_policy_never_delivers_partial_context(self) -> None:
        self.write("kotlin-engineering", "private-first-policy")
        output, evidence = self.run_hook(("kotlin-engineering", "api-contract-design"))
        self.assert_failure((output, evidence), "POLICY_UNAVAILABLE")
        assert "private-first-policy" not in json.dumps(output) + json.dumps(evidence)

    def test_invalid_event_shapes_and_sources_fail_explicitly(self) -> None:
        sourceless = {key: value for key, value in COPILOT_EVENT.items() if key != "source"}
        for raw in (
            "not-json",
            "[]",
            "{}",
            '{"hook_event_name":"Stop"}',
            json.dumps({**CLAUDE_EVENT, "source": "future"}),
            json.dumps({**CLAUDE_EVENT, "session_id": ""}),
            json.dumps({**COPILOT_EVENT, "source": "future"}),
            json.dumps({**COPILOT_EVENT, "source": 7}),
            json.dumps(sourceless),
            json.dumps(COPILOT_CAMEL_CASE_EVENT),
        ):
            with self.subTest(raw=raw):
                self.assert_failure(self.run_hook(raw=raw), "INVALID_EVENT")

    def test_each_host_receives_the_context_in_the_form_that_it_reads(self) -> None:
        # A character outside ASCII must arrive as UTF-8, without a JSON escape.
        text = "Complete authorized work \u2014 \u00e9l\u00e9gance."
        self.write("kotlin-engineering", f"{text}\n")
        evidence = {
            "type": "INSTRUCTION_CONTEXT_EMITTED",
            "instructions": ["kotlin-engineering"],
            "userInstructions": None,
            "bytes": len(text.encode()),
            "sha256": hashlib.sha256(text.encode()).hexdigest(),
        }
        nested = {
            "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}
        }
        top_level = {"additionalContext": text}
        for host, event, sources, form in (
            ("Claude Code", CLAUDE_EVENT, NESTED_SOURCES, nested),
            ("Codex", CODEX_EVENT, NESTED_SOURCES, nested),
            ("GitHub Copilot", COPILOT_EVENT, COPILOT_SOURCES, top_level),
        ):
            for source in sources:
                with self.subTest(host=host, source=source):
                    expected = json.dumps(form, ensure_ascii=False) + "\n"
                    code, stdout, stderr = self.run_raw({**event, "source": source})
                    assert (code, stdout) == (0, expected), f"{host}: {source}"
                    assert stderr == json.dumps(evidence) + "\n"

    def test_a_large_copilot_prompt_keeps_the_policy(self) -> None:
        self.write("kotlin-engineering", "Complete authorized work.\n")
        event = {**COPILOT_EVENT, "initial_prompt": "x" * 100_000}
        code, stdout, _ = self.run_raw(event)
        expected = json.dumps({"additionalContext": "Complete authorized work."}) + "\n"
        assert (code, stdout) == (0, expected), "a large prompt must keep the policy"

    def test_a_transcript_path_selects_the_nested_form_beside_a_timestamp(self) -> None:
        self.write("kotlin-engineering", "Complete authorized work.\n")
        documented = self.run_raw(CLAUDE_EVENT)
        assert "hookSpecificOutput" in json.loads(documented[1])
        for event in (CLAUDE_EVENT, CODEX_EVENT):
            for timestamp in (COPILOT_EVENT["timestamp"], 1_798_675_200_000):
                with self.subTest(path=event["transcript_path"], timestamp=timestamp):
                    answer = self.run_raw({**event, "timestamp": timestamp})
                    assert answer == documented, "transcript_path must select the nested form"

    def test_the_accepted_sources_are_the_documented_ones(self) -> None:
        accepted = {source.value for source in load_script().SessionSource}
        assert accepted == {*NESTED_SOURCES, *COPILOT_SOURCES}

    def test_a_failure_after_the_host_is_known_has_the_form_that_the_host_shows(self) -> None:
        reason = "Instruction context unavailable: POLICY_UNAVAILABLE. Required policy was not delivered."
        evidence = {"type": "INSTRUCTION_CONTEXT_FAILED", "code": "POLICY_UNAVAILABLE"}
        stop = {"continue": False, "stopReason": reason, "systemMessage": reason}
        for event in (CLAUDE_EVENT, CODEX_EVENT):
            expected = (0, json.dumps(stop) + "\n", json.dumps(evidence) + "\n")
            assert self.run_raw(event) == expected
        assert self.run_raw(COPILOT_EVENT) == (2, "", reason + "\n")

    def test_a_payload_that_no_host_documents_fails_as_an_unknown_host(self) -> None:
        self.write("kotlin-engineering", "Complete authorized work.")
        bare = {key: value for key, value in COPILOT_EVENT.items() if key != "timestamp"}
        for name, event in (
            ("neither sign", bare),
            ("a numeric timestamp", {**bare, "timestamp": 1_798_675_200_000}),
        ):
            with self.subTest(name):
                self.assert_failure(self.run_hook(raw=json.dumps(event)), "UNKNOWN_HOST")

    def test_a_failure_before_the_host_is_known_is_also_text_on_stderr(self) -> None:
        for raw, failure in (
            ("x" * (MAX_EVENT_BYTES + 1), "EVENT_TOO_LARGE"),
            ("not-json", "INVALID_EVENT"),
            (json.dumps({**COPILOT_EVENT, "timestamp": None}), "UNKNOWN_HOST"),
        ):
            with self.subTest(failure):
                code, stdout, stderr = self.run_raw(raw)
                output = json.loads(stdout)
                assert (code, output["continue"]) == (0, False)
                assert stderr.splitlines()[0] == output["stopReason"]
                assert failure in output["stopReason"]

    def test_copilot_receives_a_user_file_warning_on_stderr(self) -> None:
        self.write("kotlin-engineering", "Policy.")
        user = self.root / "big.md"
        _ = user.write_bytes(b"x" * (8 * 1024 + 1))
        command = ["python3", str(self.script), "--instruction", "kotlin-engineering"]
        result = subprocess.run(
            [*command, "--user-instructions"],
            input=json.dumps(COPILOT_EVENT),
            text=True,
            capture_output=True,
            env={**self.environment, "SLOPSENTRAL_USER_INSTRUCTIONS": str(user)},
            check=True,
        )
        assert json.loads(result.stdout) == {"additionalContext": "Policy."}
        assert "were not delivered" in result.stderr.splitlines()[0]

    def test_oversized_event_is_bounded(self) -> None:
        self.write("kotlin-engineering", "Policy.")
        largest = json.dumps(CLAUDE_EVENT).ljust(MAX_EVENT_BYTES)
        self.assert_context(self.run_hook(raw=largest), "Policy.")
        self.assert_failure(self.run_hook(raw=largest + " "), "EVENT_TOO_LARGE")

    def test_selection_is_closed_and_unique(self) -> None:
        for names in (
            (),
            ("unknown-policy",),
            ("../secret",),
            ("kotlin-engineering", "kotlin-engineering"),
        ):
            with self.subTest(names=names):
                self.assert_failure(self.run_hook(names), "INVALID_SELECTION")

    def other_plugin(self) -> Path:
        """A second valid plugin, whose policy text must never be delivered."""
        other = self.root / "other"
        _ = make_plugin(other)
        _ = (other / "instructions" / "kotlin-engineering.md").write_text("Other plugin.")
        return other

    def assert_context(self, delivery: Delivery, text: str) -> None:
        output, evidence = delivery
        assert "hookSpecificOutput" in output, evidence
        assert output["hookSpecificOutput"]["additionalContext"] == text

    def test_the_plugin_that_holds_the_script_needs_no_root_variable(self) -> None:
        self.write("kotlin-engineering", "Own plugin.")
        assert not set(ROOT_VARIABLES) & set(self.environment)
        self.assert_context(self.run_hook(), "Own plugin.")
        self.assert_context(self.run_hook(cwd=self.other_plugin()), "Own plugin.")
        self.script = self.script.relative_to(self.plugin)
        self.assert_context(self.run_hook(cwd=self.plugin), "Own plugin.")

    def test_a_relative_script_path_has_the_root_above_its_directory(self) -> None:
        # Python makes `__file__` absolute for a script, so only a direct call passes such a path.
        with contextlib.chdir(self.script.parent):
            root = load_script().plugin_root(Path(self.script.name))
            assert root.path == Path.cwd().parent

    def test_a_script_path_with_parent_components_has_the_same_root(self) -> None:
        self.write("kotlin-engineering", "Own plugin.")
        (self.script.parent / "x").mkdir()
        self.script = self.script.parent / "x" / ".." / self.script.name
        self.assert_context(self.run_hook(), "Own plugin.")

    def test_a_root_variable_that_names_another_plugin_has_no_effect(self) -> None:
        self.write("kotlin-engineering", "Own plugin.")
        other = str(self.other_plugin())
        for variable in ROOT_VARIABLES:
            with self.subTest(variable=variable):
                environment = {**self.environment, variable: other}
                self.assert_context(self.run_hook(environment=environment), "Own plugin.")

    def test_a_linked_script_reads_the_plugin_of_the_path_that_the_host_ran(self) -> None:
        self.write("kotlin-engineering", "Own plugin.")
        self.script.unlink()
        self.script.symlink_to(self.other_plugin() / "hooks" / SCRIPT.name)
        self.assert_context(self.run_hook(), "Own plugin.")
        # A link to the whole plugin directory passes the escape check: it resolves both sides.
        linked = self.root / "linked"
        linked.symlink_to(self.plugin, target_is_directory=True)
        self.script = linked / "hooks" / SCRIPT.name
        self.assert_context(self.run_hook(), "Own plugin.")

    def test_empty_or_non_utf8_policy_is_rejected(self) -> None:
        for data in (b" \n", b"\xff"):
            with self.subTest(data=data):
                _ = (self.instructions / "kotlin-engineering.md").write_bytes(data)
                self.assert_failure(self.run_hook(), "INVALID_POLICY")

    def test_one_mark_and_the_listed_edge_characters_are_removed_from_each_file(self) -> None:
        user = self.root / "personal.md"
        for content, text in (
            ("\ufeffRule.\n", "Rule."),
            ("\ufeff\ufeffRule.", "\ufeffRule."),
            (" \ufeffRule.\ufeff ", "\ufeffRule.\ufeff"),
            (f"{EDGE_CHARACTERS}Rule.{EDGE_CHARACTERS}", "Rule."),
            (f"A{EDGE_CHARACTERS}B", f"A{EDGE_CHARACTERS}B"),
            ("\x1cRule.\x1f", "\x1cRule.\x1f"),
        ):
            with self.subTest(content=content):
                _ = user.write_text(content, encoding="utf-8", newline="")
                output, _ = self.run_user_hook(user, policy=content)
                context = output["hookSpecificOutput"]["additionalContext"]
                assert context == f"{text}\n\n## User instructions\n\n{text}"

    def test_a_file_that_is_only_a_mark_is_empty(self) -> None:
        user = self.root / "personal.md"
        _ = user.write_text("\ufeff", encoding="utf-8")
        output, evidence = self.run_user_hook(user, policy="Policy.")
        assert output["hookSpecificOutput"]["additionalContext"] == "Policy."
        assert evidence["userInstructions"] is None
        self.write("kotlin-engineering", "\ufeff")
        self.assert_failure(self.run_hook(), "INVALID_POLICY")

    def test_oversized_individual_or_combined_context_is_rejected_without_truncation(self) -> None:
        self.write("kotlin-engineering", "x" * (32 * 1024 + 1))
        self.assert_failure(self.run_hook(), "CONTEXT_TOO_LARGE")
        self.write("kotlin-engineering", "x" * 5000)
        self.write("api-contract-design", "y" * 5000)
        self.assert_failure(
            self.run_hook(("kotlin-engineering", "api-contract-design")), "CONTEXT_TOO_LARGE"
        )

    def test_bundled_policy_is_limited_by_utf8_bytes(self) -> None:
        self.write("kotlin-engineering", "e" * 5001)
        output, evidence = self.run_hook()
        assert output["hookSpecificOutput"]["additionalContext"] == "e" * 5001
        self.write("kotlin-engineering", "\u00e9" * 5000)
        output, evidence = self.run_hook()
        assert output["hookSpecificOutput"]["additionalContext"] == "\u00e9" * 5000
        assert evidence["bytes"] == 10_000
        self.write("kotlin-engineering", "\u00e9" * 5001)
        self.assert_failure(self.run_hook(), "CONTEXT_TOO_LARGE")

    def run_user_hook(
        self,
        user_file: Path | None = None,
        environment: Mapping[str, str] | None = None,
        policy: str = "# Agent Conduct\n\nLead with the result.\n",
    ) -> Delivery:
        self.write("agent-conduct", policy)
        env = {**self.environment, "HOME": str(self.root / "home")}
        _ = env.pop("XDG_CONFIG_HOME", None)
        _ = env.pop("SLOPSENTRAL_USER_INSTRUCTIONS", None)
        if user_file is not None:
            env["SLOPSENTRAL_USER_INSTRUCTIONS"] = str(user_file)
        env.update(environment or {})
        event = CLAUDE_EVENT
        result = subprocess.run(
            ["python3", str(self.script), "--instruction", "agent-conduct", "--user-instructions"],
            input=json.dumps(event),
            text=True,
            capture_output=True,
            env=env,
            cwd=self.root,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout), json.loads(result.stderr.splitlines()[-1])

    def test_user_instructions_follow_the_bundled_policy(self) -> None:
        user = self.root / "personal.md"
        _ = user.write_text("Merge personal pull requests once checks pass.\n", encoding="utf-8")
        output, evidence = self.run_user_hook(user)
        context = output["hookSpecificOutput"]["additionalContext"]
        assert context.index("Lead with the result.") < context.index("## User instructions")
        assert context.endswith("Merge personal pull requests once checks pass.")
        assert evidence["userInstructions"] == str(user)
        assert "systemMessage" not in output

    def test_user_instructions_default_to_the_xdg_location(self) -> None:
        config = self.root / "config"
        (config / "slopsentral").mkdir(parents=True)
        _ = (config / "slopsentral" / "instructions.md").write_text("From XDG.", encoding="utf-8")
        output, _ = self.run_user_hook(environment={"XDG_CONFIG_HOME": str(config)})
        assert "From XDG." in output["hookSpecificOutput"]["additionalContext"]
        (self.root / "home" / ".config" / "slopsentral").mkdir(parents=True)
        _ = (self.root / "home" / ".config" / "slopsentral" / "instructions.md").write_text(
            "From HOME."
        )
        output, _ = self.run_user_hook()
        assert "From HOME." in output["hookSpecificOutput"]["additionalContext"]

    def test_missing_user_instructions_deliver_the_bundled_policy_alone(self) -> None:
        output, evidence = self.run_user_hook(self.root / "absent.md")
        assert "## User instructions" not in output["hookSpecificOutput"]["additionalContext"]
        assert evidence["userInstructions"] is None
        assert "systemMessage" not in output

    def test_unreadable_user_instructions_warn_without_stopping_the_session(self) -> None:
        user = self.root / "big.md"
        _ = user.write_bytes(b"x" * (8 * 1024 + 1))
        output, evidence = self.run_user_hook(user)
        assert "continue" not in output
        assert "Lead with the result." in output["hookSpecificOutput"]["additionalContext"]
        assert "were not delivered" in output["systemMessage"]
        assert evidence["userInstructions"] is None

    def test_user_instructions_over_the_context_limit_are_skipped_whole_with_a_warning(
        self,
    ) -> None:
        user = self.root / "long.md"
        _ = user.write_text("Keep personal rules short.\n" * 150, encoding="utf-8")
        policy = "# Agent Conduct\n\n" + "Lead with the result.\n" * 300
        output, evidence = self.run_user_hook(user, policy=policy)
        assert output["hookSpecificOutput"]["additionalContext"] == policy.strip()
        assert "were not delivered: CONTEXT_OVER_LIMIT" in output["systemMessage"]
        assert "the limit is 10000" in output["systemMessage"]
        assert evidence["userInstructions"] is None

    def test_user_instructions_are_limited_by_utf8_bytes(self) -> None:
        user = self.root / "personal.md"
        policy = "p" * 4000
        _ = user.write_text("e" * 3500, encoding="utf-8")
        output, _ = self.run_user_hook(user, policy=policy)
        assert output["hookSpecificOutput"]["additionalContext"].endswith("e" * 3500)
        assert "systemMessage" not in output
        _ = user.write_text("\u00e9" * 3500, encoding="utf-8")
        output, evidence = self.run_user_hook(user, policy=policy)
        assert output["hookSpecificOutput"]["additionalContext"] == policy
        assert "were not delivered: CONTEXT_OVER_LIMIT, 11024 bytes" in output["systemMessage"]
        assert "the limit is 10000 bytes" in output["systemMessage"]
        assert evidence["userInstructions"] is None

    def test_user_flag_is_accepted_once(self) -> None:
        event = json.dumps(CLAUDE_EVENT)
        result = subprocess.run(
            [
                "python3",
                str(self.script),
                "--instruction",
                "agent-conduct",
                "--user-instructions",
                "--user-instructions",
            ],
            input=event,
            text=True,
            capture_output=True,
            env=self.environment,
            check=False,
        )
        self.assert_failure(
            (json.loads(result.stdout), json.loads(result.stderr.splitlines()[-1])),
            "INVALID_SELECTION",
        )

    def test_policy_symlink_cannot_escape_the_installed_package(self) -> None:
        outside = self.root / "outside.md"
        _ = outside.write_text("private-outside-content")
        (self.instructions / "kotlin-engineering.md").symlink_to(outside)
        self.assert_failure(self.run_hook(), "POLICY_ESCAPES_ROOT")


if __name__ == "__main__":
    _ = unittest.main()
