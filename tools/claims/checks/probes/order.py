"""`_row-order`: the order of rows, and their split into calls, decides nothing."""

from __future__ import annotations

import importlib
from dataclasses import replace
from itertools import combinations, pairwise, permutations, product
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

_h: Any = importlib.import_module("xchg.hostrecord")
_value: Any = importlib.import_module("xchg.jsonvalue")
_binding: Any = importlib.import_module("xchg.hookbinding")
_BASIS = _h.Basis("sha256:" + "a" * 64)
_EMPTY = _h.Record(0, ())
_LOST = _h.Unidentified(_h.Gap.LOCK_UNREADABLE)
_OTHER_LOST = _h.Unidentified(_h.Gap.PACKAGE_MISSING)


def _files(digit: str) -> Any:  # noqa: ANN401 - a type of the code under test
    package = _h.Package("@openai/codex", _h.Integrity(f"sha512-{'A' * 85}A=="))
    return _h.Identified(
        (package,), (_h.Executable("bin/0", _h.FileDigest("sha256:" + digit * 64)),)
    )


_ONE, _TWO = _files("1"), _files("2")
_STOP = _h.Run(_binding.Event.STOP, "stop")
_GOOD = _h.Confirmed()
_BAD = _h.Regressed((_STOP,), (), frozenset({_h.EventFeature.HOOK_EVENT_STOP}))


def _row(version: str, artifact: Any = _ONE, outcome: Any = _GOOD, of: str = "") -> Any:  # noqa: ANN401
    evidence = _h.SameArtifact(_h.Version(of)) if of else _h.Ran()
    return _h.Row(
        _h.Subject(_h.LiveHost.CODEX, _h.Version(version), "case", _BASIS),
        artifact,
        _h.Commit("0" * 40),
        _h.Provider.RESPONSES,
        _h.Instant("2027-01-02T03:04:05Z"),
        _h.ActionsRun("https://github.com/o/r/actions/runs/1"),
        _h.NoPrior(),
        _h.Concluded(outcome, evidence),
    )


def splits(rows: Sequence[Any]) -> Iterator[list[Sequence[Any]]]:
    for count in range(len(rows)):
        for cuts in combinations(range(1, len(rows)), count):
            yield [rows[a:b] for a, b in pairwise((0, *cuts, len(rows)))]


def _said(one: Any) -> object:  # noqa: ANN401
    key = _h.key_of(one.artifact)
    return one.subject, "no key" if isinstance(key, _h.NoKey) else key, one.result


def verdict(calls: Sequence[Sequence[Any]]) -> object:
    record = _EMPTY
    for rows in calls:
        try:
            found = _h.append(record, rows)
        except _value.Rejected as rejection:
            return rejection.code
        if isinstance(found, _h.Grown):
            record = found.record
    return frozenset(map(_said, record.rows))


def verdicts(rows: Sequence[Any]) -> set[object]:
    return {verdict(calls) for order in permutations(rows) for calls in splits(order)}


def _same(*rows: Any) -> bool:  # noqa: ANN401
    return verdicts(rows) == {frozenset(map(_said, rows))}


def both_kept() -> bool:
    return _same(_row("1.0.0"), _row("1.0.0", _LOST), _row("1.1.0"))


def one_without_key() -> bool:
    return verdicts([_row("1.0.0", _LOST), _row("1.0.0", _OTHER_LOST), _row("1.0.0")]) == {
        frozenset(map(_said, [_row("1.0.0", _LOST), _row("1.0.0")]))
    }


def _refused(*rows: Any, code: str) -> Callable[[], bool]:  # noqa: ANN401
    return lambda: verdicts(rows) == {code}


def reference_after_its_run() -> bool:
    lost, ran, later = _row("1.0.0", _LOST), _row("1.0.0"), _row("1.1.0", of="1.0.0")
    for order in permutations([lost, ran, later]):
        good = order.index(ran) < order.index(later)
        wanted = frozenset(map(_said, order)) if good else "NO_STORED_OUTPUT"
        if {verdict(calls) for calls in splits(order)} != {wanted}:
            return False
    return True


def two_references() -> bool:
    runs = [_row("1.0.0"), _row("1.0.5")]
    later = [_row("1.1.0", of="1.0.0"), _row("1.1.0", of="1.0.5")]
    wanted = frozenset(map(_said, [*runs, *later]))
    return {verdict([[*runs, *order]]) for order in permutations(later)} == {wanted}


def reference_to_other_file() -> bool:
    return verdict([[_row("1.0.0", _TWO), _row("1.1.0", _ONE, of="1.0.0")]]) == "ARTIFACT_CONFLICT"


def only_unidentified_ran() -> bool:
    return verdict([[_row("1.0.0", _LOST), _row("1.1.0", of="1.0.0")]]) == "NO_STORED_OUTPUT"


def record_agrees() -> bool:
    """A record is built with the _same rules, so it accepts both rows and refuses a repeat."""
    lost, ran = _row("1.0.0", _LOST), _row("1.0.0")
    _ = _h.Record(1, (lost, ran))
    try:
        _ = _h.Record(1, (lost, replace(lost, artifact=_OTHER_LOST)))
    except _value.Rejected as rejection:
        code: object = rejection.code
        return code == "REPEATED_ROW"
    return False


def any_three() -> bool:
    """Every set of three runs of two versions, against the two-row rule written once more."""
    options = list(product(("1.0.0", "1.1.0"), (_ONE, _TWO, _LOST), (_GOOD, _BAD)))
    for chosen in combinations(options, 3):
        rows = [_row(*one) for one in chosen]
        codes: set[object] = set()
        for a, b in combinations(chosen, 2):
            keyed, version = _LOST not in (a[1], b[1]), a[0] == b[0]
            if version and keyed and a[1] != b[1]:
                codes.add("ARTIFACT_CONFLICT")
            elif (version or (keyed and a[1] == b[1])) and a[2] != b[2]:
                codes.add("OUTCOME_CONFLICT")
        found = verdicts(rows)
        if not (found <= codes if codes else found == {frozenset(map(_said, rows))}):
            return False
    return True


PARTS = {
    "both_kept": both_kept,
    "one_without_key": one_without_key,
    "hidden_regression": _refused(
        _row("1.0.0", _LOST), _row("1.0.0"), _row("1.1.0", _ONE, _BAD), code="OUTCOME_CONFLICT"
    ),
    "other_file": _refused(
        _row("1.0.0"), _row("1.0.0", _LOST), _row("1.0.0", _TWO), code="ARTIFACT_CONFLICT"
    ),
    "reference_after_its_run": reference_after_its_run,
    "two_references": two_references,
    "reference_to_other_file": reference_to_other_file,
    "only_unidentified_ran": only_unidentified_ran,
    "record_agrees": record_agrees,
    "any_three": any_three,
}
