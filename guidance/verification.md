# Verification

Run the checks for each surface the change touches. `npm run verify` runs the
full local gate. [The toolchain manifest](../tools/toolchain.json) pins every
external tool; run commands outside npm scripts through
`python3 tools/toolchain.py run --`. Missing tools or unassessed effects do not
pass a gate.

The manifest's `ci` key fixes the runner and `python3` for every CI job that
uses [the toolchain action](../.github/actions/toolchain/action.yml). The action
installs that Python, and `toolchain.py ci-preflight` stops the job with a
`CI_RUNNER_MISMATCH` or `CI_PYTHON_MISMATCH` error on any other version. CI
still takes `git` from the runner image. Local runs use the discovered
`python3`, so a local pass does not show that CI passes.

[Validate Source](../.github/workflows/validate-source.yml) runs its jobs side by
side. Each job gets its tools from [one action](../.github/actions/validation-tools/action.yml).

A draft pull request runs only the prose check. Open a draft while you still expect changes, and
mark it ready when its content is final. That starts every job for the current head.

| Job | Local command |
| --- | --- |
| Check source, generated files, and site | `npm run check:generated`, `tools/ci.py source`, `npm run check:site`, `npm run check:evals` |
| Check Python | `tools/ci.py python` |
| Test Node contracts | `tools/ci.py node` |
| Prove build rules | `tools/ci.py build-rules` |
| Validate marketplace source | `tools/ci.py kotlin`, `tools/ci.py pkl`, `npm run verify:marketplaces` |
| Retain tested Pi candidate | `npm run check:javascript`, then the Pi tests in the workflow |

Run a `tools/ci.py` task through `python3 tools/toolchain.py run --profile ci -- uv run --locked`.

## Source graph

After changing primitives, references, hook metadata, plugin manifests, routing
evals, or catalogs:

```bash
node tools/validate-source-graph.mjs
node tools/catalog.mjs --check
out="$(mktemp -d)"
python3 tools/xchg_project.py --source . --harness codex --out "$out/codex"
python3 tools/xchg_project.py --source . --harness github-copilot --out "$out/github-copilot"
python3 tools/xchg_project.py --source . --harness amp --out "$out/amp"
python3 tools/xchg_project.py --source . --harness claude --out "$out/claude"
python3 tools/xchg_project.py --source . --harness pi --out "$out/pi"
git diff --check
```

Run them through `python3 tools/toolchain.py run --`, which supplies the pinned
tools; the projector never replaces an existing tree. It fetches its pinned commit into the
user cache when the cache does not hold it. Each output path must not exist yet, so
set a new `out` for every run.

## Generated files

[`.gitattributes`](../.gitattributes) is the only record of generated files.
Each one carries `linguist-generated generator=<artifact>`, where the artifact is one of
[the generated-file checker](../tools/generated.py)'s artifacts.
Run `npm run check:generated` after changing `.gitattributes`, a generator, or its source.
For each artifact, the checker runs the generator in a disposable worktree and passes only when it writes exactly the attributed files, byte for byte, and nothing else.
A `STALE` finding prints the byte diff between the tracked and the written output.
Regenerate an artifact with `python3 tools/toolchain.py run -- uv run --locked tools/generated.py --write ARTIFACT`.
The `marketplaces` artifact replays the publication that the last `Source-Commit` trailer names, because Publish Harnesses writes both trees after merge.
`generator=recorded` marks a lock or other capture that no generator reproduces; only the tool that wrote it replaces it.

## Agent context files

`npm run check:source` rejects a tracked file whose name makes it the context file of one agent host, such as `CLAUDE.md`.
[The check](../tools/harness-context-files.mjs) owns the names and their hosts, and ignores case. `AGENTS.md` stays permitted.

## Python

Run `python3 tools/toolchain.py run -- slopsentral-check` for Ruff, strict Pyrefly with full type coverage, and pytest under the exact
uv pin. Ruff and Pyrefly read every Python file that Git lists, so a new file needs no entry.
Exclude a file only when it is wrong on purpose. The `portable-scripts` skill owns PEP 723, adjacent locks, and portable
execution.

The gate rejects `typing.cast` under `tools/`, through [one Ruff configuration](../tools/no-cast.toml).
A cast to an old return type once hid a changed function from Pyrefly, and its tests failed only at run time.
Parse the value into an owned type, narrow it with a type guard, or declare a protocol.

### Failures of each effect

The same pytest run makes each file, process, and network effect of a Python program fail, and runs the program as users with other
settings. [The case files](../tools/python_checks/fault_cases) declare how each program reacts, and
[the failure sweep](../source/skills/tdd/references/failure-sweep.md) explains their fields.
A new program with an effect needs a case file.
[The unswept list](../tools/python_checks/fault_cases/unswept.tsv) counts the effects of older programs that have none. The gate compares it
with `origin/main`, and permits no larger total. When you add a case file, delete the rows that it covers.

To see the findings of one program, run:

```bash
uv run --locked python source/skills/tdd/scripts/fault_sweep.py tools/python_checks/fault_cases/toolchain.json
```

[The root `conftest.py`](../conftest.py) gives every test an empty home directory and only the environment variables that it lists, so
a setting of yours cannot change a result.

## JavaScript and TypeScript

Run `npm run check:javascript` for the strict type check of every JavaScript and TypeScript file that Git lists.
A new file needs no entry. A file that runs in a page belongs in `tools/tsconfig.browser.json`; every other file is checked as Node code without browser globals.
Exclude a file only when `tools/prove_build_rules.py` checks it. Put shared types in a module, because `tsc` does not check a declaration file here.

## Prose and explanations

Run `python3 tools/toolchain.py run -- slopsentral-prose changed`. Fix each BLOCKING finding with
the edit it names, and apply an ADVISORY finding only when it improves the passage. Run `python3 tools/toolchain.py run -- slopsentral-knowledge check`
after changing a guide, an `AGENTS.claims` ledger, or evidence that a claim pins;
the [documentation procedure](documentation.md) says how to confirm a
`STALE` claim. For changed bundled assets, refresh and verify the portable
snapshot through its producer.

## Evaluations

When an example changes a model decision or skill scope, map it to its case owner
in the [evaluation guide](skill-evals.md) and run `npm run check:evals`.
Keep offline controls, supplied-text decisions, and native execution evidence
distinct.

## Owner-specific checks

The routed owner lists any focused checks for installation, Pi, releases, the
site, and global instructions. Run those in addition to the sections above.
