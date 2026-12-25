from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from issue_backend_types import Backend, IssueBackendError

if TYPE_CHECKING:
    from collections.abc import Mapping

BACKEND_ENVIRONMENT_VARIABLE = "EFFECTIVE_DELIVERY_ISSUE_BACKEND"
GITHUB_REPOSITORY_ENVIRONMENT_VARIABLE = "EFFECTIVE_DELIVERY_GITHUB_REPOSITORY"
GITHUB_REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


@dataclass(frozen=True)
class GitHubRepository:
    owner: str
    name: str

    @classmethod
    def parse(cls, raw: str) -> GitHubRepository:
        value = raw.strip()
        if not GITHUB_REPOSITORY_PATTERN.fullmatch(value):
            failure_id = "GITHUB_REPOSITORY_INVALID"
            raise IssueBackendError(
                failure_id,
                f"{GITHUB_REPOSITORY_ENVIRONMENT_VARIABLE} must use owner/repository syntax.",
                "SET_GITHUB_REPOSITORY",
            )
        owner, name = value.split("/", maxsplit=1)
        return cls(owner=owner, name=name)

    def __str__(self) -> str:
        return f"{self.owner}/{self.name}"


def resolve_backend(
    explicit: str | None,
    environment: Mapping[str, str] = os.environ,
) -> Backend:
    raw = explicit if explicit is not None else environment.get(BACKEND_ENVIRONMENT_VARIABLE)
    if raw is None or not raw.strip():
        failure_id = "BACKEND_REQUIRED"
        raise IssueBackendError(
            failure_id,
            f"Set --backend or {BACKEND_ENVIRONMENT_VARIABLE} to github or jira.",
            "SELECT_SUPPORTED_BACKEND",
        )
    normalized = raw.strip().upper()
    try:
        return Backend(normalized)
    except ValueError as error:
        failure_id = "BACKEND_UNSUPPORTED"
        raise IssueBackendError(
            failure_id,
            f"Set --backend or {BACKEND_ENVIRONMENT_VARIABLE} to github or jira.",
            "SELECT_SUPPORTED_BACKEND",
        ) from error


def resolve_github_repository(
    environment: Mapping[str, str] = os.environ,
) -> GitHubRepository:
    raw = environment.get(GITHUB_REPOSITORY_ENVIRONMENT_VARIABLE)
    if raw is None:
        failure_id = "GITHUB_REPOSITORY_REQUIRED"
        raise IssueBackendError(
            failure_id,
            f"Set {GITHUB_REPOSITORY_ENVIRONMENT_VARIABLE} to owner/repository.",
            "SET_GITHUB_REPOSITORY",
        )
    return GitHubRepository.parse(raw)
