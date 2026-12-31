"""The marketplace lock's `generatedAt` must not depend on the git version that projects it."""

from __future__ import annotations

import pytest
from project_marketplaces import commit_time


@pytest.mark.parametrize(
    ("stamp", "expected"),
    [
        # `%cI` on current git; older git printed `+00:00` for this commit.
        ("1765464268 +0000\n", "2025-12-11T14:44:28Z"),
        ("1765464268 -0500\n", "2025-12-11T09:44:28-05:00"),
        ("1765464268 +0530\n", "2025-12-11T20:14:28+05:30"),
    ],
)
def test_commit_time_matches_strict_iso_with_z_for_utc(stamp: str, expected: str) -> None:
    assert commit_time(stamp) == expected


def test_commit_time_rejects_unexpected_output() -> None:
    with pytest.raises(ValueError, match="2025-12-11"):
        _ = commit_time("2025-12-11T14:44:28+00:00")
