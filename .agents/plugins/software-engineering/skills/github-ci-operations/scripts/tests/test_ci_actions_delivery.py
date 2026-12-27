from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from .test_ci_wait_for_actions import (
    CLI_SCRIPT,
    RUN_IN_PROGRESS_JSON,
    ManualClock,
    RecordingRunner,
    active_request,
    cli,
    observer,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

HEAD = "a" * 40
OTHER_HEAD = "b" * 40
CHECKS: str = json.dumps([{"name": "test", "state": "SUCCESS", "bucket": "pass"}])


def reply(value: object) -> observer.CommandResult:
    return observer.CommandResult(0, json.dumps(value), "")


class PrRunner:
    def __init__(self, heads: list[str], checks: str = CHECKS) -> None:
        self.heads: list[str] = list(heads)
        self.checks: str = checks
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, args: Sequence[str], _cwd: Path) -> observer.CommandResult:
        self.calls.append(tuple(args))
        if args[:3] == ["gh", "pr", "view"]:
            assert self.heads, "unexpected head read"
            return reply({"headRefOid": self.heads.pop(0)})
        assert args[:3] == ["gh", "pr", "checks"]
        return observer.CommandResult(0, self.checks, "")


def test_pr_snapshot_binds_current_head_by_default() -> None:
    runner = PrRunner([HEAD, HEAD])
    snapshot = observer.fetch_snapshot(
        observer.Target(observer.TargetKind.PR, "42"), Path(), runner
    )
    assert observer.target_to_json(snapshot.target)["headSha"] == HEAD
    assert snapshot.outcome == observer.Outcome.SUCCESS
    assert len(runner.calls) == 3
    assert runner.heads == []


def test_empty_pr_checks_cannot_complete_observation() -> None:
    runner = PrRunner([HEAD, HEAD], "[]")
    snapshot = observer.fetch_snapshot(
        observer.Target(observer.TargetKind.PR, "42"), Path(), runner
    )
    assert snapshot.outcome == observer.Outcome.PENDING
    assert snapshot.status == "awaiting_checks"


def test_head_change_during_check_read_rejects_success() -> None:
    runner = PrRunner([HEAD, OTHER_HEAD])
    with pytest.raises(observer.ObserverError, match="head changed"):
        _ = observer.fetch_snapshot(observer.Target(observer.TargetKind.PR, "42"), Path(), runner)


def test_changed_pinned_head_rejects_before_reading_checks() -> None:
    pinned = observer.fetch_snapshot(
        observer.Target(observer.TargetKind.PR, "42"), Path(), PrRunner([HEAD, HEAD])
    )
    runner = PrRunner([OTHER_HEAD])
    with pytest.raises(observer.ObserverError, match="head changed"):
        _ = observer.fetch_snapshot(pinned.target, Path(), runner)
    assert len(runner.calls) == 1


def test_expected_head_rejection_does_not_arm(tmp_path: Path) -> None:
    store = observer.StateStore(tmp_path, state_dir=tmp_path / "state")
    runner = PrRunner([OTHER_HEAD])
    result = cli.execute(
        ["arm", "--pr", "42", "--head-sha", HEAD, "--json"],
        store=store,
        effects=cli.Effects(runner=runner),
    )
    assert result.exit_code == 2
    assert "head changed" in result.payload["error"]
    assert store.load_active() is None


def test_timeout_keeps_request_and_resume_keeps_target(tmp_path: Path) -> None:
    clock = ManualClock(1783684800)
    store = observer.StateStore(tmp_path, state_dir=tmp_path / "state")
    baseline = observer.fetch_snapshot(
        observer.Target(observer.TargetKind.PR, "42"), tmp_path, PrRunner([HEAD, HEAD], "[]")
    )
    request = dataclasses.replace(
        active_request(baseline, expires_at=observer.iso_from_epoch(clock.time())),
        predicate=observer.WaitPredicate.TERMINAL,
    )
    store.arm(request)
    result = cli.execute(
        ["await", "--json"],
        store=store,
        effects=cli.Effects(
            runner=PrRunner([HEAD, HEAD], "[]"), now_epoch=clock.time, sleeper=clock.sleep
        ),
    )
    assert result.exit_code == 124
    assert store.load_active() == request
    evidence = store.last_observation_path.read_bytes()
    resumed = cli.execute(
        ["resume", "--timeout", "30", "--json"],
        store=store,
        effects=cli.Effects(runner=RecordingRunner([]), now_epoch=clock.time),
    )
    assert resumed.exit_code == 0
    renewed = store.load_active()
    assert renewed is not None
    assert renewed.target == request.target
    assert renewed.baseline == request.baseline
    assert renewed.predicate == request.predicate
    assert renewed.expires_at == observer.iso_from_epoch(clock.time() + 30)
    assert store.last_observation_path.read_bytes() == evidence
    final = cli.execute(
        ["await", "--json"],
        store=store,
        effects=cli.Effects(
            runner=PrRunner([HEAD, HEAD]), now_epoch=clock.time, sleeper=clock.sleep
        ),
    )
    assert final.exit_code == 0
    assert final.payload["outcome"] == "success"
    assert store.load_active() is None


