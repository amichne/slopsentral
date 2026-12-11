# Claim ledger

Use this reference before you declare a claim, choose an anchor, or pass the ledger another universe.

## Hosts, ledgers, and the lock

A host is a Markdown file that people and agents read, `AGENTS.md` first.
A claim is one sentence that appears verbatim in one host section.
Matching ignores whitespace differences but keeps Markdown syntax, such as backticks and link targets.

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

## Links and reachability

Every local link in a Markdown file that Git tracks, or that Git does not ignore, is an implicit `requires`.
A missing target or heading anchor is a link finding, and so is a link outside the repository.
`check` skips links in files that `.gitattributes` marks `linguist-generated` or `-knowledge-links`.
Every host must be reachable by Markdown links from the root `AGENTS.md`.

## Universes

A universe is a file tree plus the plugin set that `skill` anchors resolve against.
The command uses the default universe: the working tree, including untracked files that Git does not ignore, plus every plugin manifest in it.
Evaluation tooling can import the script and call `resolve(anchor, universe)` to check one anchor in another universe,
such as a trial checkout or the plugins provisioned for a run.
A result in one universe establishes nothing about another.
