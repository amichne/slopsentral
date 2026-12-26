"""Recorded debt: `baseline.tsv` holds the count of these findings."""

from typing import cast


def label(raw: object) -> str:
    return cast("str", raw)
