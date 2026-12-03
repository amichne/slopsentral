---
type: Workflow
title: Change source with linked evidence
description: Prepare a focused engineering contract, change the authoritative owner, and examine executable proof and affected knowledge together.
tags: [authoring, workflow, checks, knowledge]
sources:
  - id: openwiki-source-29733941fb1d8a282d0caafb
    resource: repo://.github/workflows/validate-source.yml
  - id: openwiki-source-2a773b8dcd244b49fcf7a60f
    resource: repo://docs/pkl-projection.md
  - id: openwiki-source-5b532353fce7bdd07bec31d1
    resource: repo://guidance/verification.md
  - id: openwiki-source-82088c70fa8259976addfd03
    resource: repo://source/hooks/agent-conduct-context.hook.json
  - id: openwiki-source-31b5d1692470f79c4874cd45
    resource: repo://source/hooks/codex/agent-conduct-context.hooks.json
  - id: openwiki-source-59e94a76c36256a0ceee4f2d
    resource: repo://source/hooks/pi/adapter.ts
  - id: openwiki-source-0bdbcce86e347c64acee0bd2
    resource: repo://source/instructions/type-driven-design.md
  - id: openwiki-source-4c553e5836ba4304ad9bd6bc
    resource: repo://source/plugins/software-engineering/plugin.json
  - id: openwiki-source-66c6b4ed1002f7045a480f19
    resource: repo://tools/check.py
  - id: openwiki-source-fc855c6faec3d10981287a01
    resource: repo://tools/projection/Amp.pkl
  - id: openwiki-source-f0a86d14d800938edb2bf80a
    resource: repo://tools/promptfoo/suite.mts
  - id: openwiki-source-2bf2588f252c89ade6684f49
    resource: repo://tools/python_checks/test_instruction_context_conformance.py
  - id: openwiki-source-6706911967b481bbbe3dfbe8
    resource: repo://tools/setup.py
  - id: openwiki-source-1c86dc4352b4d3810fb862e2
    resource: repo://tools/toolchain.json
  - id: openwiki-source-8e19a201713737e2b24afa79
    resource: repo://tools/toolchain.py
  - id: openwiki-source-fd7a7b438f5903a2a9ba6c2f
    resource: repo://uv.toml
generated: { by: "codex", at: "2026-12-03T04:57:23.065Z" }
verified:
  - by: openwiki/0.9.0
    at: 2026-12-03T04:57:23.065Z
---

# Change source with linked evidence

A source change ends with the requested behavior, its decisive evidence, and current explanations of the affected system.
Software Engineering composes the agent-conduct-context hook to deliver [agent conduct](../../source/instructions/agent-conduct.md) and [type-driven design principles](../../source/instructions/type-driven-design.md) always on across harnesses. Claude Code and Codex use the SessionStart injector; Pi and Amp load the same context in process. A [conformance test](../../tools/python_checks/test_instruction_context_conformance.py) compares context and warnings for agent conduct. Procedures remain in skills. [Semantic Ratchet](../../source/skills/semantic-ratchet/SKILL.md) and [TDD](../../source/skills/tdd/SKILL.md) supply the shared design and proof procedures when a task selects them.
Specialized skills supply language and domain procedures.

## Establish the contract before design

Name the consumer, observable outcome, invariant, scope, and non-goals.
Examine the checkout revision, local changes, owning implementation, direct callers, schemas, and existing tests.
Trace one real execution path when the behavior crosses components.

Choose reuse, extension, a new owner, or investigation from that evidence.
A plan or inherited summary cannot establish that a feature is absent.
Define the smallest faithful oracle, its expected result, and its nearby rejection case.
State what the oracle cannot prove and what evidence ends the task.

For a behavior change, first establish failure for the intended missing behavior.
A missing dependency, zero selected assertions, or an unrelated timeout does not establish product failure.
For reuse or a behavior-preserving refactor, start from passing characterization.

## Prepare the checkout

Install Python 3, Node.js, and npm. Prepare the checkout with the toolchain runner.

```sh
python3 tools/toolchain.py run -- slopsentral-setup
```

The Python runner fetches the Gum, uv, Pkl,
and Vale versions pinned with SHA-256 digests in [the toolchain manifest](../../tools/toolchain.json)
and puts them first on `PATH` for that command only.
`uv.toml` requires the exact uv version, so another uv fails with a named error.
Setup synchronizes locked Python dependencies and runs `npm ci --ignore-scripts`.
It installs the pinned documentation tools from `docs/tooling` with lifecycle scripts disabled.
Projection accepts exactly Pkl 0.32.0, which the runner supplies through `PKL_BIN`.
Keep local output and installed consumer caches outside authored edits.

## Change the authoritative owner

Edit primitives under `source/` and maintenance effects under `tools/`.
Plugins reference primitives instead of copying their payloads.
Pkl owns projected shapes for Codex, Copilot, Amp, and Pi; xchg projects Claude Code. Regenerate provider trees from source instead of editing them.
Use [ownership](../concepts/source-ownership.md) and [projection](../architecture/projection.md) to find the responsible owner.

Keep domain decisions pure and effects explicit.
A successful parse or transition carries the facts that later consumers need.
Closed failures preserve the case that prevented the invariant.
The public contract excludes named illegal calls where the language can express that limit.

## Examine proof and affected knowledge

Run the focused oracle under the same setup as its initial failure or characterization.
Then run the [required gates](../testing/validation.md) for the edited surface.
Composition edits need the source graph and fresh Codex, Copilot, Amp, Claude Code, and Pi projections listed in the [verification guide](../../guidance/verification.md).
Python changes need Ruff, strict Pyright, and pytest within the declared scope.
The Python gate stops on the first failed or unavailable stage and keeps a distinct unavailable exit.

Examine the explanations linked to the changed owner in `docs/coverage.json`.
Recheck affected material Claims through OpenWiki.
Change inaccurate prose and links, or record the reason that current prose remains accurate.
After native finalization, run the [documentation procedures](documentation.md).

Report passed, failed, skipped, and not-run evidence with its actual scope.
Decision evaluation uses canonical skill text and explicit references with hashes and no-skill controls.
Its runner disables tools, automatic discovery, and network search.
`Validate Source` runs offline skill controls and keeps verified provider archives.
It does not run the live skill suite during normal CI.
Offline fixtures do not establish live model behavior.
Local installation does not establish host consumption or a published release.
Commit and PR delivery obey the repository's authorization rules. A code PR does not authorize a merge or release.
