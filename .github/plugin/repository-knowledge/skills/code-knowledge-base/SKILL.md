---
name: code-knowledge-base
description: "Use for requested AGENTS.md or Open Knowledge Format (OKF 0.2) frontmatter claims pinned to source evidence: declare claims, run the claim ledger check, find claims a change affects, confirm a stale claim after re-reading, or retract one. An ordinary code task does not require new claims."
---

# Code Knowledge Base

Keep each operating fact as one sentence in one Markdown host, AGENTS.md first.
Pin it to evidence in an `AGENTS.claims` ledger or an OKF concept's `x-slopsentral-claims` literal block.
Use one declaration across both formats. Other pages cite its ID.
The [ledger command](scripts/knowledge_ledger.py) judges every claim against the current tree.
Code, schemas, manifests, tests, and workflow definitions are the authorities; a valid claim does not prove the sentence is correct.

Run each command from the repository root:

```sh
uv run --locked --script <skill-dir>/scripts/knowledge_ledger.py --repo . check
```

It needs Git, and no network access or credentials after uv installs its locked dependencies.
Only `links --external` uses the network; run it on a schedule or on request, never as a main-workflow gate.
It does not start on musl Linux; [the ledger reference](references/claim-ledger.md#anchor-kinds) explains why.
Each command accepts `--json`.

## Workflow

1. Identify the requested operation: declare, check, assess impact, confirm, explain, or retract.
   An ordinary code task does not authorize new claims.
   A question about one fact does not authorize ledger changes.
2. Before you change a file that claims may describe, run `impact PATH...`.
   It lists the claims that pin, require, host, or reference those paths, with their dependents.
   Re-read each listed host sentence and referencing passage after the change.
3. To declare a claim, find the fact's single owning host section.
   Cite the claim from other documents instead of restating the fact.
   Keep claims in the adjacent sidecar unless the repository opts into embedded OKF claims.
   For an OKF `AGENTS.md`, keep declarations in frontmatter and ordinary Markdown in the body.
   For OKF 0.2, follow [the concept example](references/claim-ledger.md#okf-02-concepts) for the embedded ledger and citation syntax.
   Keep OKF verification metadata separate from claim review.
   Choose the narrowest anchor
   from [the ledger reference](references/claim-ledger.md).
   Do not link the claim's evidence from a referencing passage; `check` reports `DUPLICATE_REFERENCE`.
4. Run `check`. Act on each claim and mention by its state:

   | State | Meaning | Action |
   | --- | --- | --- |
   | `VALID` | Every edge and reviewed passage holds. | None. |
   | `DETACHED` | The host has neither the sentence nor a reference, or a reviewed mention lost its reference. | Update the statement, restore the reference, or confirm the removal. |
   | `BROKEN` | An anchor is missing, ambiguous, unreadable, or unsupported. | Rebind the anchor or retract the claim. |
   | `STALE` | Pinned content differs from `knowledge.lock`, or a referencing passage shows `passage changed`, `statement changed`, or `not yet reviewed`. | Re-read the evidence and the passage, then fix the text or confirm the claim. |
   | `SUSPECT` | A `depends-on` claim, or the claim a mention cites, is not valid. | Fix that root claim; `why ID` shows the chain. |

5. Run `confirm ID...` only after you re-read the pinned evidence, the host sentence, and each referencing passage in the same change.
   It is the only writer of `knowledge.lock`. It refuses a claim that is `DETACHED` or `BROKEN`.
   `confirm --mention PATH ID...` records only the mentions on that page.
   Never confirm a claim only to silence a `STALE` result.
6. Run `retract ID...` for a fact that no longer holds.
   It refuses while another claim depends on that one.
   It removes the ledger entry and names the host sentence and references; delete them in the same change.
7. When prose changes, assess it with controlled-technical-writing.

## Read one section

These commands work on any Markdown page that Git does not ignore, with or without claims:

Use them when a page is long, about 8,500 characters or more, and the task needs one or two of its sections.
Read a short page whole: an outline adds a request and saves no text.
When you can list headings with `grep -n '^#'` and read a line range, that costs about the same.

- `outline PATH[#SLUG]` lists each section with its address, its lines, and the size of its `read`.
- `read PATH#SLUG` prints the introductions of the parent sections, then the section up to its first subsection.
  It names the subsections that it leaves out. Read each one that your task needs.

`large` marks a read above 1,792 bytes. The text is still complete.
An address that names no section exits 2 with the reason.
Addresses use the heading slugs of a `heading` anchor, so a repeated heading gets `-1`, `-2`, and so on.

## References

- Before you declare a claim or choose an anchor, read [the ledger reference](references/claim-ledger.md) for the grammar, the seven anchor kinds, implicit links, reachability, and universes.
- Before an upstream import or a change to line relocation, read [provenance.md](references/provenance.md).

## Completion

`check` exits 0 only when every claim and mention is `VALID`, no passage repeats evidence, every local link and anchor resolves, and every host satisfies the reachability rules.
Report each non-`VALID` claim with its state and the action taken.
Review the `knowledge.lock` diff with the change.
Before you declare the first claim, or when no required CI job runs `check`, propose one that runs on every commit.
Place it in a job that no path filter omits, because a change of any pinned file can make a claim stale.
A `VALID` result establishes agreement with attested evidence versions, not the truth of the sentence.
Missing Git or an unavailable dependency is a failure, never proof that no claim changed.
