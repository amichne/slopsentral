# Software Engineering Plugin Instructions

## Scope

This generated adapter applies to the `software-engineering` plugin payload. Do not edit it directly; update the provider-neutral primitives or plugin manifest, then regenerate the marketplace output.

## Runtime Boundary

The source graph keeps skills, agent profiles, instructions, concepts, and hooks as independent primitives. This `AGENTS.md` adapts bundled agent and instruction primitives into a plain instruction file for runtimes that do not expose those primitive kinds directly.

## Plugin Intent

Design proof-preserving boundaries and implement, verify, and deliver software with locked, atomic, self-checking scripts.

## Operating Rules

- Treat this file as an adapter, not a new source of truth.
- Use bundled skills for step-by-step workflows.
- Apply bundled instructions as normative guidance when their scope matches the task.
- Use the assigned profile and respect its tools and write scope.
- Keep hook behavior in bundled hook files and runtime adapter configs.
- When guidance conflicts with the target repository's nearest `AGENTS.md`, follow the target repository unless the user explicitly chooses this plugin's rule.

## Instruction Primitives

- `agent-conduct`: `instructions/agent-conduct.md` (source: `source/instructions/agent-conduct.md`)
- `type-driven-design`: `instructions/type-driven-design.md` (source: `source/instructions/type-driven-design.md`)

## Agent Profile Primitives

- `delivery-steward`: `agents/delivery-steward.agent.md` (source: `source/agents/delivery-steward.agent.md`)
- `impact-scout`: `agents/impact-scout.agent.md` (source: `source/agents/impact-scout.agent.md`)
- `proof-reviewer`: `agents/proof-reviewer.agent.md` (source: `source/agents/proof-reviewer.agent.md`)
- `slice-owner`: `agents/slice-owner.agent.md` (source: `source/agents/slice-owner.agent.md`)

## Skill Primitives

- `directory-design`: `skills/directory-design` (source: `source/skills/directory-design`)
- `git-change-flow`: `skills/git-change-flow` (source: `source/skills/git-change-flow`)
- `github-ci-operations`: `skills/github-ci-operations` (source: `source/skills/github-ci-operations`)
- `issue-tracker-operations`: `skills/issue-tracker-operations` (source: `source/skills/issue-tracker-operations`)
- `mise-project-tooling`: `skills/mise-project-tooling` (source: `source/skills/mise-project-tooling`)
- `parallel-tracks`: `skills/parallel-tracks` (source: `source/skills/parallel-tracks`)
- `portable-scripts`: `skills/portable-scripts` (source: `source/skills/portable-scripts`)
- `pull-request-lifecycle`: `skills/pull-request-lifecycle` (source: `source/skills/pull-request-lifecycle`)
- `semantic-ratchet`: `skills/semantic-ratchet` (source: `source/skills/semantic-ratchet`)
- `structural-prevention`: `skills/structural-prevention` (source: `source/skills/structural-prevention`)
- `tdd`: `skills/tdd` (source: `source/skills/tdd`)
- `type-driven-design`: `skills/type-driven-design` (source: `source/skills/type-driven-design`)

## Hook Primitives

- `agent-conduct-context`: `hooks/agent-conduct-context.hooks.json` (source: `source/hooks/agent-conduct-context.hook.json`)
- `generated-edit-guard`: `hooks/generated-edit-guard.hooks.json` (source: `source/hooks/generated-edit-guard.hook.json`)
- `skill-route`: `hooks/skill-route.hooks.json` (source: `source/hooks/skill-route.hook.json`)