def test_resume_requires_an_expired_request(tmp_path: Path) -> None:
    clock = ManualClock(1783684800)
    store = observer.StateStore(tmp_path, state_dir=tmp_path / "state")
    result = cli.execute(
        ["resume", "--timeout", "30"],
        store=store,
        effects=cli.Effects(runner=RecordingRunner([]), now_epoch=clock.time),
    )
    assert result.exit_code == 2
    assert "no GitHub" in result.payload["error"]
    baseline = observer.fetch_snapshot(
        observer.Target(observer.TargetKind.PR, "42"), tmp_path, PrRunner([HEAD, HEAD], "[]")
    )
    request = active_request(baseline, expires_at=observer.iso_from_epoch(clock.time() + 300))
    store.arm(request)
    result = cli.execute(
        ["resume", "--timeout", "30"],
        store=store,
        effects=cli.Effects(runner=RecordingRunner([]), now_epoch=clock.time),
    )
    assert result.exit_code == 2
    assert "not expired" in result.payload["error"]
    assert store.load_active() == request


def test_resumed_request_rejects_a_new_head(tmp_path: Path) -> None:
    clock = ManualClock(1783684800)
    store = observer.StateStore(tmp_path, state_dir=tmp_path / "state")
    baseline = observer.fetch_snapshot(
        observer.Target(observer.TargetKind.PR, "42"), tmp_path, PrRunner([HEAD, HEAD], "[]")
    )
    request = active_request(baseline, expires_at=observer.iso_from_epoch(clock.time()))
    store.arm(request)
    assert (
        cli.execute(
            ["resume", "--timeout", "30"], store=store, effects=cli.Effects(now_epoch=clock.time)
        ).exit_code
        == 0
    )
    result = cli.execute(
        ["await"],
        store=store,
        effects=cli.Effects(
            runner=PrRunner([OTHER_HEAD]), now_epoch=clock.time, sleeper=clock.sleep
        ),
    )
    assert result.exit_code == 2
    assert result.payload["target"]["headSha"] == HEAD
    assert "head changed" in result.payload["error"]
    assert store.load_active() is None


@pytest.mark.parametrize("value", ["", "abc", "A" * 40, "g" * 40])
def test_head_parser_rejects_non_commit_values(value: str) -> None:
    with pytest.raises(observer.ObserverError, match=r"full lowercase|missing headRefOid"):
        _ = observer.fetch_snapshot(
            observer.Target(observer.TargetKind.PR, "42"), Path(), PrRunner([value])
        )


def test_unbound_legacy_pr_request_is_not_trusted(tmp_path: Path) -> None:
    store = observer.StateStore(tmp_path, state_dir=tmp_path / "state")
    baseline = observer.fetch_snapshot(
        observer.Target(observer.TargetKind.PR, "42"), tmp_path, PrRunner([HEAD, HEAD], "[]")
    )
    store.arm(active_request(baseline, expires_at="2026-07-10T12:01:00Z"))
    payload = json.loads(store.active_path.read_text())
    del payload["target"]["headSha"]
    del payload["baseline"]["target"]["headSha"]
    _ = store.active_path.write_text(json.dumps(payload))
    with pytest.raises(observer.ObserverError, match="corrupt"):
        _ = store.load_active()
    assert not store.active_path.exists()


def test_run_target_binds_head(tmp_path: Path) -> None:
    result = cli.execute(
        ["arm", "--run-id", "123", "--head-sha", "a" * 40],
        store=observer.StateStore(tmp_path, state_dir=tmp_path / "state"),
        effects=cli.Effects(
            runner=RecordingRunner([observer.CommandResult(0, RUN_IN_PROGRESS_JSON, "")])
        ),
    )
    assert result.exit_code == 0
    assert result.payload["request"]["target"]["headSha"] == "a" * 40


