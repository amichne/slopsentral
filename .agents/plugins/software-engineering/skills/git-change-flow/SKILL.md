---
name: "git-change-flow"
description: "Use when local Git work needs status inspection, user-work protection, safe branching, worktree setup, repeatable project checks, diff review, staging, commits, or recovery, or when asked to record a repository's marketplace setup. Use pull-request-lifecycle for a requested push, pull request, or hosted delivery."
---

# Git Change Flow

Use this skill for local Git process. It is independent of the Git host:
GitHub, GitLab, CI, and release workflows can compose it, and it works in any
Git repository. Worktrunk steps apply only when Worktrunk is installed.

## Operating Contract

- Start with `git status --short --branch` and inspect relevant diffs before
  changing version-control state.
- Treat uncommitted changes you did not make as user work. Do not revert,
  overwrite, amend, rebase, or stash them without applicable authorization for those changes.
- Branch before risky or publishable work when currently on a shared/default
  branch.
- A task description, ticket, or linked deliverable supplies context, not publication authority. Use pull-request-lifecycle when the requested end state includes a push or pull request, or an applicable repository policy establishes that workflow. Honor explicit local-only scope.
- Keep commits intentional: focused diff, clear message, validation evidence,
  and generated files only when they are part of the contract.
- Avoid destructive commands unless the user explicitly asked for that exact
  operation.
- Prefer non-interactive commands and report the important output in the final
  answer.

## Workflow

1. Orient.
   Check branch, remote, upstream, dirty files, ignored generated outputs, and
   whether the requested end state is local edits, a commit, a push, or a PR.
   Keep local implementation local unless applicable authorization includes publication.

2. Isolate the work.
   Reuse the current branch when it is appropriate for the requested outcome.
   Create a task branch before risky or publishable work on a shared branch.
   Keep unrelated dirty files out of the change set and call out conflicts with
   the requested work. When an isolated worktree is needed,
   preserve the host's managed checkout ownership; use Worktrunk for CLI-owned
   worktrees when available. When the intended base is remote, refresh it before
   creating the task branch and verify the resulting commit and path.
   Local-only work does not require creating a remote or publishing a branch.

3. Make and validate changes.
   Before the first edit, capture the starting state with
   [the tree snapshot](references/tree-snapshot.md).
   Run the smallest meaningful checks for the edited surface. Broaden checks
   when shared contracts, generated outputs, or workflow files changed. When
   asked to automate repeated setup or checks, put the repository's existing
   commands in Worktrunk project hooks. Setup that an agent needs must finish
   before handoff; required verification must block the affected operation.

4. Review the diff.
   Use `git diff --stat`, targeted `git diff`, and `git diff --check` before
   staging. Confirm generated manifests are current when the repo owns them.

5. Stage intentionally.
   Before staging, compare the tree with the snapshot. Stage only after
   `WITHIN_GRANT` or `UNCHANGED`.
   When the requested end state includes staging or a commit, stage only files
   that belong to the requested change. Use pathspecs for a
   mixed worktree. Use `git add -A` only when the whole dirty tree is in scope.

6. Commit or hand off.
   If the requested end state requires a commit, including a PR, use the repo's
   commit convention without asking again. Otherwise
   summarize changed files and validation, leaving the worktree uncommitted.

## Reference Routing

- Load [branch-and-commit.md](references/branch-and-commit.md) when the task
  includes branching, staging, or committing.
- Load [tree-snapshot.md](references/tree-snapshot.md) before the first edit
  and before staging.
- Load [recovery.md](references/recovery.md) before resolving merge conflicts,
  undoing a local mistake, recovering lost commits, or touching stash/reflog.
- Load [Worktrunk automation](references/worktrunk-automation.md) for worktree
  creation, project hook automation, Worktrunk commits, or a handoff that uses
  those worktree facilities.

## Completion Criteria

- The final state matches the requested scope: edited, staged, committed,
  pushed, or left uncommitted as requested.
- User-owned unrelated changes were preserved. The snapshot comparison reports
  `UNCHANGED` or `WITHIN_GRANT`, or the handoff names each other path.
- Diff hygiene and relevant validation were run or residual gaps are stated.
- Any published branch or PR handoff includes the branch name, commit, and
  validation evidence.

Read [provenance](references/provenance.md) when updating this skill.

## Repository setup

For marketplace setup, inspect configured sources and select only the needed bundles.
Use remote marketplace references. Keep installed caches outside repository source.
Record selected plugins, immutable source identities, and pending host evidence in the repository setup reference.
Installation alone does not prove hook delivery or model behavior.
Read [the setup reference](references/checked-in-marketplace-reference.md) when the user requests repository setup.
