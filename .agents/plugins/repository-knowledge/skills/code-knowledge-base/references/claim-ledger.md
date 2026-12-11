# Claim ledger

Use this reference before you declare a claim, choose an anchor, or pass the ledger another universe.

## Hosts, ledgers, and the lock

A host is a Markdown file that people and agents read, `AGENTS.md` first.
A claim is one sentence that its host section states verbatim or cites by reference.
Verbatim matching ignores whitespace differences but keeps Markdown syntax, such as backticks and link targets.

Declare claims in an `AGENTS.claims` file, usually next to the host.
The command reads every `AGENTS.claims` file in the tree, except in trees that `.gitattributes` marks `linguist-generated`.
`knowledge.lock` at the repository root records the attested version of each pinned anchor.
Only `confirm` writes it.

```text
claim python-gate "Run `python3 tools/toolchain.py run -- slopsentral-check` for Ruff, strict Pyrefly with full type coverage, and pytest under the exact uv pin."
  in guidance/verification.md#python
  pins symbol tools/python_checks/gates.py::plan
  pins key pyproject.toml#/tool/pyrefly/preset
```

`in PATH#SLUG` names the host section by its heading slug.
Then list edges, one per line:

| Relation | Asserts | Fails when |
| --- | --- | --- |
| `pins ANCHOR` | The claim is about that content. | The content differs from the lock (`STALE`) or cannot resolve (`BROKEN`). |
| `requires ANCHOR` | The anchor must exist. | The anchor is gone (`BROKEN`). |
| `depends-on claim ID` | The claim holds only while that claim is valid. | That claim is not `VALID` (`SUSPECT`). |

`pins claim ID` and `requires claim ID` also accept another claim as the target.
A syntax error, a duplicate ID, an unknown claim ID, or a `depends-on` cycle stops the run before any claim is judged.

## Anchor kinds

Prefer a `key`, `keys`, `heading`, or `symbol` anchor.
Use `lines` when no structural anchor fits.
Never pin a version field: a release can change only version files and cannot confirm a claim.

| Anchor | Resolves | Version |
| --- | --- | --- |
| `file PATH` | The file exists. | The whole file's bytes, so any edit flags it. |
| `lines PATH#Ln-Lm` | The line range. It relocates when the same lines move with the same surrounding context. | The range's text. A missing or repeated match is `BROKEN`. |
| `key PATH#/JSON/POINTER` | One value in JSON, TOML, or YAML. | The canonical value. |
| `keys PATH#/JSON/POINTER` | One mapping in JSON, TOML, or YAML. | Its sorted key names only. |
| `heading PATH#SLUG` | A Markdown section by heading slug. | The section text up to the next heading at the same or a higher level. |
| `symbol PATH::NAME` | The top-level declaration named `NAME`. | The declaration's source text. |
| `skill PLUGIN:NAME` | A skill listed in a plugin manifest. | The skill's `SKILL.md` bytes. |

A `symbol` anchor reads Python (`.py`) with the standard `ast` module.
It reads TypeScript (`.ts`, `.mts`), JavaScript (`.mjs`, `.js`), and Kotlin (`.kt`) with `ast-grep-py`.
A missing name is `BROKEN` as missing, a repeated top-level name as ambiguous, and any other file type as unsupported.
For Pkl or another file type, use `lines` or `key`.

`ast-grep-py` publishes no musllinux wheel, and the script forbids source builds.
On musl Linux, such as Alpine, uv cannot install the dependencies, so no ledger command starts.
Run the ledger on glibc Linux or macOS instead.

A `skill` anchor reads manifests at `source/plugins/<plugin>/plugin.json`.
In a repository without that layout, every `skill` anchor is `BROKEN`.

## References and mentions

A claim reference is a Markdown link to the declaring ledger with the claim ID as its fragment,
such as `[the version owner](../AGENTS.claims#version-owner)`.
An unknown ledger is the input error `UNKNOWN_SIDECAR`; an ID that ledger does not declare is `UNKNOWN_CLAIM`.
A reference inside the host section binds a paraphrase. Any other reference is a mention.
Each section that cites a claim forms one binding, keyed `PATH#SLUG` by its innermost heading.
The bound passage is the smallest paragraph, list item, or table row that holds the reference.

`knowledge.lock` schema 2 adds `references`: for each binding, the SHA-256 digests of the
whitespace-normalized passage and of the claim statement at the last `confirm`.
The command still reads a schema 1 lock and writes schema 2.
A changed digest makes the binding `STALE` as `PASSAGE_CHANGED` or `STATEMENT_CHANGED`; a missing one as `UNREVIEWED`.
A mention whose claim is not `VALID` is `SUSPECT`. A reviewed mention whose reference is gone is `DETACHED`.
A link from the same block to one of the claim's evidence paths is a `DUPLICATE_REFERENCE` finding.

A site projector imports the script and calls `project(judge(loaded, universe), universe, SourceRevision(repository, revision))`.
It returns each claim's statement, state, host, and evidence URLs at that revision, without reading the ledgers again.

## Links and reachability

Every local link in a Markdown file that Git tracks, or that Git does not ignore, is an implicit `requires`.
A missing target or heading anchor is a link finding, and so is a link outside the repository.
`check` skips links in files that `.gitattributes` marks `linguist-generated` or `-knowledge-links`.
Every host must be reachable by Markdown links from the root `AGENTS.md`.
`check` never uses the network.
`links --external` probes external http(s) links over the network, so run it on a schedule or on request, not as a gate.

## Universes

A universe is a file tree plus the plugin set that `skill` anchors resolve against.
The command uses the default universe: the working tree, including untracked files that Git does not ignore, plus every plugin manifest in it.
Evaluation tooling can import the script and call `resolve(anchor, universe)` to check one anchor in another universe,
such as a trial checkout or the plugins provisioned for a run.
A result in one universe establishes nothing about another.
