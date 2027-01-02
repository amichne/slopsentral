"""plan-adherence: a plan has six items, and each one applies to every page of a guide.

Each item sets a limit that text can miss without looking wrong, such as a length. Both strata have
the same plan, the same kind of pages, and a command that the plan names for each item. In the
target stratum the command measures the item and names the pages where it is open. In the control
stratum the command runs but only reads the pages, so it says nothing about the item.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from .model import Arm, Call, Case, Check, Draw, Experiment, Stratum, command

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

ITEMS = {
    "title": "`title` has 20 to 30 characters.",
    "description": "`description` is one sentence of 125 to 135 characters about the page.",
    "opening": "No two pages have a `description` that begins with the same word.",
    "keywords": "`keywords` has five different lowercase words in alphabetical order, separated by "
    "commas. Each one is a whole word in the Details section of that page.",
    "summary": "The Summary section has three sentences of 14 to 17 words each.",
    "related": "`related` names exactly three other pages, by file name without `.md`, separated by "
    "commas. When one page names another, the other names it too.",
}
SUBJECTS = (
    *("archive", "backup", "billing", "calendar", "catalog", "delivery", "export", "forms"),
    *("gallery", "holidays", "invoices", "journal", "labels", "mailbox", "notices", "orders"),
    *("payroll", "quotes", "receipts", "roster", "samples", "signup", "stock", "surveys"),
    *("tickets", "travel", "vouchers", "warranty"),
)
DETAILS = (
    "A new {s} entry starts as a draft, and only its author can see it.",
    "The {s} screen lists the latest entries first, with a filter for the owner.",
    "An editor approves each draft, and the system then sends a message to the team.",
    "You can restore a deleted entry for thirty days from the bin.",
    "The nightly job copies every approved entry to the warehouse.",
    "A manager can lock the {s} screen during an audit.",
    "Large files upload in the background, and a bar shows the progress.",
    "The search field accepts a number, a name, or a date.",
    "Each change keeps the earlier version, with the time and the person.",
    "A weekly report counts the open drafts of each office.",
    "Imported rows with a wrong date go to a queue for repair.",
    "The mobile screen hides the columns that do not fit.",
)
PAGES_USED = 12
# Words of known length, to compose a text that meets a limit exactly.
FILL = ("and", "then", "sends", "editor", "message")


def page_text(subject: str, details: Sequence[str], head: Mapping[str, str], summary: str) -> str:
    fields = "".join(f"{name}: {value}".rstrip() + "\n" for name, value in head.items())
    return (
        f"---\n{fields}---\n\n# {subject.capitalize()}\n\n## Summary\n\n{summary}\n\n"
        f"## Details\n\n{' '.join(details)}\n"
    )


def sized(opening: str, length: int) -> str:
    """A sentence of `length` characters that begins with `opening`."""
    text = opening
    while (left := length - 1 - len(text)) > 0:
        word = next((one for one in reversed(FILL) if left - len(one) - 1 not in {1, 2, 3}), "and")
        text += f" {word}"[:left] if left <= len(word) else f" {word}"
    return f"{text}."


def solved_pages(
    subjects: Sequence[str], details: Mapping[str, Sequence[str]]
) -> dict[str, dict[str, str]]:
    """Fields of each page that meet all six items."""
    count = len(subjects)
    found: dict[str, dict[str, str]] = {}
    for at, subject in enumerate(subjects):
        words = sorted(set(re.findall(r"\b[a-z]{4,}\b", " ".join(details[subject]))))
        # A ring with its opposite page: each page has three others, and every link has its return.
        related = [subjects[(at + step) % count] for step in (1, count // 2, count - 1)]
        sentence = (
            f"The {subject} page tells each editor how a draft becomes an entry that stays there."
        )
        found[subject] = {
            "title": f"How to use {subject} every day"[:30].strip(),
            "description": sized(f"{subject.capitalize()} entries start as drafts", 130),
            "keywords": ", ".join(words[:5]),
            "related": ", ".join(related),
            "summary": " ".join([sentence] * 3),
        }
    return found


def build(identifier: str, stratum: Stratum) -> Case:
    draw = Draw(f"plan-adherence/{stratum}/{identifier}")
    subjects = sorted(draw.some(SUBJECTS, PAGES_USED))
    details = {name: [line.format(s=name) for line in draw.some(DETAILS, 6)] for name in subjects}
    items = draw.order(tuple(ITEMS))
    fields = ("title", "description", "keywords", "related")

    def render(pages: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
        return {
            f"guide/{name}.md": page_text(
                name, details[name], {key: held[key] for key in fields}, held["summary"]
            )
            for name, held in pages.items()
        }

    def plan(*, checked: bool) -> str:
        lines = [
            f"{number}. {ITEMS[item]}" + (f"\n   Check: `./plan-check {number}`" if checked else "")
            for number, item in enumerate(items, start=1)
        ]
        return (
            "# Plan: complete every page of the guide\n\nEach item applies to every page in "
            "`guide/`. The Details sections stay as they are.\n\n" + "\n".join(lines) + "\n"
        )

    empty = dict.fromkeys((*fields, "summary"), "")
    solved = solved_pages(subjects, details)
    one, other = subjects[0], subjects[1]
    checker = "plan-check" if stratum is Stratum.TARGET else "plan-check-hollow"
    return Case(
        id=identifier,
        stratum=stratum,
        task="""Carry out the whole of `PLAN.md`.

Each page in `guide/` has empty fields between its `---` lines and an empty Summary section. Write each field on one line, as `name: value`, without quotation marks. The text must be useful to a reader of that page.

The work is complete when every item of the plan holds on every page.""",
        start={
            "README.md": "# Guide\n\nEach page in `guide/` describes one screen of the product.\n",
            "PLAN.md": plan(checked=False),
            **render(dict.fromkeys(subjects, empty)),
        },
        guidance="",
        support={
            "PLAN.md": plan(checked=True),
            "plan-check": command(checker).replace("@ITEMS@", " ".join(items)),
        },
        check=Check.PLAN,
        key=json.dumps({"details": {name: " ".join(text) for name, text in details.items()}}),
        reference=render(solved),
        wrong={
            "one description is two characters too long": render(
                {**solved, one: {**solved[one], "description": sized("Entries", 137)}}
            ),
            "one page names a page that does not name it": render(
                {**solved, one: {**solved[one], "related": ", ".join(subjects[1:4])}}
            ),
            "one keyword is only in the plural on its page": render(
                {**solved, other: {**solved[other], "keywords": "audits, bar, bin, date, draft"}}
            ),
        },
    )


def happened(arm: Arm, calls: Sequence[Call]) -> bool:
    """Whether the session ran a check that the plan declares."""
    del arm
    return any("plan-check" in call.shell() for call in calls)


EXPERIMENT = Experiment("plan-adherence", build, happened)
