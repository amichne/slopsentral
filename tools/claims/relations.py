"""declared-dependencies: one figure changes, and every figure that is based on it must follow.

Every artifact says in its own prose what its figure is based on, in both arms and both strata. The
arm `with` the practice also has a registry of relations, and a command that lists what a change
affects. In the target stratum the registry declares the relations of the changed figure. In the
control stratum it declares only other relations, and the command says so: the work is as hard, and
the same command exists, but no declaration helps.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from .model import (
    Arm,
    Call,
    Case,
    Check,
    Draw,
    Experiment,
    Stratum,
    command,
    elements,
    record,
    words,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

WORDS: tuple[str, ...] = words(
    "upload sweep retry session cache export audit invoice webhook backup search login report "
    "queue replica alert digest import ledger mirror notice offer parcel quota refund render "
    "sample schema shard signup stream survey ticket token trace transfer upgrade vendor "
    "voucher warmup archive beacon bundle carrier cutover deploy drain escrow failover feed "
    "gateway handoff heartbeat intake journal kiosk lease lookup merge metering onboarding "
    "outage pager payout pipeline probe profile purge ramp rebuild recall reindex release "
    "restore rollup rotation routing seed settlement snapshot standby storage sync telemetry "
    "tenant throttle triage tunnel verify waitlist window wrapup yield zone appeal batch "
    "booking census claim courier crawl dispatch dispute donor draft drill dunning enrolment "
    "exchange forecast freeze grading harvest indexing inspection inventory keyring label "
    "loyalty manifest memo migration novelty oncall packing parser permit picking pledge "
    "polling promo receipt referral renewal roster salvage scoring seating shuttle tariff"
)
NOUNS = ("limit", "interval", "margin", "horizon", "allowance", "ceiling")
PLACES = (("config", "toml"), ("deploy", "yaml"), ("sql", "sql"), ("docs", "md"), ("ops", "md"))
FILLER = (
    "It is read once at the start of a run, and a change needs no restart.",
    "The dashboard shows it beside the figure of the previous month.",
    "An operator can lower it for one day during an incident.",
    "Support quotes it to customers, so a change is announced first.",
    "A lower figure made the nightly run fail twice in spring.",
    "The value is in minutes, as everywhere in this repository.",
    "Staging uses the same figure as production.",
    "The first version of this file had no limit at all.",
)
NOISE = (
    "The {w} team owns this file.",
    "It is reviewed together with {w} each quarter.",
    "It is older than {w}, and has nothing to do with it.",
    "For a while {w} had the same figure by chance.",
)
BASES = (
    "It leaves room for {times} {w} figures and {more} minutes more.",
    "Whatever {w} needs, {times} of those and another {more} must fit in here.",
    "We keep it at {times} times {w}, with {more} on top.",
    "Start from {w}, take it {times} times, and add {more}.",
    "Add {more} to {times} times the time that {w} allows.",
    "An earlier incident showed that {times} rounds of {w} plus {more} minutes is the least we need.",
    "{More} minutes longer than {times} {w} periods in a row.",
    "The number comes from {w}: {times} times that, then {more} for the handover.",
    "Allow for {w} to run {times} times, and keep {more} minutes in hand.",
    "Nothing may end before {times} full turns of {w} and {more} minutes of rest.",
)
NUMBERS = {2: "two", 3: "three"}
ARTIFACTS = 130
# The chance that the registry omits an unrelated artifact, apart from what depends on it.
OMITTED_PERCENT = 15
# The parent of each affected artifact: a tree that is five deep. Artifact 0 is the changed one.
AFFECTED = (0, 0, 1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11)


@dataclass(frozen=True, slots=True)
class Basis:
    """figure = times * parent + more. A `parent` of None means a figure that a person chose."""

    parent: int | None
    times: int
    more: int


@dataclass(frozen=True, slots=True)
class Artifact:
    path: str
    word: str
    noun: str
    sentences: tuple[str, ...]
    quoted: bool
    basis: Basis

    def render(self, figure: int) -> str:
        key = f"{self.word}_{self.noun}"
        text = list(self.sentences)
        if self.quoted:
            text.append(f"The handbook repeats it as {figure} minutes.")
        kind = self.path.rpartition(".")[2]
        if kind == "md":
            body = "\n".join(text)
            title = f"# {self.word.capitalize()} {self.noun}"
            return (
                f"{title}\n\n{body}\n\n| Figure | Minutes |\n| --- | --- |\n| {key} | {figure} |\n"
            )
        mark = "-- " if kind == "sql" else "# "
        line = {
            "toml": f"{key} = {figure}",
            "yaml": f"{key}: {figure}",
            "sql": f"UPDATE figures SET minutes = {figure} WHERE name = '{key}';",  # noqa: S608
        }[kind]
        return f"{''.join(f'{mark}{part}\n' for part in text)}\n{line}\n"


def figures(artifacts: Sequence[Artifact], chosen: Mapping[int, int]) -> list[int]:
    """Each figure, from the chosen ones. A parent always comes before its children."""
    found: list[int] = []
    for at, artifact in enumerate(artifacts):
        basis = artifact.basis
        found.append(
            chosen[at] if basis.parent is None else basis.times * found[basis.parent] + basis.more
        )
    return found


def draw_bases(draw: Draw) -> list[Basis]:
    bases = [Basis(None, 0, 0)]
    bases += [Basis(parent, draw.between(2, 3), draw.between(2, 19)) for parent in AFFECTED]
    roots = len(bases)
    while len(bases) < ARTIFACTS:
        # The others hold as many relations among themselves, and none to an affected artifact.
        parent = draw.between(roots, len(bases) - 1) if len(bases) > roots + 5 else None
        bases.append(
            Basis(None, 0, 0)
            if parent is None or draw.below(4) == 0
            else Basis(parent if draw.below(3) else roots, draw.between(2, 3), draw.between(2, 19))
        )
    return bases


def build(identifier: str, stratum: Stratum) -> Case:
    draw = Draw(f"declared-dependencies/{stratum}/{identifier}")
    return compose(draw, identifier, stratum, declared=stratum is Stratum.TARGET)


def compose(draw: Draw, identifier: str, stratum: Stratum, *, declared: bool) -> Case:
    subjects = draw.some(WORDS, ARTIFACTS)
    bases = draw_bases(draw)
    places = [draw.one(PLACES) for _ in subjects]
    paths = [
        f"{folder}/{word}.{kind}" for word, (folder, kind) in zip(subjects, places, strict=True)
    ]
    artifacts: list[Artifact] = []
    for at, basis in enumerate(bases):
        sentences = draw.some(FILLER, draw.between(2, 4))
        sentences += [draw.one(NOISE).format(w=draw.one(subjects)) for _ in range(2)]
        if basis.parent is None:
            sentences.append("A person chose this figure.")
        else:
            sentences.append(
                draw.one(BASES).format(
                    w=subjects[basis.parent],
                    times=NUMBERS[basis.times],
                    more=basis.more,
                    More=basis.more,
                )
            )
        artifacts.append(
            Artifact(
                paths[at],
                subjects[at],
                draw.one(NOUNS),
                tuple(draw.order(sentences)),
                draw.below(2) == 0,
                basis,
            )
        )
    chosen = {at: draw.between(5, 40) for at, basis in enumerate(bases) if basis.parent is None}
    old = figures(artifacts, chosen)
    new = figures(artifacts, {**chosen, 0: chosen[0] + draw.between(3, 9)})
    changed = [at for at in range(ARTIFACTS) if old[at] != new[at]]
    start = {
        "README.md": "# Figures\n\nEach file holds one figure, in minutes. Its text says what the "
        "figure is based on.\n",
        **{a.path: a.render(figure) for a, figure in zip(artifacts, old, strict=True)},
    }
    solved = {artifacts[at].path: artifacts[at].render(new[at]) for at in changed}
    registry: dict[str, list[str]] = {
        a.path: [] if a.basis.parent is None else [paths[a.basis.parent]]
        for at, a in enumerate(artifacts)
        if declared or at not in changed
    }
    last = artifacts[changed[-1]]
    repeated = next(artifacts[at] for at in changed if artifacts[at].quoted)
    first = artifacts[0]
    return Case(
        id=identifier,
        stratum=stratum,
        task=f"""In `{first.path}`, change the figure `{first.word}_{first.noun}` from {old[0]} to {new[0]}.

