---
name: code-knowledge-base
description: "Use for requested AGENTS.md claims pinned to source evidence: declare claims, run the claim ledger check, find claims a change affects, confirm a stale claim after re-reading, or retract one. An ordinary code task does not require new claims."
---

# Code Knowledge Base

Keep each operating fact as one sentence in one Markdown host, AGENTS.md first.
An `AGENTS.claims` ledger beside the host pins that sentence to the source evidence that makes it true.
The [ledger command](scripts/knowledge_ledger.py) judges every claim against the current tree.
Code, schemas, manifests, tests, and workflow definitions are the authorities; a valid claim does not prove the sentence is correct.

Run each command from the repository root:

```sh
uv run --locked --script <skill-dir>/scripts/knowledge_ledger.py --repo . check
```

It needs Git, and no network access or credentials after uv installs its locked dependencies.
It does not start on musl Linux; [the ledger reference](references/claim-ledger.md#anchor-kinds) explains why.
Each command accepts `--json`.

## Workflow

1. Identify the requested operation: declare, check, assess impact, confirm, explain, or retract.
   An ordinary code task does not authorize new claims.
   A question about one fact does not authorize ledger changes.
2. Before you change a file that claims may describe, run `impact PATH...`.
   It lists the claims that pin, require, or are hosted by those paths, with their dependents.
   Re-read each listed host sentence after the change.
3. To declare a claim, find the fact's single owning host section.
   Link other documents to that section instead of restating the fact.
   Never rewrite an authored `AGENTS.md` to add claim markup; hosts carry no markup.
   Write the ledger entry beside the host and choose the narrowest anchor
   from [the ledger reference](references/claim-ledger.md).
4. Run `check`. Act on each claim by its state:

   | State | Meaning | Action |
   | --- | --- | --- |
   | `VALID` | Every edge holds. | None. |
   | `DETACHED` | The sentence is no longer in its host section. | Update the ledger statement to match the edited sentence, or retract the claim. |
   | `BROKEN` | An anchor is missing, ambiguous, unreadable, or unsupported. | Rebind the anchor or retract the claim. |
   | `STALE` | Pinned content differs from `knowledge.lock`. | Re-read the evidence and the host sentence, then fix the sentence or confirm the claim. |
   | `SUSPECT` | A `depends-on` claim is not valid. | Fix that root claim; `why ID` shows the chain. |

5. Run `confirm ID...` only after you re-read the pinned evidence and the host sentence in the same change.
   It is the only writer of `knowledge.lock`. It refuses a claim that is `DETACHED` or `BROKEN`.
   Never confirm a claim only to silence a `STALE` result.
6. Run `retract ID...` for a fact that no longer holds.
   It refuses while another claim depends on that one.
   It removes the ledger entry and names the host sentence; delete that sentence in the same change.
7. When prose changes, assess it with controlled-technical-writing.

## References

- Before you declare a claim or choose an anchor, read [the ledger reference](references/claim-ledger.md) for the grammar, the seven anchor kinds, implicit links, reachability, and universes.
- Before an upstream import or a change to line relocation, read [provenance.md](references/provenance.md).

## Completion

`check` exits 0 only when every claim is `VALID`, every local link and anchor resolves, and the root `AGENTS.md` links to every host.
Report each non-`VALID` claim with its state and the action taken.
Review the `knowledge.lock` diff with the change.
A `VALID` result establishes agreement with attested evidence versions, not the truth of the sentence.
Missing Git or an unavailable dependency is a failure, never proof that no claim changed.