@pytest.mark.parametrize("changed_head", [False, True])
def test_actual_cli_across_processes(tmp_path: Path, *, changed_head: bool) -> None:
    repo = tmp_path / "repo with spaces;literal"
    repo.mkdir()
    _ = subprocess.run(["git", "init", str(repo)], check=True, capture_output=True, timeout=10)
    fixture = tmp_path / "fixture.json"
    log = tmp_path / "calls.jsonl"
    binary = tmp_path / "gh"
    _ = binary.write_text(
        f"#!{sys.executable}\n"
        "import json, os, pathlib, sys\n"
        "data = json.loads(pathlib.Path(os.environ['CI_FAKE_DATA']).read_text())\n"
        "with pathlib.Path(os.environ['CI_FAKE_LOG']).open('a') as stream:\n"
        "    stream.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "if sys.argv[1:3] == ['pr', 'view']:\n"
        "    print(json.dumps({'headRefOid': data['head']}))\n"
        "elif sys.argv[1:3] == ['pr', 'checks']:\n"
        "    print(json.dumps(data['checks']))\n"
        "else:\n"
        "    sys.exit(91)\n"
    )
    binary.chmod(0o755)
    env = {
        **os.environ,
        "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
        "CI_FAKE_DATA": str(fixture),
        "CI_FAKE_LOG": str(log),
    }

    def invoke(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(CLI_SCRIPT), "--repo", str(repo), *args, "--json"],
            check=False,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )

    _ = fixture.write_text(json.dumps({"head": HEAD, "checks": []}))
    armed = invoke("arm", "--pr", "42", "--timeout", "30")
    assert armed.returncode == 0, armed.stderr
    assert json.loads(armed.stdout)["request"]["target"]["headSha"] == HEAD
    assert len(log.read_text().splitlines()) == 3
    local = invoke("status")
    assert local.returncode == 0
    assert json.loads(local.stdout)["state"] == "armed"
    assert len(log.read_text().splitlines()) == 3
    _ = fixture.write_text(
        json.dumps({"head": OTHER_HEAD if changed_head else HEAD, "checks": json.loads(CHECKS)})
    )
    result = invoke("await")
    assert result.returncode == (2 if changed_head else 0), result.stderr
    payload = json.loads(result.stderr if changed_head else result.stdout)
    assert payload["outcome"] == ("error" if changed_head else "success")
    assert payload["target"]["headSha"] == HEAD
    assert json.loads(invoke("status").stdout)["state"] == "idle"
    assert len(log.read_text().splitlines()) == (4 if changed_head else 6)


