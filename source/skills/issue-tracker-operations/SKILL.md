---
name: "issue-tracker-operations"
description: "Use when asked to read GitHub or Jira issues, inspect direct blockers, select an issue backend, or report exact backend capabilities."
---

# Issue Tracker Operations

Use this skill for backend-neutral issue reads. Use the
facade instead of branching on provider commands in the model.
`<skill-dir>` below is this skill's installed directory.

## Operating Contract

- Resolve the backend before issue work starts.
- Use `--backend` for an invocation-specific override.
- Otherwise, use `EFFECTIVE_DELIVERY_ISSUE_BACKEND`.
- Set the value to `github` or `jira`.
- Set `EFFECTIVE_DELIVERY_GITHUB_REPOSITORY` to `owner/repository` for GitHub reads.
- Use native `gh` for GitHub.
- Use Atlassian `acli` for Jira through the facade only.
- Treat blocker links and parent-child containment as different relationships.
- Do not infer transitive completeness from the direct blocker map.
- Reject unsupported operations before provider execution.

## Workflow

1. Inspect capabilities.

   Run `<skill-dir>/scripts/issue_backend capabilities --json`.
   For a capabilities-only request, report that result and stop. An issue
   identifier and issue read are needed only when the request concerns an issue.

2. Read the issue.

   Run `<skill-dir>/scripts/issue_backend view IDENTIFIER --json`.

3. Read direct blockers when dependency order matters.

   Run `<skill-dir>/scripts/issue_backend dependency-map IDENTIFIER --json`.
   Keep an ordinary issue read at `view`; do not traverse relationships merely
   because the backend exposes them.

4. Check the result type.

   Accept `COMPLETE` only for the requested operation and declared coverage.
   Treat `REJECTED` as failure. Use its stable failure identifier for recovery.

5. Stop at the capability boundary.

   This version does not create, update, comment on, or reparent issues. Do not
   bypass the facade with a provider-specific write.

## Reference Routing

- Before changing the facade or interpreting dependency coverage and recovery,
  load [issue-backend-contract.md](references/issue-backend-contract.md) for
  normative requirements, dependency gates, failure rules, and evidence links.
- Load [issue-backend-result.schema.json](references/issue-backend-result.schema.json)
  when changing the canonical JSON result.

## Completion Criteria

- The selected backend is explicit in the result.
- Provider output is normalized before model use.
- Direct blocker direction is preserved.
- Coverage distinguishes direct blockers, hierarchy, and transitive traversal.
- Each provider command appears as structured evidence.
- Unsupported work remains rejected or marked `UNSUPPORTED`.
