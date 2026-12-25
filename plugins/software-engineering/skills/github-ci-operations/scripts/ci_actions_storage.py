from __future__ import annotations

import dataclasses
import fcntl
import json
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from ci_actions_duration import utc_now
from ci_actions_json import (
    active_request_from_json,
    active_request_to_json,
    duration_sample_from_json,
    snapshot_from_json,
    snapshot_to_json,
    wait_result_to_json,
)
from ci_actions_process import require_success, run_command
from ci_actions_profile import build_duration_profile
from ci_actions_types import (
    STATE_VERSION,
    ActiveRequest,
    CommandRunner,
    DurationSample,
    ObserverError,
    Snapshot,
    WaitResult,
)

if TYPE_CHECKING:
    from collections.abc import Generator


def resolve_state_dir(
    repo_root: Path,
    git_runner: CommandRunner = run_command,
) -> Path:
    result = git_runner(
        ["git", "rev-parse", "--git-common-dir"],
        repo_root,
    )
    require_success(result, "git rev-parse --git-common-dir")
    raw_path = result.stdout.strip()
    if not raw_path:
        msg = "git rev-parse --git-common-dir returned an empty path"
        raise ObserverError(msg)
    state_path = Path(raw_path)
    if not state_path.is_absolute():
        state_path = repo_root / state_path
    return state_path.resolve() / "ci/github-actions"


class StateStore:
    def __init__(
        self,
        repo_root: Path,
        *,
        state_dir: Path | None = None,
        git_runner: CommandRunner = run_command,
    ) -> None:
        self.repo_root: Path = repo_root.resolve()
        self.state_dir: Path = (
            state_dir or resolve_state_dir(self.repo_root, git_runner)
        ).resolve()
        self.active_path: Path = self.state_dir / "active.json"
        self.progress_path: Path = self.state_dir / "progress.json"
        self.last_observation_path: Path = self.state_dir / "last-observation.json"
        self.history_path: Path = self.state_dir / "history.jsonl"

    @contextmanager
    def exclusive(self) -> Generator[None]:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        with (self.state_dir / "observer.lock").open("a") as lock:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                msg = "an observation is already running; use status"
                raise ObserverError(msg) from exc
            yield

    def last_observation(self) -> dict[str, Any] | None:
        if not self.last_observation_path.exists():
            return None
        return self._load_json(self.last_observation_path)

    def arm(self, request: ActiveRequest) -> None:
        if self.active_path.exists():
            msg = f"an observation is already active: {self.active_path}"
            raise ObserverError(msg)
        self.write_progress(request.baseline)
        self._write_json(self.active_path, active_request_to_json(request))

    def load_active(self) -> ActiveRequest | None:
        if not self.active_path.exists():
            return None
        try:
            payload = self._load_json(self.active_path)
        except FileNotFoundError:
            return None
        try:
            return active_request_from_json(payload)
        except (KeyError, TypeError, ValueError, ObserverError) as exc:
            quarantined = self._quarantine(self.active_path)
            msg = f"active observation state is corrupt: {quarantined}"
            raise ObserverError(msg) from exc

    def clear_active(self) -> None:
        self.active_path.unlink(missing_ok=True)

    def renew(self, previous: ActiveRequest, renewed: ActiveRequest) -> None:
        if self.load_active() != previous:
            msg = "active observation changed before renewal"
            raise ObserverError(msg)
        if renewed.target != previous.target or renewed.baseline != previous.baseline:
            msg = "renewal cannot change the observed target or baseline"
            raise ObserverError(msg)
        self._write_json(self.active_path, active_request_to_json(renewed))

    def write_progress(self, snapshot: Snapshot) -> None:
        self._write_json(self.progress_path, snapshot_to_json(snapshot))

    def latest(self, request: ActiveRequest) -> Snapshot:
        if not self.progress_path.exists():
            return request.baseline
        progress = snapshot_from_json(self._load_json(self.progress_path))
        return progress if progress.target == request.target else request.baseline

    def write_last_observation(self, result: WaitResult) -> None:
        self._write_json(self.last_observation_path, wait_result_to_json(result))

    def append_duration(self, sample: DurationSample) -> None:
        existing_samples = self.load_history()
        identity = (sample.repository, sample.run_id, sample.attempt)
        identities = {
            (existing.repository, existing.run_id, existing.attempt)
            for existing in existing_samples
        }
        if identity in identities:
            return
        self._write_history([*existing_samples, sample])

    def load_history(self) -> list[DurationSample]:
        if not self.history_path.exists():
            return []
        return self._parse_history(self.history_path.read_text(encoding="utf-8").splitlines())

    def export_profile(self, output: Path | None = None) -> dict[str, Any]:
        destination = output or self.repo_root / ".ci/github-actions-duration-profile.json"
        profile = build_duration_profile(self.load_history())
        self._write_json(destination, profile)
        return profile

    def _parse_history(self, lines: list[str]) -> list[DurationSample]:
        samples: list[DurationSample] = []
        for line_number, raw in enumerate(lines, start=1):
            if not raw.strip():
                continue
            try:
                samples.append(duration_sample_from_json(json.loads(raw)))
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                msg = f"duration history is corrupt at {self.history_path}:{line_number}"
                raise ObserverError(msg) from exc
        return samples

    def _write_history(self, samples: list[DurationSample]) -> None:
        lines = [
            json.dumps(
                {"schemaVersion": STATE_VERSION, **dataclasses.asdict(value)},
                sort_keys=True,
                separators=(",", ":"),
            )
            for value in samples
        ]
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.history_path.with_name(self.history_path.name + ".tmp")
        _ = temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        _ = temporary.replace(self.history_path)

    def _write_json(self, path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        _ = temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        _ = temporary.replace(path)

    def _load_json(self, path: Path) -> dict[str, Any]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise
        except (OSError, json.JSONDecodeError) as exc:
            quarantined = self._quarantine(path)
            msg = f"state file is corrupt: {quarantined}"
            raise ObserverError(msg) from exc
        if not isinstance(payload, dict):
            quarantined = self._quarantine(path)
            msg = f"state file is corrupt: {quarantined}"
            raise ObserverError(msg)
        return cast("dict[str, Any]", payload)

    def _quarantine(self, path: Path) -> Path:
        timestamp = utc_now().replace("-", "").replace(":", "")
        quarantined = path.with_name(f"{path.stem}.corrupt-{timestamp}{path.suffix}")
        _ = path.replace(quarantined)
        return quarantined
