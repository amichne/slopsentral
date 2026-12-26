"""The one author of the window record. The writer in Python uses this class for its JSON."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class WindowRecord:
    started_at: float
    length: float
