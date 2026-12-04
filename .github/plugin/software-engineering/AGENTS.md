# Software Engineering Plugin Instructions

## Scope

This generated adapter applies to the `software-engineering` plugin payload. Do not edit it directly; update the provider-neutral primitives or plugin manifest, then regenerate the marketplace output.

## Runtime Boundary

The source graph keeps skills, agent profiles, instructions, concepts, and hooks as independent primitives. This `AGENTS.md` adapts bundled agent and instruction primitives into a plain instruction file for runtimes that do not expose those primitive kinds directly.

## Plugin Intent

Design proof-preserving boundaries and implement, verify, and deliver software with uv-managed Python automation.

## Operating Rules

- Treat this file as an adapter, not a new source of truth.
- Use bundled skills for step-by-step workflows.
- Apply bundled instructions as normative guidance when their scope matches the task.
- Treat bundled agent profiles as review criteria or focused review passes.
- Keep hook behavior in bundled hook files and runtime adapter configs.
- When guidance conflicts with the target repository's nearest `AGENTS.md`, follow the target repository unless the user explicitly chooses this plugin's rule.

## Instruction Primitives

- `agent-conduct`: `instructions/agent-conduct.md` (source: `source/instructions/agent-conduct.md`)
- `type-driven-design`: `instructions/type-driven-design.md` (source: `source/instructions/type-driven-design.md`)

## Skill Primitives

- `directory-design`: `skills/directory-design` (source: `source/skills/directory-design`)
- `git-change-flow`: `skills/git-change-flow` (source: `source/skills/git-change-flow`)
- `github-ci-operations`: `skills/github-ci-operations` (source: `source/skills/github-ci-operations`)
- `issue-tracker-operations`: `skills/issue-tracker-operations` (source: `source/skills/issue-tracker-operations`)
- `mise-project-tooling`: `skills/mise-project-tooling` (source: `source/skills/mise-project-tooling`)
- `pull-request-lifecycle`: `skills/pull-request-lifecycle` (source: `source/skills/pull-request-lifecycle`)
- `python-tooling`: `skills/python-tooling` (source: `source/skills/python-tooling`)
- `semantic-ratchet`: `skills/semantic-ratchet` (source: `source/skills/semantic-ratchet`)
- `tdd`: `skills/tdd` (source: `source/skills/tdd`)

## Hook Primitives

- `agent-conduct-context`: `hooks/agent-conduct-context.hooks.json` (source: `source/hooks/agent-conduct-context.hook.json`)
- `agents-md-scope`: `hooks/agents-md-scope.hooks.json` (source: `source/hooks/agents-md-scope.hook.json`)
- `generated-edit-guard`: `hooks/generated-edit-guard.hooks.json` (source: `source/hooks/generated-edit-guard.hook.json`)
- `shell-edit-guard`: `hooks/shell-edit-guard.hooks.json` (source: `source/hooks/shell-edit-guard.hook.json`)
