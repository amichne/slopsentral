"""Check each merge verdict against its nearest rejected neighbor.

`fixtures/slopsentral-rest.json` holds real REST responses; `captured_with` records the tool.
The repository has no required checks, so the rule and protection bodies below are written from
GitHub's documented response shape. Each test makes one named change to the captured responses.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from merge_verdict import (  # noqa: E402 - the script directory is not an installed package.
    EvidenceError,
    Outcome,
    Response,
    exit_code,
    gh_response,
    is_mapping,
    is_sequence,
    main,
)

type Json = dict[str, object]

REPOSITORY = "amichne/slopsentral"
ROOT = f"repos/{REPOSITORY}"
FIRST_PAGE = "per_page=100&page=1"
RULES = f"{ROOT}/rules/branches/main?{FIRST_PAGE}"
PROTECTION = f"{ROOT}/branches/main/protection/required_status_checks"
ACTIONS = 15368
OTHER_APP = 222410
MERGED = 259
CONFLICTED = 176
HEADS: dict[int, str] = {
    MERGED: "cf93dde4294fe6cbfc7b98640f7a92e06e9b72d1",
    CONFLICTED: "31fcb9430ce096b68a4e19a0f3b15e7c5f8afbd6",
}
VALIDATE = "Validate marketplace source"
PROSE = "BLOCKING prose findings on changed lines"


def fields(value: object) -> Json:
    assert is_mapping(value)
    return value


def rows(value: object) -> list[Json]:
    assert is_sequence(value)
    return [fields(item) for item in value]


def captured() -> dict[str, tuple[int, object, dict[str, str]]]:
    path = Path(__file__).parent / "fixtures/slopsentral-rest.json"
    document: object = json.loads(path.read_text(encoding="utf-8"))
    answers: dict[str, tuple[int, object, dict[str, str]]] = {}
    for request, answer in fields(fields(document)["responses"]).items():
        status = fields(answer)["status"]
        assert isinstance(status, int)
        answers[request] = (status, fields(answer)["body"], {})
    return answers


class GitHub:
    """Serve captured responses, with changes, for one pull request."""

    def __init__(self, number: int = MERGED) -> None:
        self.number: int = number
        self.head: str = HEADS[number]
        self.responses: dict[str, tuple[int, object, dict[str, str]]] = captured()
        self.last_pull: Json = {}
        self.pull_path: str = f"{ROOT}/pulls/{number}"
        self.runs_path: str = f"{ROOT}/commits/{self.head}/check-runs?filter=all&{FIRST_PAGE}"
        self.status_path: str = f"{ROOT}/commits/{self.head}/status?{FIRST_PAGE}"
        self.reviews_path: str = f"{self.pull_path}/reviews?{FIRST_PAGE}"
        self.reads: list[str] = []

    def read(self, path: str) -> Response:
        self.reads.append(path)
        status, body, headers = self.responses[path]
        if path == self.pull_path and self.reads.count(path) > 1:
            body = {**fields(body), **self.last_pull}
        return Response(status, headers, body if isinstance(body, str) else json.dumps(body))

    def answer(self, path: str, body: object, status: int = 200, **headers: str) -> None:
        named = {key.replace("_", "-"): value for key, value in headers.items()}
        self.responses[path] = (status, body, named)

    def change_pull(self, **changes: object) -> None:
        fields(self.responses[self.pull_path][1]).update(changes)

    def runs(self) -> list[Json]:
        return rows(fields(self.responses[self.runs_path][1])["check_runs"])

    def set_runs(self, runs: list[Json]) -> None:
        self.answer(self.runs_path, {"total_count": len(runs), "check_runs": runs})

    def run(self, name: str, position: int = 0) -> Json:
        return [run for run in self.runs() if run["name"] == name][position]

    def set_statuses(self, **states: str) -> None:
        items = [
            {"id": index, "context": context, "state": state}
            for index, (context, state) in enumerate(states.items())
        ]
        self.answer(self.status_path, {"total_count": len(items), "statuses": items})

    def set_reviews(self, *reviews: tuple[str, str]) -> None:
        body = [
            {
                "id": index,
                "user": {"login": login},
                "state": state,
                "author_association": "NONE" if login == "outsider" else "COLLABORATOR",
                "commit_id": self.head,
            }
            for index, (login, state) in enumerate(reviews)
        ]
        self.answer(self.reviews_path, body)

    def require(self, name: str, app: int | None = ACTIONS) -> None:
        check = {"context": name, "integration_id": app}
        parameters = {
            "strict_required_status_checks_policy": False,
            "required_status_checks": [check],
        }
        self.answer(RULES, [{"type": "required_status_checks", "parameters": parameters}])


def mergeable(number: int = MERGED) -> GitHub:
    """Reopen a captured pull request that GitHub can merge."""
    hub = GitHub(number)
    hub.change_pull(state="open", merged=False, mergeable=True, mergeable_state="clean")
    return hub


type Capture = pytest.CaptureFixture[str]


def verdict(capsys: Capture, hub: GitHub, *names: str) -> tuple[str, Json]:
    """Run the command in process, and check what every result must hold."""
    require = ("--require", *names) if names else ()
    arguments = ["--repo", REPOSITORY, "--pr", str(hub.number), "--head", hub.head, *require]
    code = main(arguments, hub.read)
    document: Json = json.loads(capsys.readouterr().out)
    kind = document["type"]
    assert isinstance(kind, str)
    assert (document["schema_version"], document["head"]) == (1, hub.head)
    assert code == exit_code(Outcome(kind))
    assert (code == 0) is (kind == "READY")
    return kind, document


def problem_types(document: Json) -> list[object]:
    return [problem["type"] for problem in rows(document["problems"])]


def problem_names(document: Json) -> object:
    return rows(document["problems"])[0]["names"]


def test_ready_needs_every_fact(capsys: Capture) -> None:
    hub = mergeable()
    kind, document = verdict(capsys, hub, VALIDATE, PROSE)
    assert (kind, document["problems"]) == ("READY", [])
    assert hub.reads[0] == hub.reads[-1] == hub.pull_path


def test_real_final_states(capsys: Capture) -> None:
    hub = GitHub()
    assert verdict(capsys, hub, VALIDATE)[0] == "ALREADY_MERGED"
    assert hub.reads == [hub.pull_path]
    assert verdict(capsys, GitHub(CONFLICTED), VALIDATE)[0] == "CONFLICTED"


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"mergeable_state": "unstable"}, "READY"),
        ({"mergeable_state": "has_hooks"}, "READY"),
        ({"state": "closed"}, "CLOSED"),
        ({"state": "closed", "merged": True}, "ALREADY_MERGED"),
        ({"head": {"sha": "0" * 40}}, "HEAD_MOVED"),
        ({"head": {"sha": "0" * 40}, "state": "closed", "merged": True}, "HEAD_MOVED"),
        ({"draft": True}, "DRAFT"),
        ({"mergeable_state": "draft"}, "DRAFT"),
        ({"mergeable": False}, "CONFLICTED"),
        ({"mergeable_state": "behind"}, "BEHIND_BASE"),
        ({"mergeable": None, "mergeable_state": "unknown"}, "MERGEABILITY_UNKNOWN"),
        ({"mergeable": None}, "MERGEABILITY_UNKNOWN"),
        ({"mergeable_state": "blocked"}, "BLOCKED_BY_RULES"),
        ({"mergeable_state": "a new state"}, "MALFORMED_RESPONSE"),
        ({"merged": None}, "MALFORMED_RESPONSE"),
    ],
)
def test_pull_request_facts(capsys: Capture, changes: Json, expected: str) -> None:
    hub = mergeable()
    hub.change_pull(**changes)
    assert verdict(capsys, hub, VALIDATE)[0] == expected


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"head": {"sha": "0" * 40}}, "HEAD_MOVED"),
        ({"base": {"ref": "release"}}, "SNAPSHOT_CHANGED"),
        ({"state": "closed", "merged": True}, "ALREADY_MERGED"),
    ],
)
def test_change_during_the_snapshot(capsys: Capture, changes: Json, expected: str) -> None:
    hub = mergeable()
    hub.last_pull = changes
    assert verdict(capsys, hub, VALIDATE)[0] == expected


def test_mergeability_computed_during_the_snapshot(capsys: Capture) -> None:
    hub = mergeable()
    hub.change_pull(mergeable=None, mergeable_state="unknown")
    hub.last_pull = {"mergeable": True, "mergeable_state": "clean"}
    assert verdict(capsys, hub, VALIDATE)[0] == "READY"


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"conclusion": "skipped"}, "READY"),
        ({"conclusion": "neutral"}, "READY"),
        ({"conclusion": "failure"}, "CHECKS_FAILED"),
        ({"conclusion": "cancelled"}, "CHECKS_FAILED"),
        ({"conclusion": "action_required"}, "CHECKS_FAILED"),
        ({"status": "queued", "conclusion": None}, "CHECKS_PENDING"),
        ({"name": "Renamed"}, "CHECKS_MISSING"),
        ({"conclusion": None}, "MALFORMED_RESPONSE"),
        ({"conclusion": "a new conclusion"}, "MALFORMED_RESPONSE"),
        ({"head_sha": "0" * 40}, "MALFORMED_RESPONSE"),
    ],
)
def test_required_check_run(capsys: Capture, changes: Json, expected: str) -> None:
    hub = mergeable()
    hub.run(VALIDATE).update(changes)
    kind, document = verdict(capsys, hub, VALIDATE)
    assert kind == expected
    if expected.startswith("CHECKS_"):
        assert problem_names(document) == [VALIDATE]


def test_no_known_check_is_not_success(capsys: Capture) -> None:
    hub = mergeable()
    assert verdict(capsys, hub)[0] == "NO_CHECKS"
    hub.require(VALIDATE)
    assert verdict(capsys, hub)[0] == "READY"


@pytest.mark.parametrize("position", [0, 1])
def test_every_suite_with_the_name_must_pass(capsys: Capture, position: int) -> None:
    # Pull request 259 really has this check in two suites of one app.
    hub = mergeable()
    hub.run(PROSE, position)["conclusion"] = "failure"
    assert verdict(capsys, hub, PROSE)[0] == "CHECKS_FAILED"


EARLY = {"started_at": "2026-12-21T05:00:00Z", "completed_at": "2026-12-21T05:10:00Z"}
RERUN = {"started_at": "2026-12-21T05:10:00Z", "completed_at": "2026-12-21T05:20:00Z"}
OVERLAP = {"started_at": "2026-12-21T05:09:59Z", "completed_at": "2026-12-21T05:20:00Z"}
QUEUED = {**RERUN, "status": "queued", "completed_at": None}


@pytest.mark.parametrize(
    ("older", "newer", "expected"),
    [
        ({**EARLY, "conclusion": "failure"}, RERUN, "READY"),
        (EARLY, {**RERUN, "conclusion": "failure"}, "CHECKS_FAILED"),
        ({**EARLY, "conclusion": "failure"}, {**QUEUED, "conclusion": None}, "CHECKS_PENDING"),
        ({**EARLY, "conclusion": "failure"}, OVERLAP, "CHECKS_FAILED"),
        (EARLY, OVERLAP, "READY"),
        ({**QUEUED, "conclusion": None}, RERUN, "CHECKS_PENDING"),
        ({**EARLY, "status": "in_progress", "conclusion": None}, RERUN, "CHECKS_PENDING"),
        ({**EARLY, "conclusion": "failure", "completed_at": None}, RERUN, "CHECKS_FAILED"),
        ({**EARLY, "conclusion": "failure"}, {**RERUN, "started_at": None}, "CHECKS_FAILED"),
        ({**EARLY, "conclusion": "failure"}, {**RERUN, "started_at": "soon"}, "CHECKS_FAILED"),
        (
            {**EARLY, "conclusion": "failure"},
            {**RERUN, "started_at": "2026-12-21T05:10:00"},
            "CHECKS_FAILED",
        ),
        # Equal times in both directions must not remove both runs.
        (
            {**EARLY, "completed_at": EARLY["started_at"]},
            {**EARLY, "completed_at": EARLY["started_at"], "conclusion": "failure"},
            "CHECKS_FAILED",
        ),
    ],
)
def test_only_a_proven_rerun_replaces_a_run(
    capsys: Capture, older: Json, newer: Json, expected: str
) -> None:
    hub = mergeable()
    run = hub.run(VALIDATE)
    identifier = run["id"]
    assert isinstance(identifier, int)
    others = [other for other in hub.runs() if other["name"] != VALIDATE]
    hub.set_runs([{**run, "id": identifier + 1, **newer}, {**run, **older}, *others])
    assert verdict(capsys, hub, VALIDATE)[0] == expected


def test_rule_binds_the_check_to_its_app(capsys: Capture) -> None:
    hub = mergeable()
    hub.require(VALIDATE, OTHER_APP)
    assert verdict(capsys, hub, VALIDATE)[0] == "CHECKS_MISSING"
    hub.require(VALIDATE, None)
    assert verdict(capsys, hub)[0] == "READY"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"contexts": [VALIDATE], "checks": [{"context": VALIDATE, "app_id": ACTIONS}]}, "READY"),
        ({"contexts": [VALIDATE], "checks": [{"context": VALIDATE, "app_id": -1}]}, "READY"),
        ({"contexts": ["Absent"], "checks": []}, "CHECKS_MISSING"),
        ({"contexts": [], "checks": []}, "NO_CHECKS"),
        ({"contexts": [VALIDATE]}, "MALFORMED_RESPONSE"),
    ],
)
def test_classic_protection(capsys: Capture, body: Json, expected: str) -> None:
    hub = mergeable()
    hub.answer(PROTECTION, body)
    assert verdict(capsys, hub)[0] == expected


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("success", "READY"),
        ("pending", "CHECKS_PENDING"),
        ("error", "CHECKS_FAILED"),
    ],
)
def test_commit_status(capsys: Capture, state: str, expected: str) -> None:
    # Pull request 176 really has the commit status `slopsentral/prose`.
    hub = mergeable(CONFLICTED)
    assert verdict(capsys, hub, "slopsentral/prose")[0] == "READY"
    hub.set_statuses(**{"slopsentral/prose": state})
    assert verdict(capsys, hub, "slopsentral/prose")[0] == expected


def test_status_and_run_with_one_name_must_both_pass(capsys: Capture) -> None:
    hub = mergeable()
    hub.set_statuses(**{VALIDATE: "failure"})
    assert verdict(capsys, hub, VALIDATE)[0] == "CHECKS_FAILED"


@pytest.mark.parametrize(
    ("reviews", "needed", "expected"),
    [
        ([("ana", "APPROVED")], 1, "READY"),
        ([], 1, "REVIEW_REQUIRED"),
        ([("ana", "APPROVED")], 2, "REVIEW_REQUIRED"),
        ([("outsider", "APPROVED")], 1, "REVIEW_REQUIRED"),
        ([("ana", "DISMISSED")], 1, "REVIEW_REQUIRED"),
        ([("ana", "COMMENTED")], 0, "READY"),
        ([("ana", "CHANGES_REQUESTED")], 0, "CHANGES_REQUESTED"),
        ([("ana", "CHANGES_REQUESTED"), ("ana", "COMMENTED")], 0, "CHANGES_REQUESTED"),
        ([("ana", "CHANGES_REQUESTED"), ("bo", "APPROVED")], 1, "CHANGES_REQUESTED"),
        ([("ana", "CHANGES_REQUESTED"), ("ana", "APPROVED")], 1, "READY"),
        ([("ana", "DISMISSED"), ("bo", "APPROVED")], 1, "READY"),
        ([("ana", "SHRUGGED")], 0, "MALFORMED_RESPONSE"),
    ],
)
def test_reviews(
    capsys: Capture, reviews: list[tuple[str, str]], needed: int, expected: str
) -> None:
    hub = mergeable()
    hub.set_reviews(*reviews)
    rule = {"type": "pull_request", "parameters": {"required_approving_review_count": needed}}
    hub.answer(RULES, [rule])
    assert verdict(capsys, hub, VALIDATE)[0] == expected


def test_precedence_keeps_every_problem(capsys: Capture) -> None:
    hub = mergeable()
    hub.change_pull(draft=True, mergeable_state="blocked")
    hub.run(VALIDATE)["conclusion"] = "failure"
    hub.run(PROSE).update(status="in_progress", conclusion=None)
    hub.set_reviews(("ana", "CHANGES_REQUESTED"))
    kind, document = verdict(capsys, hub, VALIDATE, PROSE, "Absent")
    expected = ["DRAFT", "CHECKS_FAILED", "CHANGES_REQUESTED", "CHECKS_MISSING", "CHECKS_PENDING"]
    assert (kind, problem_types(document)) == ("DRAFT", expected)


def test_complete_pagination(capsys: Capture) -> None:
    hub = mergeable()
    wanted = hub.run(VALIDATE)
    filler = [{**wanted, "id": index, "name": f"other {index}"} for index in range(1, 101)]
    second = hub.runs_path.replace("&page=1", "&page=2")
    hub.answer(hub.runs_path, {"total_count": 101, "check_runs": filler})
    hub.answer(second, {"total_count": 101, "check_runs": [wanted]})
    assert verdict(capsys, hub, VALIDATE)[0] == "READY"
    for partial in (filler[:0], filler[:1]):
        hub.answer(second, {"total_count": 101, "check_runs": partial})
        assert verdict(capsys, hub, "other 1")[0] == "INCOMPLETE_PAGES"


def test_second_page_of_reviews(capsys: Capture) -> None:
    hub = mergeable()
    hub.set_reviews(*[("ana", "COMMENTED")] * 100)
    second = hub.reviews_path.replace("&page=1", "&page=2")
    hub.answer(second, [])
    assert verdict(capsys, hub, VALIDATE)[0] == "READY"
    objection = {
        "id": 101,
        "user": None,
        "state": "CHANGES_REQUESTED",
        "author_association": "NONE",
        "commit_id": None,
    }
    hub.answer(second, [objection])
    kind, document = verdict(capsys, hub, VALIDATE)
    assert (kind, problem_names(document)) == ("CHANGES_REQUESTED", ["deleted-user-101"])


def test_a_short_page_with_a_next_link_is_not_the_last(capsys: Capture) -> None:
    hub = mergeable()
    hub.set_reviews(("ana", "COMMENTED"))
    first = hub.responses[hub.reviews_path][1]
    second = hub.reviews_path.replace("&page=1", "&page=2")
    hub.answer(hub.reviews_path, first, link='<https://api.github.com/x?page=2>; rel="next"')
    objection = {**rows(first)[0], "id": 7, "state": "CHANGES_REQUESTED"}
    hub.answer(second, [objection], link='<https://api.github.com/x?page=1>; rel="prev"')
    assert verdict(capsys, hub, VALIDATE)[0] == "CHANGES_REQUESTED"


def test_a_named_check_covers_every_app(capsys: Capture) -> None:
    hub = mergeable()
    hub.require(VALIDATE)
    foreign = {
        **hub.run(VALIDATE),
        "id": 1,
        "app": {"id": OTHER_APP},
        "check_suite": {"id": 1},
        "conclusion": "failure",
    }
    hub.set_runs([*hub.runs(), foreign])
    assert verdict(capsys, hub)[0] == "READY"
    assert verdict(capsys, hub, VALIDATE)[0] == "CHECKS_FAILED"


def forbidden(hub: GitHub) -> None:
    hub.answer(PROTECTION, {"message": "Resource not accessible by integration"}, 403)


def hidden(hub: GitHub) -> None:
    hub.answer(PROTECTION, {"message": "Not Found"}, 404)


def exhausted(hub: GitHub) -> None:
    hub.answer(hub.runs_path, {"message": "Forbidden"}, 403, x_ratelimit_remaining="0")


def secondary_limit(hub: GitHub) -> None:
    message = {"message": "You have exceeded a secondary rate limit"}
    hub.answer(hub.reviews_path, message, 403)


def too_many(hub: GitHub) -> None:
    hub.answer(hub.status_path, "slow down", 429)


def bad_credentials(hub: GitHub) -> None:
    hub.answer(hub.pull_path, {"message": "Bad credentials"}, 401)


def server_error(hub: GitHub) -> None:
    hub.answer(hub.runs_path, "<html>", 502)


def not_json(hub: GitHub) -> None:
    hub.answer(hub.runs_path, "<html>")


def not_an_array(hub: GitHub) -> None:
    hub.answer(RULES, {})


@pytest.mark.parametrize(
    ("damage", "expected"),
    [
        (forbidden, "ACCESS_DENIED"),
        (hidden, "NOT_FOUND"),
        (exhausted, "RATE_LIMITED"),
        (secondary_limit, "RATE_LIMITED"),
        (too_many, "RATE_LIMITED"),
        (bad_credentials, "GH_UNAUTHENTICATED"),
        (server_error, "GITHUB_UNAVAILABLE"),
        (not_json, "MALFORMED_RESPONSE"),
        (not_an_array, "MALFORMED_RESPONSE"),
    ],
)
def test_unusable_evidence(
    capsys: Capture, damage: Callable[[GitHub], None], expected: str
) -> None:
    hub = mergeable()
    damage(hub)
    assert verdict(capsys, hub, VALIDATE)[0] == expected


def test_gh_output_without_a_response() -> None:
    answer = gh_response("p", 1, "HTTP/2.0 404 Not Found\nRetry-After: 5\n\n{}", "gh: Not Found")
    assert answer == Response(404, {"retry-after": "5"}, "{}")
    for code, gap in ((4, Outcome.GH_UNAUTHENTICATED), (1, Outcome.GITHUB_UNAVAILABLE)):
        with pytest.raises(EvidenceError) as caught:
            _ = gh_response("p", code, "", "reason")
        assert caught.value.gap is gap


@pytest.mark.parametrize(
    "change",
    [
        {"--head": "cf93dde"},
        {"--head": HEADS[MERGED].upper()},
        {"--repo": "slopsentral"},
        {"--repo": "../slopsentral"},
        {"--pr": "0"},
        {"--require": " "},
    ],
)
def test_wrong_arguments_read_nothing(capsys: Capture, change: dict[str, str]) -> None:
    hub = GitHub()
    options = {"--repo": REPOSITORY, "--pr": str(MERGED), "--head": hub.head, **change}
    code = main([part for option in options.items() for part in option], hub.read)
    document: Json = json.loads(capsys.readouterr().out)
    assert (code, document["type"], hub.reads) == (2, "INVALID_ARGUMENTS", [])


def test_command_names_a_missing_gh(tmp_path: Path) -> None:
    arguments = ["--repo", REPOSITORY, "--pr", str(MERGED), "--head", HEADS[MERGED]]
    result = subprocess.run(
        [sys.executable, SCRIPTS / "merge_verdict.py", *arguments],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PATH": str(tmp_path)},
    )
    document: Json = json.loads(result.stdout)
    assert (result.returncode, document["type"]) == (2, "GH_MISSING")
