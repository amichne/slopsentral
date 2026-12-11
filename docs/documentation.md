# Maintain source-backed documentation

The guides in `docs/` and `guidance/` and each `AGENTS.md` state the operating facts of this repository.
An `AGENTS.claims` ledger pins each material fact to the source evidence that makes it true.
The [claim ledger command](../source/skills/code-knowledge-base/scripts/knowledge_ledger.py) judges every claim against the current tree.

## Choose the owner

Give each fact one home: one sentence in the guide or `AGENTS.md` that owns its surface.
Other documents link to that section instead of restating the fact.
Source code, tests, manifests, schemas, and workflow definitions are the authorities.
Generated provider trees and installed caches are consumers.
The [glossary](GLOSSARY.md) supplies provisional definitions from `glossary.json`; reuse it instead of creating a second glossary.
Keep current behavior, accepted decisions, and unknowns distinct.
Git history keeps retired audits and dated benchmark results.
No documentation command installs a plugin, publishes a release, or merges a change.

## Declare a claim

A claim is one sentence that appears verbatim in one host section.
Matching ignores whitespace differences but keeps Markdown syntax, such as backticks and link targets.
Declare it in the `AGENTS.claims` file next to its host, or in the root [ledger](../AGENTS.claims):

```text
claim python-gate "Run `python3 tools/toolchain.py run -- slopsentral-check` for Ruff, strict Pyright, and pytest under the exact uv pin."
  in guidance/verification.md#python
  pins symbol tools/python_checks/gates.py::plan
  pins key pyproject.toml#/tool/pyright/typeCheckingMode
```

`pins` asserts that the claim is about that content. `requires` asserts that the anchor exists.
`depends-on claim ID` makes the claim true only while that claim is valid.
Prefer a `key`, `keys`, `heading`, or `symbol` anchor. Use `lines` when no structural anchor fits.
A `file` anchor hashes the whole file, so unrelated edits and version bumps flag it.
Never pin a version field: a release PR can change only version files and cannot confirm a claim.
A `symbol PATH::NAME` anchor hashes the source text of the top-level declaration named `NAME`.
It reads Python (`.py`), TypeScript (`.ts`, `.mts`), JavaScript (`.mjs`, `.js`), and Kotlin (`.kt`).
A missing name is `BROKEN` as missing, a repeated top-level name as ambiguous, and any other file type as unsupported.
Every host must be reachable by Markdown links from the root `AGENTS.md`.

## Check and confirm

```sh
python3 tools/toolchain.py run -- slopsentral-knowledge check
python3 tools/toolchain.py run -- slopsentral-knowledge impact tools/python_checks/gates.py
python3 tools/toolchain.py run -- slopsentral-knowledge confirm python-gate
```

`check` exits nonzero when a claim is not `VALID`, a local link or anchor is missing, or a host is unreachable.
It skips links in trees that `.gitattributes` marks `linguist-generated` or `-knowledge-links`.
CI runs `check` in the Validate Source workflow.
Before you change a file, run `impact` on it to list the claims that pin or require it.

| State | Meaning | Action |
| --- | --- | --- |
| `VALID` | Every edge holds. | None. |
| `DETACHED` | The sentence is no longer in its host section. | Update the ledger statement to match the edited sentence, or retract the claim. |
| `BROKEN` | An anchor is missing, ambiguous, or unsupported. | Rebind the anchor or retract the claim. |
| `STALE` | Pinned content differs from `knowledge.lock`. | Re-read the evidence, then fix the sentence or confirm the claim. |
| `SUSPECT` | A `depends-on` claim is not valid. | Fix that root claim. `why ID` shows the chain. |

Only `confirm` writes `knowledge.lock`.
Run it in the same change, after you re-read the evidence and the host sentence.
Never confirm a claim only to silence a `STALE` result.
Review the lock diff with the change.
`retract ID` removes a claim and names the host sentence to delete.

## Examine prose and report evidence

```sh
python3 tools/toolchain.py run -- slopsentral-prose changed
uv run --locked --script source/skills/controlled-technical-writing/scripts/check_glossary.py docs/glossary.json --check-render docs/GLOSSARY.md
```

The prose command uses the pinned Vale 3.24.0 procedure and the repository glossary.
Keep its JSON report and review findings at their reported locations.
GitHub annotates new warnings and all blocking findings. Repeated spelling
warnings share one annotation per word in each file. The report lists every location.
`ASSESSED` describes a completed assessment, without a promise of clean prose.
A readability score cannot establish comprehension.

## Change the shipped documentation runtime

Code Knowledge Base also ships an area-digest documentation runtime for other projects.
This repository no longer runs it on itself.
When you change that runtime or its package, run the independent-project check:

```sh
python3 tools/toolchain.py run -- node --test tools/tests/documentation-portability.test.mjs
```
