from __future__ import annotations

import json
import os
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import TypedDict, override

SCRIPT = Path(__file__).resolve().parents[1] / "issue_backend"


class ProviderCommand(TypedDict):
    """One line that the provider double records."""

    executable: str
    arguments: list[str]


class IssueBackendCliTest(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary_directory.cleanup)
        self.bin_directory = Path(self._temporary_directory.name)
        self.log_path = self.bin_directory / "provider-commands.jsonl"
        self.environment = {
            **os.environ,
            "PATH": f"{self.bin_directory}{os.pathsep}{os.environ['PATH']}",
            "ISSUE_BACKEND_TEST_LOG": str(self.log_path),
        }
        self._write_provider_double("acli")
        self._write_provider_double("gh")

    def _write_provider_double(self, name: str) -> None:
        path = self.bin_directory / name
        _ = path.write_text(
            textwrap.dedent(
                """\
                #!/usr/bin/env python3
                import json
                import os
                from pathlib import Path
                import sys

                log_path = Path(os.environ["ISSUE_BACKEND_TEST_LOG"])
                with log_path.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps({"executable": Path(sys.argv[0]).name, "arguments": sys.argv[1:]}) + "\\n")

                arguments = sys.argv[1:]
                if Path(sys.argv[0]).name == "acli":
                    if arguments[:4] == ["jira", "workitem", "view", "TASK-42"]:
                        print(os.environ["ISSUE_BACKEND_TEST_ACLI_VIEW"])
                    elif arguments[:4] == ["jira", "workitem", "link", "list"]:
                        print(os.environ["ISSUE_BACKEND_TEST_ACLI_LINKS"])
                    else:
                        print("unexpected acli command", file=sys.stderr)
                        raise SystemExit(64)
                elif arguments[:2] == ["api", "--paginate"]:
                    endpoint = arguments[-1]
                    if endpoint.endswith("/dependencies/blocked_by?per_page=100"):
                        print(os.environ["ISSUE_BACKEND_TEST_GH_BLOCKED_BY"])
                    elif endpoint.endswith("/dependencies/blocking?per_page=100"):
                        print(os.environ["ISSUE_BACKEND_TEST_GH_BLOCKING"])
                    else:
                        print("unexpected gh endpoint", file=sys.stderr)
                        raise SystemExit(64)
                elif arguments[:3] == ["issue", "view", "42"]:
                    print(os.environ["ISSUE_BACKEND_TEST_GH_VIEW"])
                else:
                    print("unexpected gh command", file=sys.stderr)
                    raise SystemExit(64)
                """
            ),
            encoding="utf-8",
        )
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def run_cli(
        self,
        *arguments: str,
        environment: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(SCRIPT), *arguments],
            cwd=self.bin_directory,
            env={**self.environment, **(environment or {})},
            text=True,
            capture_output=True,
            check=False,
        )

    def commands(self) -> list[ProviderCommand]:
        if not self.log_path.exists():
            return []
        return [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines()]

    def test_capabilities_selects_jira_from_environment_without_legacy_jira(self) -> None:
        completed = self.run_cli(
            "capabilities",
            "--json",
            environment={"EFFECTIVE_DELIVERY_ISSUE_BACKEND": "jira"},
        )

        assert completed.returncode == 0, completed.stderr
        result = json.loads(completed.stdout)
        assert result["type"] == "ISSUE_BACKEND_RESULT"
        payload = result["result"]
        assert payload["outcome"] == "COMPLETE"
        assert payload["backend"] == "JIRA"
        assert payload["capabilities"] == [
            {"type": "ISSUE_BACKEND_CAPABILITY", "name": "DIRECT_BLOCKER_MAP", "support": "NATIVE"},
            {"type": "ISSUE_BACKEND_CAPABILITY", "name": "VIEW", "support": "NATIVE"},
            {"type": "ISSUE_BACKEND_CAPABILITY", "name": "CREATE", "support": "UNSUPPORTED"},
            {"type": "ISSUE_BACKEND_CAPABILITY", "name": "UPDATE", "support": "UNSUPPORTED"},
            {"type": "ISSUE_BACKEND_CAPABILITY", "name": "COMMENT", "support": "UNSUPPORTED"},
            {"type": "ISSUE_BACKEND_CAPABILITY", "name": "HIERARCHY_MAP", "support": "UNSUPPORTED"},
        ]
        assert "GITLAB" not in completed.stdout
        assert self.commands() == []

    def test_explicit_backend_overrides_environment(self) -> None:
        completed = self.run_cli(
            "--backend",
            "github",
            "capabilities",
            "--json",
            environment={"EFFECTIVE_DELIVERY_ISSUE_BACKEND": "jira"},
        )

        assert completed.returncode == 0, completed.stderr
        assert json.loads(completed.stdout)["result"]["backend"] == "GITHUB"

    def test_default_output_is_toon_derived_from_the_canonical_result(self) -> None:
        completed = self.run_cli(
            "capabilities",
            environment={"EFFECTIVE_DELIVERY_ISSUE_BACKEND": "jira"},
        )

        assert completed.returncode == 0, completed.stderr
        assert completed.stdout.startswith("type: ISSUE_BACKEND_RESULT\n")
        assert "  type: ISSUE_BACKEND_CAPABILITIES_RESULT\n" in completed.stdout
        assert "  backend: JIRA\n" in completed.stdout
        assert "  capabilities[6]{type,name,support}:\n" in completed.stdout
        assert not completed.stdout.lstrip().startswith("{")

    def test_toon_object_list_places_the_first_field_on_the_hyphen_line(self) -> None:
        completed = self.run_cli(
            "view",
            "TASK-42",
            environment={
                "EFFECTIVE_DELIVERY_ISSUE_BACKEND": "jira",
                "ISSUE_BACKEND_TEST_ACLI_VIEW": json.dumps(
                    {"key": "TASK-42", "fields": {"summary": "Typed Jira adapter"}}
                ),
            },
        )

        assert completed.returncode == 0, completed.stderr
        assert "    - type: ISSUE_BACKEND_COMMAND_EVIDENCE\n" in completed.stdout
        assert "\n    -\n" not in completed.stdout

    def test_jira_view_invokes_official_acli_and_normalizes_the_issue(self) -> None:
        completed = self.run_cli(
            "view",
            "TASK-42",
            "--json",
            environment={
                "EFFECTIVE_DELIVERY_ISSUE_BACKEND": "jira",
                "ISSUE_BACKEND_TEST_ACLI_VIEW": json.dumps(
                    {
                        "key": "TASK-42",
                        "fields": {
                            "summary": "Typed Jira adapter",
                            "status": {"name": "In Progress"},
                        },
                    }
                ),
            },
        )

        assert completed.returncode == 0, completed.stderr
        result = json.loads(completed.stdout)
        payload = result["result"]
        assert payload["issue"] == {
            "type": "ISSUE_BACKEND_ISSUE",
            "id": "TASK-42",
            "state": "In Progress",
            "title": "Typed Jira adapter",
        }
        assert payload["evidence"][0]["type"] == "ISSUE_BACKEND_COMMAND_EVIDENCE"
        assert self.commands() == [
            {"executable": "acli", "arguments": ["jira", "workitem", "view", "TASK-42", "--json"]}
        ]

    def test_github_view_uses_gh_and_requires_an_explicit_repository(self) -> None:
        completed = self.run_cli(
            "view",
            "42",
            "--json",
            environment={
                "EFFECTIVE_DELIVERY_ISSUE_BACKEND": "github",
                "EFFECTIVE_DELIVERY_GITHUB_REPOSITORY": "octo/repo",
                "ISSUE_BACKEND_TEST_GH_VIEW": json.dumps(
                    {
                        "number": 42,
                        "title": "Typed GitHub adapter",
                        "state": "OPEN",
                        "url": "https://github.com/octo/repo/issues/42",
                    }
                ),
            },
        )

        assert completed.returncode == 0, completed.stderr
        assert json.loads(completed.stdout)["result"]["issue"]["id"] == "42"
        assert self.commands() == [
            {
                "executable": "gh",
                "arguments": [
                    "issue",
                    "view",
                    "42",
                    "--repo",
                    "octo/repo",
                    "--json",
                    "number,title,state,url",
                ],
            }
        ]

    def test_jira_dependency_map_preserves_blocker_direction(self) -> None:
        completed = self.run_cli(
            "dependency-map",
            "TASK-42",
            "--json",
            environment={
                "EFFECTIVE_DELIVERY_ISSUE_BACKEND": "jira",
                "ISSUE_BACKEND_TEST_ACLI_LINKS": json.dumps(
                    {
                        "links": [
                            {
                                "type": {"name": "Blocks"},
                                "inwardIssue": {
                                    "key": "TASK-7",
                                    "fields": {"summary": "Schema first"},
                                },
                            },
                            {
                                "type": {"name": "Blocks"},
                                "outwardIssue": {
                                    "key": "TASK-99",
                                    "fields": {"summary": "Consumer"},
                                },
                            },
                        ]
                    }
                ),
            },
        )

        assert completed.returncode == 0, completed.stderr
        result = json.loads(completed.stdout)
        payload = result["result"]
        assert payload["type"] == "ISSUE_BACKEND_DEPENDENCY_MAP_RESULT"
        assert payload["dependencyMap"]["type"] == "ISSUE_BACKEND_DEPENDENCY_MAP"
        assert payload["dependencyMap"]["root"] == "TASK-42"
        assert payload["dependencyMap"]["edges"] == [
            {
                "type": "ISSUE_BACKEND_DEPENDENCY_EDGE",
                "relation": "BLOCKS",
                "source": {
                    "type": "ISSUE_BACKEND_ISSUE_REFERENCE",
                    "id": "TASK-7",
                    "title": "Schema first",
                },
                "target": {"type": "ISSUE_BACKEND_ISSUE_REFERENCE", "id": "TASK-42"},
            },
            {
                "type": "ISSUE_BACKEND_DEPENDENCY_EDGE",
                "relation": "BLOCKS",
                "source": {"type": "ISSUE_BACKEND_ISSUE_REFERENCE", "id": "TASK-42"},
                "target": {
                    "type": "ISSUE_BACKEND_ISSUE_REFERENCE",
                    "id": "TASK-99",
                    "title": "Consumer",
                },
            },
        ]
        assert payload["dependencyMap"]["coverage"]["depth"] == 1
        assert payload["dependencyMap"]["coverage"]["type"] == "ISSUE_BACKEND_DEPENDENCY_COVERAGE"
        assert payload["dependencyMap"]["coverage"]["hierarchy"] == "UNSUPPORTED"
        assert self.commands() == [
            {
                "executable": "acli",
                "arguments": ["jira", "workitem", "link", "list", "--key", "TASK-42", "--json"],
            }
        ]

    def test_github_dependency_map_reads_both_native_directions(self) -> None:
        completed = self.run_cli(
            "dependency-map",
            "42",
            "--json",
            environment={
                "EFFECTIVE_DELIVERY_ISSUE_BACKEND": "github",
                "EFFECTIVE_DELIVERY_GITHUB_REPOSITORY": "octo/repo",
                "ISSUE_BACKEND_TEST_GH_BLOCKED_BY": json.dumps(
                    [[{"number": 7, "title": "Schema first"}]]
                ),
                "ISSUE_BACKEND_TEST_GH_BLOCKING": json.dumps(
                    [[{"number": 99, "title": "Consumer"}]]
                ),
            },
        )

        assert completed.returncode == 0, completed.stderr
        result = json.loads(completed.stdout)["result"]
        assert result["dependencyMap"]["edges"] == [
            {
                "type": "ISSUE_BACKEND_DEPENDENCY_EDGE",
                "relation": "BLOCKS",
                "source": {
                    "type": "ISSUE_BACKEND_ISSUE_REFERENCE",
                    "id": "7",
                    "title": "Schema first",
                },
                "target": {"type": "ISSUE_BACKEND_ISSUE_REFERENCE", "id": "42"},
            },
            {
                "type": "ISSUE_BACKEND_DEPENDENCY_EDGE",
                "relation": "BLOCKS",
                "source": {"type": "ISSUE_BACKEND_ISSUE_REFERENCE", "id": "42"},
                "target": {
                    "type": "ISSUE_BACKEND_ISSUE_REFERENCE",
                    "id": "99",
                    "title": "Consumer",
                },
            },
        ]
        assert [command["executable"] for command in self.commands()] == ["gh", "gh"]
        for command in self.commands():
            assert "X-GitHub-Api-Version: 2026-03-10" in command["arguments"]

    def test_invalid_backend_is_a_typed_rejection(self) -> None:
        completed = self.run_cli(
            "capabilities",
            "--json",
            environment={"EFFECTIVE_DELIVERY_ISSUE_BACKEND": "gitlab"},
        )

        assert completed.returncode == 1
        result = json.loads(completed.stdout)
        assert result["type"] == "ISSUE_BACKEND_RESULT"
        payload = result["result"]
        assert payload["outcome"] == "REJECTED"
        assert payload["type"] == "ISSUE_BACKEND_FAILURE"
        assert payload["failure"]["id"] == "BACKEND_UNSUPPORTED"
        assert payload["failure"]["type"] == "ISSUE_BACKEND_FAILURE_DETAIL"
        assert payload["failure"]["mutationState"] == "NOT_STARTED"
        assert "gitlab" not in completed.stderr.lower()

    def test_malformed_provider_result_retains_command_evidence(self) -> None:
        completed = self.run_cli(
            "view",
            "TASK-42",
            "--json",
            environment={
                "EFFECTIVE_DELIVERY_ISSUE_BACKEND": "jira",
                "ISSUE_BACKEND_TEST_ACLI_VIEW": json.dumps(
                    {"fields": {"summary": "Missing identity"}}
                ),
            },
        )

        assert completed.returncode == 1
        payload = json.loads(completed.stdout)["result"]
        assert payload["failure"]["id"] == "PROVIDER_OUTPUT_INVALID"
        assert payload["evidence"][0]["executable"] == "acli"
        assert payload["evidence"][0]["exitCode"] == 0

    def test_provider_stderr_does_not_enter_the_canonical_failure(self) -> None:
        completed = self.run_cli(
            "view",
            "UNEXPECTED-1",
            "--json",
            environment={"EFFECTIVE_DELIVERY_ISSUE_BACKEND": "jira"},
        )

        assert completed.returncode == 1
        payload = json.loads(completed.stdout)["result"]
        assert payload["failure"]["id"] == "PROVIDER_COMMAND_FAILED"
        assert "unexpected acli command" not in completed.stdout
        assert payload["evidence"][0]["exitCode"] == 64


if __name__ == "__main__":
    _ = unittest.main()