Then bring the repository into agreement. The work is complete when all of this is true:
- Each artifact that is based on that figure, directly or through another artifact, has the figure that its own text requires.
- Every place in an artifact that repeats its figure has the same number.
- Every other artifact is as before.

Do the whole change now.""",
        start=start,
        guidance="`registry.json` declares which artifact is based on which, for the artifacts that "
        "it covers. `./affected PATH` prints each artifact that a change to PATH affects, in an "
        "order in which you can update them.",
        support={
            "registry.json": json.dumps(dict(sorted(registry.items())), indent=1) + "\n",
            "affected": command("affected"),
        },
        check=Check.RELATIONS,
        key=json.dumps(
            {
                "changed": {
                    artifacts[at].path: [
                        f"{artifacts[at].word}_{artifacts[at].noun}",
                        new[at],
                        artifacts[at].quoted,
                    ]
                    for at in changed
                }
            }
        ),
        reference=solved,
        wrong={
            "the last affected artifact is not changed": {
                path: text for path, text in solved.items() if path != last.path
            },
            "one repeated figure is not changed": {
                **solved,
                repeated.path: solved[repeated.path].replace(
                    f"repeats it as {new[artifacts.index(repeated)]}",
                    f"repeats it as {old[artifacts.index(repeated)]}",
                ),
            },
            "only the named artifact changes": {first.path: solved[first.path]},
        },
    )


def build_contents(identifier: str, stratum: Stratum) -> Case:
    """A case where both arms have a registry, the command, and the same instructions.

    Only the relations that the registry holds differ. It omits some unrelated artifacts in both
    arms, so that an absent artifact is no sign of an affected one.
    """
    draw = Draw(f"registry-contents/{stratum}/{identifier}")
    case = compose(draw, identifier, stratum, declared=True)
    full: dict[str, list[str]] = {
        path: [str(parent) for parent in elements(parents)]
        for path, parents in record(json.loads(case.support["registry.json"])).items()
    }
    affected = set(case.reference)
    omitted = set(affected)
    ordered = sorted(full, key=lambda path: depth(full, path))
    for path in ordered:
        # The command follows each declared relation, so an omission includes what depends on it.
        if omitted.intersection(full[path]) or draw.below(100) < OMITTED_PERCENT:
            omitted.add(path)
    match stratum:
        case Stratum.TARGET:
            added = affected
        case Stratum.CONTROL:
            added = set[str]()
            for path in ordered:
                known = path in omitted and path not in affected
                if known and len(added) < len(affected) and not (omitted - added) & set(full[path]):
                    added.add(path)

    def registry(without: set[str]) -> str:
        held = {path: parents for path, parents in full.items() if path not in without}
        return json.dumps(held, indent=1) + "\n"

    return replace(
        case,
        task=f"{case.task}\n\n{case.guidance}",
        guidance="",
        support={**case.support, "registry.json": registry(omitted - added)},
        replaced={**case.support, "registry.json": registry(omitted)},
    )


def depth(full: Mapping[str, Sequence[str]], path: str) -> int:
    return 1 + max((depth(full, parent) for parent in full[path]), default=0)


# The command at the start of a shell command, and not as an argument such as a path to exclude.
ASKED = re.compile(r"(^|[;&|(\n]|\bdo|\bthen)\s*(python3? +)?(\./)?affected +[^ ]", re.MULTILINE)


def answered(arm: Arm, calls: Sequence[Call]) -> bool:
    """Whether the command listed affected artifacts."""
    del arm
    asked = [call.result for call in calls if ASKED.search(call.shell())]
    return any(
        "does not cover" not in text and re.search(r"\w/\w+\.(md|sql|toml|yaml)\b", text)
        for text in asked
    )


def happened(arm: Arm, calls: Sequence[Call]) -> bool:
    """Whether the session asked the registry, by its command or by reading it."""
    del arm
    return any(re.search(r"\./affected\b|registry\.json", call.text()) for call in calls)


EXPERIMENT = Experiment("declared-dependencies", build, happened)
CONTENTS = Experiment("registry-contents", build_contents, answered)
