# Contribute and maintain

Change canonical source, run the gates for that surface, and regenerate affected consumers.
[Key aspects of the codebase](../source/ARCHITECTURE.md) maps the owners.

## Prepare a checkout

Install Python 3, Node.js, and npm. The Python bootstrap reads [the toolchain manifest](../tools/toolchain.json),
which pins uv, Pkl, and Vale to exact versions and SHA-256 digests.
Prepare the checkout:

```sh
python3 tools/toolchain.py run -- slopsentral-setup
```

`python3 tools/toolchain.py run -- COMMAND` downloads and verifies the pinned tools into
`~/.cache/slopsentral/toolchain`, then runs the command with those tools and `bin/` first
on `PATH`. It sets `PKL_BIN` and `VALE_BIN` unless you set them yourself, and changes
nothing outside the child process. `uv.toml` requires the exact uv version, so a
different uv fails with a named error. The npm scripts already use the runner.
For the command from source, run:

```sh
python3 tools/toolchain.py run -- uv run --locked --script tools/slopsentral.py self install
```

The [Worktrunk runbook](worktrunk-automation.md) describes hooks for CLI-owned worktrees.
Host-managed worktrees keep their host lifecycle.

## Choose the smallest gate

| Changed surface | Gate |
| --- | --- |
| Python automation | `python3 tools/toolchain.py run -- slopsentral-check` |
| JavaScript or TypeScript | `npm run check:javascript` and the focused Node tests |
| Marketplace or plugin composition | Graph and fresh provider projections in [plugins and profiles](composition.md#admission-and-projection) |
| Pi installer or release | `npm run check:javascript`, Pi Node tests, and focused Python Pi tests |
| Unified releases | `npm run check:release` and `node --test tools/tests/release-please.test.mjs` |
| Evaluations | `npm run check:evals` |
| Prose | `python3 tools/toolchain.py run -- slopsentral-prose changed` |
| Documentation | `python3 tools/toolchain.py run -- slopsentral-knowledge check` |
| Mintlify site | `npm run check:generated` and `npm run check:site` |

[Verification](verification.md) defines the exact surface-specific commands; [repository instructions](../AGENTS.md) route to it and to each owner's focused checks.
`npm run verify` combines repository gates for integration.
A skipped gate supplies no passing evidence.

## Maintain documentation

Operational guides live in `docs/` and `guidance/`.
The [documentation procedure](documentation.md) owns claims, links, and source review.
The [glossary](../docs/GLOSSARY.md) owns canonical terms.
The [principles](../docs/principles.md) give the reasons behind these gates.
For a user page, read [which page holds what](documentation.md#user-pages).
The [site runbook](mintlify.md) publishes mapped guides through Mintlify.
Keep the JSON report from the prose assessment.
`ASSESSED` reports measurement, without proof of comprehension or factual accuracy.

## Deliver changes

`tools/` owns setup, command installation, projection, packaging, and release coordination.
Inspect the owning command and focused tests before a tooling change.
Keep installed copies and temporary output outside authored source.

[`package.json` owns the shared product version](AGENTS.claims#version-owner).
Release Please proposes synchronized version changes.
Harness publication and immutable release publication remain separate operations.
The [release runbook](releases.md) defines their receipts and authorization.
Use [personal setup](../source/skills/personal-setup-management/SKILL.md) to find the installed owner before a configuration change.
