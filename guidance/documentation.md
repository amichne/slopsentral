# Maintain source-backed documentation

The guides in `docs/` and `guidance/` and each `AGENTS.md` state the operating facts of this repository.
An `AGENTS.claims` ledger or an embedded OKF ledger pins each material fact to the source evidence that makes it true.
The [claim ledger command](../source/skills/code-knowledge-base/scripts/knowledge_ledger.py) judges every claim against the current tree.

## Choose the owner

Give each fact one home: one sentence in the guide or `AGENTS.md` that owns its surface.
Other documents cite the claim by reference instead of restating the fact.
Source code, tests, manifests, schemas, and workflow definitions are the authorities.
Generated provider trees and installed caches are consumers.
The [glossary](../docs/GLOSSARY.md) supplies provisional definitions from `glossary.json`; reuse it instead of creating a second glossary.
Keep current behavior, accepted decisions, and unknowns distinct.
Git history keeps retired audits and dated benchmark results.
No documentation command installs a plugin, publishes a release, or merges a change.

## User pages

The directory states the reader. `docs/` and `README.md` are for people who install and use the plugins. `guidance/` is for people and agents that change this repository.

| Page | Holds |
| --- | --- |
| [README](../README.md) | The purpose, the first command, and the plugin choice |
| [Install](../docs/cli-install.md) | Steps, the conditions to watch for, and recovery |
| [Capabilities](../docs/capabilities.md) | The kinds of asset, their roles, and when each one appears |
| [Principles](../docs/principles.md) | The reasons for the design, at the level of the whole system |
| [Evidence](../docs/evidence.md) | Each claim that an experiment tested, its result, and its limits |
| [Command reference](../docs/cli-reference.md), [Pi](../docs/pi-install.md), [Session audit](../docs/session-audit.md) | Options and exact behavior |

Put a sentence on a user page only when it changes what a user does, expects, or watches for.
State a guarantee as the result that the user gets. Put its mechanism in `guidance/`.

## Declare a claim

A claim is one sentence that its host section states verbatim or cites by reference.
Verbatim matching ignores whitespace differences but keeps Markdown syntax, such as backticks and link targets.
Declare it in the `AGENTS.claims` file next to its host, or in the root [ledger](../AGENTS.claims):

```text
claim python-gate "Run `python3 tools/toolchain.py run -- slopsentral-check` for Ruff, strict Pyrefly with full type coverage, and pytest under the exact uv pin."
  in guidance/verification.md#python
  pins symbol tools/python_checks/gates.py::plan
  pins key pyproject.toml#/tool/pyrefly/preset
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

## Embed a claim in an OKF concept

For an Open Knowledge Format 0.2 concept, use the [optional frontmatter extension](../source/skills/code-knowledge-base/references/claim-ledger.md#okf-02-concepts).
Put the same ledger text in a YAML literal block under `x-slopsentral-claims`.
The `in` line names a section of the concept itself.
Cite an embedded claim with `[the gate](../docs/knowledge/gates.md?x-slopsentral-claim=gate-command#checks)`.
Both formats share the same IDs, checks, and `knowledge.lock`. Declare each fact once.

## Cite a claim

A sidecar claim reference is a link to the declaring ledger with the claim ID as its fragment.
Write it relative to the page, such as `[the version owner](AGENTS.claims#version-owner)`.
A reference in the host section binds a paraphrase of the claim.
A reference in any other section is a mention, and the claim's state applies to it.
An unknown ledger or ID stops `check` with `UNKNOWN_SIDECAR` or `UNKNOWN_CLAIM`.
A link to a ledger without an ID is an ordinary link.

The bound passage is the smallest paragraph, list item, or table row that holds the reference.
`knowledge.lock` records a digest of each bound passage and of the claim statement at review.
A verbatim host needs no such record.
Never also link the claim's evidence from that passage: `check` reports `DUPLICATE_REFERENCE`.
A renderer gets the evidence from the ledger through the script's `project` function, as the [site projector](mintlify.md#cite-claims-on-the-site) does.

## Check and confirm

```sh
python3 tools/toolchain.py run -- slopsentral-knowledge check
python3 tools/toolchain.py run -- slopsentral-knowledge impact tools/python_checks/gates.py
python3 tools/toolchain.py run -- slopsentral-knowledge confirm python-gate
```

`check` exits nonzero when a claim or mention is not `VALID`, a passage repeats evidence, a local link or anchor is missing, or a host is unreachable.
It uses no network and gives the same result for the same tree.
It skips links in trees that `.gitattributes` marks `linguist-generated` or `-knowledge-links`.
CI runs `check` in the Validate Source workflow.
Before you change a file, run `impact` on it to list the claims that pin, require, host, or reference it.

| State | Meaning | Action |
| --- | --- | --- |
| `VALID` | Every edge and reviewed passage holds. | None. |
| `DETACHED` | The host section has neither the sentence nor a reference, or a reviewed mention lost its reference. | Update the ledger statement, restore the reference, or confirm the removal. |
| `BROKEN` | An anchor is missing, ambiguous, or unsupported. | Rebind the anchor or retract the claim. |
| `STALE` | Pinned content differs from `knowledge.lock`, or a referencing passage needs review: `passage changed`, `statement changed`, or `not yet reviewed`. | Re-read the evidence and the passage, then fix the text or confirm the claim. |
| `SUSPECT` | A `depends-on` claim, or the claim that a mention cites, is not valid. | Fix that root claim. `why ID` shows the chain. |

Only `confirm` writes `knowledge.lock`.
Run it in the same change, after you re-read the evidence, the host sentence, and each referencing passage.
`confirm ID` records the claim's evidence and every passage that cites it.
`confirm --mention PATH ID` records only the mentions on that page.
Never confirm a claim only to silence a `STALE` result.
Review the lock diff with the change.
`retract ID` removes a claim and names the host sentence and the references to delete.

## Probe external links on schedule

`links --external` is not part of the main workflow, because its result depends on the network.
The Link liveness workflow runs it weekly and on request, and keeps its JSON report:

```sh
python3 tools/toolchain.py run -- slopsentral-knowledge links --external --json
```

It probes each distinct http(s) link in authored Markdown with `HEAD`, then `GET`.
Each link is `LIVE`, `MOVED` (a permanent redirect, with its target), `DEAD` (404 or 410), `RESTRICTED` (401, 403, 429, or another refusal), or `UNREACHABLE`.
It fails on `DEAD`, or on `UNREACHABLE` after one retry. `RESTRICTED` means unknown, not dead.
A private GitHub page reads as `DEAD`, because GitHub answers 404 without credentials.

## Examine prose and report evidence

```sh
python3 tools/toolchain.py run -- slopsentral-prose changed
uv run --locked --script source/skills/controlled-technical-writing/scripts/check_glossary.py docs/glossary.json --check-render docs/GLOSSARY.md
```

The prose command uses the pinned Vale 3.24.0 procedure and the repository glossary.
It reports only findings on lines that the change adds or edits, in Markdown and MDX that is not generated.
A BLOCKING finding names its exact edit and fails the command.
ADVISORY findings appear in the local report for the author and never fail it.
The [prose policy](../source/skills/controlled-technical-writing/references/prose-policy.md) lists the rules of each tier.
The Prose workflow runs the same command on every pull request and annotates each BLOCKING finding.
A readability score cannot establish comprehension.