def test_legacy_run_state_key_still_loads(tmp_path: Path) -> None:
    store = observer.StateStore(tmp_path, state_dir=tmp_path / "state")
    snapshot = observer.parse_run_view(RUN_IN_PROGRESS_JSON, "123")
    request = active_request(snapshot, expires_at="2026-07-10T12:01:00Z")
    payload = observer.active_request_to_json(request)
    del payload["target"]["headSha"]
    del payload["baseline"]["target"]["headSha"]
    payload["baseline"]["stateKey"] = json.dumps(
        {
            "target": {"kind": "RUN", "value": "123", "required": False},
            "status": snapshot.status,
            "conclusion": snapshot.conclusion,
            "details": snapshot.details,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    store.state_dir.mkdir()
    _ = store.active_path.write_text(json.dumps(payload))
    loaded = store.load_active()
    assert loaded is not None
    assert loaded.target.head is None


@pytest.mark.parametrize(
    ("bucket", "state", "outcome"),
    [
        ("cancel", "CANCELLED", observer.Outcome.FAILURE),
        ("fail", "FAILURE", observer.Outcome.FAILURE),
        ("skipping", "SKIPPED", observer.Outcome.SUCCESS),
        ("pending", "PENDING", observer.Outcome.PENDING),
    ],
)
def test_pinned_pr_keeps_check_outcomes(bucket: str, state: str, outcome: observer.Outcome) -> None:
    checks = json.dumps([{"name": "test", "bucket": bucket, "state": state}])
    snapshot = observer.fetch_snapshot(
        observer.Target(observer.TargetKind.PR, "42", head=observer.Commit(HEAD)),
        Path(),
        PrRunner([HEAD, HEAD], checks),
    )
    assert snapshot.outcome == outcome
    assert snapshot.target.head == observer.Commit(HEAD)


def test_capacity_matches_all_labels_and_reports_idle_slots(tmp_path: Path) -> None:
    def runner(status: str, *labels: str, busy: bool) -> dict[str, object]:
        return {"status": status, "busy": busy, "labels": [{"name": name} for name in labels]}

    pages = [
        {"runners": [runner("online", "macOS", "kast-main", busy=False)]},
        {
            "runners": [
                runner("online", "macOS", "kast-main", busy=True),
                runner("offline", "macOS", "kast-main", busy=False),
                runner("online", "macOS", busy=False),
            ]
        },
    ]
    runner_effect = RecordingRunner(
        [
            observer.CommandResult(0, "git@github.com:amichne/kast.git\n", ""),
            observer.CommandResult(0, json.dumps(pages), ""),
        ]
    )
    result = cli.execute(
        ["capacity", "--label", "macos", "--label", "kast-main", "--json"],
        store=observer.StateStore(tmp_path, state_dir=tmp_path / "state"),
        effects=cli.Effects(runner=runner_effect),
    )
    assert result.exit_code == 0
    assert result.payload == {
        "repository": "amichne/kast",
        "labels": ["macos", "kast-main"],
        "state": "idle",
        "idle": 1,
        "busy": 1,
        "offline": 1,
    }
    assert runner_effect.calls[-1] == (
        "gh",
        "api",
        "--paginate",
        "--slurp",
        "repos/amichne/kast/actions/runners?per_page=100",
    )


def test_unknown_completed_run_conclusion_cannot_pass() -> None:
    with pytest.raises(observer.ObserverError, match="unknown completed run conclusion"):
        _ = observer.classify_run("completed", "future-state")


PENDING_CHECKS: str = json.dumps([{"name": "test", "state": "PENDING", "bucket": "pending"}])
PR_TARGET = observer.Target(observer.TargetKind.PR, "42", head=observer.Commit(HEAD))
ORIGIN = observer.CommandResult(0, "git@github.com:amichne/slopsentral.git\n", "")


class Listener:
    def __init__(self, results: list[observer.CommandResult]) -> None:
        self.results: list[observer.CommandResult] = list(results)
        self.calls: list[tuple[tuple[str, ...], float]] = []

    def __call__(
        self, args: Sequence[str], _cwd: Path, timeout_seconds: float
    ) -> observer.CommandResult:
        self.calls.append((tuple(args), timeout_seconds))
        assert self.results, f"unexpected listen: {tuple(args)}"
        return self.results.pop(0)


def event_wake(
    listener: Listener,
    slept: list[float],
    *,
    target: observer.Target = PR_TARGET,
    origin: observer.CommandResult = ORIGIN,
) -> observer.EventWake:
    return observer.EventWake(target, Path(), RecordingRunner([origin]), listener, slept.append)


def test_event_wake_listens_on_the_pull_request_instead_of_sleeping() -> None:
    listener = Listener([observer.CommandResult(0, '{"type":"event"}\n', "")])
    slept: list[float] = []
    wake = event_wake(listener, slept)

    wake.wait(10, 900)

    assert slept == []
    assert listener.calls == [
        (
            (
                "gh",
                "event",
                "listen",
                "--resource",
                "https://github.com/amichne/slopsentral/pull/42",
                "--event",
                ",".join(observer.PULL_REQUEST_EVENT_TYPES),
                "--timeout",
                "10s",
            ),
            10 + observer.LISTEN_GRACE_SECONDS,
        )
    ]
    assert wake.report() == observer.WakeReport(observer.WakeSource.EVENTS, events=1)


def test_event_wake_lengthens_quiet_listens_up_to_the_safety_read() -> None:
    quiet = observer.CommandResult(observer.LISTEN_TIMEOUT_EXIT, "", "")
    listener = Listener([quiet] * 7)
    wake = event_wake(listener, [])

    for _ in range(6):
        wake.wait(10, 3000)
    wake.wait(60, 45)

    bounds = [call[0][-1] for call in listener.calls]
    assert bounds == ["10s", "20s", "40s", "80s", "160s", "300s", "45s"]
    assert wake.report() == observer.WakeReport(observer.WakeSource.EVENTS, events=0)


def test_refused_listener_polls_for_the_rest_of_the_wait() -> None:
    refused = observer.CommandResult(
        1, "", "HTTP 403: Event subscriptions are not enabled for this account\n"
    )
    listener = Listener([refused])
    slept: list[float] = []
    wake = event_wake(listener, slept)

    wake.wait(10, 900)
    wake.wait(20, 5)

    assert len(listener.calls) == 1
    assert slept == [10, 5]
    assert wake.report() == observer.WakeReport(
        observer.WakeSource.POLLING,
        events=0,
        reason=observer.PollingReason.LISTENER_REFUSED,
        detail="HTTP 403: Event subscriptions are not enabled for this account",
    )


@pytest.mark.parametrize(
    ("target", "origin", "reason"),
    [
        (
            observer.Target(observer.TargetKind.RUN, "123"),
            ORIGIN,
            observer.PollingReason.RUN_TARGET,
        ),
        (
            PR_TARGET,
            observer.CommandResult(0, "git@ghe.example.com:team/service.git\n", ""),
            observer.PollingReason.OTHER_HOST,
        ),
        (
            PR_TARGET,
            observer.CommandResult(128, "", "error: No such remote 'origin'"),
            observer.PollingReason.ORIGIN_UNRESOLVED,
        ),
    ],
)
def test_targets_without_event_streams_poll(
    target: observer.Target, origin: observer.CommandResult, reason: observer.PollingReason
) -> None:
    listener = Listener([])
    slept: list[float] = []
    wake = event_wake(listener, slept, target=target, origin=origin)

    wake.wait(10, 900)

    assert listener.calls == []
    assert slept == [10]
    assert wake.report().source == observer.WakeSource.POLLING
    assert wake.report().reason == reason


def test_pull_request_url_target_needs_no_origin_lookup() -> None:
    listener = Listener([observer.CommandResult(0, "{}\n", "")])
    target = dataclasses.replace(PR_TARGET, value="https://github.com/octo/widgets/pull/7/")
    wake = observer.EventWake(target, Path(), RecordingRunner([]), listener, lambda _: None)

    wake.wait(10, 900)

    assert listener.calls[0][0][4] == "https://github.com/octo/widgets/pull/7"


def test_a_wait_that_never_paused_reports_no_wake_source() -> None:
    wake = event_wake(Listener([]), [])

    assert wake.report() == observer.WakeReport(observer.WakeSource.NONE, events=0)


@pytest.mark.parametrize(
    ("listen", "source", "reason"),
    [
        (observer.CommandResult(0, "{}\n", ""), "events", None),
        (observer.CommandResult(1, "", "HTTP 403: not enabled"), "polling", "listener-refused"),
    ],
)
def test_await_reports_how_it_waited(
    tmp_path: Path, listen: observer.CommandResult, source: str, reason: str | None
) -> None:
    store = observer.StateStore(tmp_path, state_dir=tmp_path / "state")
    clock = ManualClock(datetime(2026, 7, 10, 12, tzinfo=UTC).timestamp())
    baseline = observer.fetch_snapshot(PR_TARGET, tmp_path, PrRunner([HEAD, HEAD], PENDING_CHECKS))
    request = dataclasses.replace(
        active_request(baseline, expires_at="2026-07-10T12:10:00Z"),
        predicate=observer.WaitPredicate.TERMINAL,
    )
    store.arm(request)

    class AwaitRunner(PrRunner):
        def __call__(self, args: Sequence[str], _cwd: Path) -> observer.CommandResult:
            if list(args[:2]) == ["git", "remote"]:
                return ORIGIN
            result = super().__call__(args, _cwd)
            if list(args[:3]) == ["gh", "pr", "checks"]:
                self.checks = CHECKS  # the read after the first pause is terminal
            return result

    runner = AwaitRunner([HEAD] * 4, PENDING_CHECKS)
    listener = Listener([listen])

    result = cli.execute(
        ["await", "--json"],
        store=store,
        effects=cli.Effects(
            runner=runner, now_epoch=clock.time, sleeper=clock.sleep, listener=listener
        ),
    )

    assert result.payload["outcome"] == "success"
    assert result.payload["polls"] == 2
    assert result.payload["wake"]["source"] == source
    assert result.payload["wake"].get("reason") == reason
    assert len(listener.calls) == 1
