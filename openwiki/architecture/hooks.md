---
type: Runtime Flow
title: Hook delivery
description: Trace canonical hook selection through Codex, Claude, and Pi
  adapters, with explicit trust and evidence limits.
tags:
  - hooks
  - instructions
  - codex
  - pi
  - lifecycle
verified:
  - by: openwiki/0.9.0
    at: 2026-12-04T23:16:57.263Z
sources:
  - id: openwiki-source-82088c70fa8259976addfd03
    resource: repo://source/hooks/agent-conduct-context.hook.json
  - id: openwiki-source-31b5d1692470f79c4874cd45
    resource: repo://source/hooks/codex/agent-conduct-context.hooks.json
  - id: openwiki-source-49fa8480e0c872a7c5d0e934
    resource: repo://source/hooks/generated-edit-guard.hook.json
  - id: openwiki-source-59e94a76c36256a0ceee4f2d
    resource: repo://source/hooks/pi/adapter.ts
  - id: openwiki-source-f0043ad3faf0db0ee3e62248
    resource: repo://source/hooks/pi/controls.ts
  - id: openwiki-source-4c553e5836ba4304ad9bd6bc
    resource: repo://source/plugins/software-engineering/plugin.json
  - id: openwiki-source-59bfb60d11af1188e2f7c0c3
    resource: repo://tools/tests/pi-runtime.test.mjs
generated: { by: "codex", at: "2026-12-04T23:16:57.263Z" }
---

# Hook delivery

A canonical hook declares an event adapter and its executable dependencies.
A plugin composition selects that hook. The host owns trust, discovery, and event delivery.

## Select one owner

Software Engineering composes the agent-conduct context hook and the generated edit guard.
Agent conduct and type-driven design principles are delivered as context.
The generated edit guard denies an edit to a file that Git attributes mark as generated; it is automatic on Claude and opt-in on Codex.
Repository Knowledge composes registered knowledge context and advisory drift hooks.
Kotlin Engineering selects no automatic hooks.
The retained Kotlin hook primitives need explicit custom composition.
Developer Tooling and IntelliJ Plugin Development add no automatic hooks.

The graph rejects duplicate hook selection through a profile's plugin closure.
That rule protects package composition. It does not establish invocation counts in the host.
See [source ownership](../concepts/source-ownership.md) for the graph contract.

## Map canonical hooks into Pi

The [Pi adapter](../../source/hooks/pi/adapter.ts) maps startup context and prompt admission into `before_agent_start`.
It appends shared instructions to the request's system prompt.
A failed context or instruction load blocks tool calls until a later request succeeds.

`agent_before_settle` invokes the canonical `Stop` hooks after a completed turn.
Pi collects paths from successful `read`, `edit`, and `write` calls for the current user request and passes them to hooks as `scope_paths`.
A blocked `Stop` result permits one automatic repair turn.
A repeated rejection remains visible without an automatic loop.
The adapter preserves messages and continuation requests from earlier extensions.

The `/hooks` controls persist each Slopsentral hook choice in Pi's global instruction directory.
Disabled hooks start no script processes.
Malformed saved choices stop hook effects instead of silently changing the selection.
Hook processes have time limits, output limits, and cancellation support.
For packages managed by the bootstrap, the adapter verifies the private runtime receipt and invokes its pinned interpreter directly.
The receipt binds the platform, relative executable path, and interpreter digest.
Runtime authority lives in personal home storage for both personal and project packages.
A project-local receipt cannot select an executable.
Missing or changed runtime files stop admission with an explicit failure.
Isolated imports and disabled bytecode writes keep invocation independent of system Python and uv.
The current hooks declare no third-party Python dependencies; a different dependency contract requires an explicit runtime update.
Direct native package installation bypasses that provisioning and retains the external uv requirement.
The [installation lifecycle](../integrations/installation.md) separates setup-time downloads from hook execution.

## Match evidence to the claim

[Adapter tests](../../tools/tests/pi-adapter.test.mjs), [hook tests](../../tools/tests/pi-hooks.test.mjs), and [instruction tests](../../tools/tests/instruction-delivery.test.mjs) cover configured behavior.
The [native Pi host test](../../tools/tests/pi-host.test.mjs) runs an enabled hook from an installed package.
A passing adapter result does not prove that a user's trusted host delivers the event.
An installed package does not prove that a model consumes or obeys its context.
Use [validation layers](../testing/validation.md) to name the remaining mechanism.
