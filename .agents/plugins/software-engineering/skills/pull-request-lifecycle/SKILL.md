---
name: "pull-request-lifecycle"
description: "Use when asked to push a branch, open or update a pull request, manage stacked PRs, or follow PR checks to completion. Also applies when repository policy requires PR delivery. Use git-change-flow for local edits and github-ci-operations for CI repair."
---

# Pull Request Lifecycle

Use the GitHub CLI (`gh`) for GitHub operations and local `git` for the
worktree, index, and commits. Check the account with `gh auth status`.
Outside a checkout, pass `--repo OWNER/REPO` to `gh pr` commands.

Before local Git changes, use `git-change-flow` for branch, staging, and recovery
decisions. When inspecting checks or repairing CI, use `github-ci-operations`
for the affected workflow and observation procedure.

## Operating Contract

- For work in a checkout, start with the nearest repo instructions and
  `git status --short --branch`. A remote status request can resolve the PR
  directly without creating a checkout.
- Apply `git-change-flow`'s user-work protection and branching rules before
  any local Git change.
- Derive publication authority from the requested end state or applicable repository policy. A task description, ticket, or linked deliverable alone does not authorize publication. Preserve explicit local-only scope; do not request permission again for publication already authorized.
- Run the narrowest local validation that corresponds to the changed surface
  before pushing.
- Open PRs from the actual head branch and target the nearest intended base, not
  `main` by reflex when a stacked branch is visible.
- Do not mark a PR ready for review until the branch has a focused diff,
  validation evidence, and no known deterministic failures.
- Babysit checks by reading live check state, logs, and annotations. For
  pending GitHub Actions runs, use the observer exposed by
  `github-ci-operations` when available, or structured `gh pr checks` reads at
  meaningful transitions. Fix the owning source instead of rerunning
  deterministic failures.
- Never claim a PR is green until the typed required-check observation reports
  passing, skipped, or neutral terminal states for the current head.

## Workflow

1. Orient.
   Identify the current branch, upstream, base branch, changed files, existing
   PR number if any, and requested end state: local branch, pushed branch, draft
   PR, ready PR, or green PR. Read linked material as context and acceptance
   criteria; do not infer a publication request from the existence of a deliverable.
   Reuse the existing branch and PR when they own the requested work.
   For observation alone, continue at check inspection. For local-only edits
   or commits, use `git-change-flow` without entering publication steps.

2. Isolate the branch.
   For dependent branches, follow **Stacked pull requests** below. For a single
   PR, if the task is publishable and the checkout is on a shared branch, create a
   focused topic branch. If unrelated dirty files exist, keep staging and diffs
   path-specific.

3. Validate locally.
   When delivering source changes, run the narrowest command that proves the changed behavior. Prefer the
   test or check command of the changed module, through the repository's checked-in
   wrapper or task runner, before the full suite.

4. Commit and push.
   When delivering changed files, stage only files in scope. Run
   `git diff --cached --check` and commit with the repository's convention.
   When a push is authorized, push the branch with upstream tracking as needed.
   An already committed branch needs no artificial follow-up commit.
   If the requested end state is a pushed branch, report it without opening a PR.

5. Open or update the PR.
   Use `gh pr list` to find an open PR for the intended head and base.
   Inspect its revision and review state with `gh pr view`.

   ```sh
   gh pr list --head <branch> --base <base> --state open --limit 2 \
     --json number,url,headRefName,baseRefName,state,isDraft
   gh pr view <pr-number> \
     --json number,url,headRefOid,baseRefName,state,isDraft,reviewDecision
   ```

   If no matching PR exists and creation is in scope, use
   `gh pr create --base <base> --head <branch> --title <title> --body-file <file>`.
   Include the purpose, changes, validation, and residual risk. Add `--draft`
   for a draft. Use `gh pr edit` when an existing PR needs a metadata change.

6. Watch checks.
   When checks are requested or support a readiness claim, confirm the PR and
   head SHA with `gh pr view`. Read the required checks with:

   ```sh
   gh pr checks <pr-number> --required \
     --json bucket,link,name,state,workflow
   ```

   When checks are pending and the local observer is available, run `uv run --locked --script
   "<path-to-github-ci-operations-skill>/scripts/ci_wait_for_actions" --repo .
   arm --pr <pr-number> --head-sha <published-head-sha> --required --until terminal --timeout auto
   --json`, then invoke the same script with `--repo . await --json`.
   Zero checks stay pending. A changed head returns an error.
   After a timeout, use `resume --timeout auto --json` before `await --json`.
   Renewal keeps the original target and head SHA.
   On github.com the observer listens for pull request events when the account
   has them and polls otherwise. Do not write your own loop over `gh` reads.
   For failing Actions runs, read the logs with `gh run view <run-id> --log-failed`.
   An unavailable local observer does not block the PR handoff. Separate
   product or test failures, generated drift, dependency setup, permissions,
   secrets, cache, and flaky behavior.

7. Repair or hand off.
   When repair is in scope, fix deterministic failures at their owning source,
   rerun the local equivalent, push the authorized change, and re-read checks.
   For observation alone, report the failure and its evidence without changing
   the branch. For pending checks, report
   the pending names and URLs. For external or inaccessible checks, state the
   exact signal that could not be verified.

8. Merge when authorized.
   Merge only when the user or applicable repository policy names merging;
   commit, push, and PR authority do not imply it. Then get a
   [merge verdict](#merge-verdict) for the reviewed head and continue only on `READY`.
   A pull request run can skip jobs that run only on the base branch. Compare the
   head's skipped jobs with the latest base branch run. When a skipped job
   exercises the change, such as an installed-product check for a new command, run
   it for this head before the merge. A `workflow_dispatch` run on the branch can
   do this when it publishes nothing and the workflow admits a run off the base
   branch. Read its admission checks first: a release step can reject every
   branch run. Then build the product for this head and run the job's own check
   script locally. Name each job and platform that did not run before you ask for
   or enable a merge.
   Use the repository's merge path, and always pass the `head` that the verdict
   printed. When trunk requires a merge queue, enqueue the PR
   with `gh pr merge <pr-number> --match-head-commit <head-sha>`, which
   joins the queue; otherwise add the repository's allowed method, such as
   `--squash`. For a REST merge, send the same value as `sha`. Report the PR as merged only after `gh pr view <pr-number> --json
   state,mergeCommit` shows `MERGED`; queue admission alone is not a merge.
   For a stack, follow [remote stacks](references/remote-stacks.md).

## Merge verdict

Run this command immediately before a merge:

```sh
uv run --locked --script "<path-to-this-skill>/scripts/merge_verdict.py" \
  --repo OWNER/NAME --pr <pr-number> --head <full-head-sha> \
  --require "<check name>"
```

It reads GitHub once and prints one JSON object. It never merges or approves.
It already includes the checks that the base branch requires. Use `--require` for each check
that repository policy requires and GitHub does not enforce.
Exit code 0 means `READY`. Code 1 means that the head may not merge.
Code 2 means that evidence is missing.

The first matching row, from top to bottom, becomes `type`. `problems` lists every problem found.

| `type` | Meaning | Next action |
| --- | --- | --- |
| `INVALID_ARGUMENTS` | An argument is missing or malformed. | Correct the command. |
| `GH_MISSING`, `GH_UNAUTHENTICATED` | `gh` cannot start or has no valid account. | Repair `gh`, then run again. |
| `RATE_LIMITED`, `GITHUB_UNAVAILABLE` | GitHub did not answer the question. | Run again later. |
| `ACCESS_DENIED`, `NOT_FOUND` | The account cannot see the record that `detail` names. | Use an account that can read it, or report the gap. |
| `INCOMPLETE_PAGES`, `MALFORMED_RESPONSE`, `SNAPSHOT_CHANGED` | The records were partial, unknown, or changed during the reads. | Run again once, then report `detail`. |
| `HEAD_MOVED` | The PR has a different head. | Review the new head before you ask about it. |
| `ALREADY_MERGED`, `CLOSED` | The PR is not open. | Stop and report the state. |
| `DRAFT` | The PR is a draft. | Mark it ready only when that is in scope. |
| `CONFLICTED` | The head conflicts with its base. | Resolve the conflict and push. |
| `CHECKS_FAILED` | A required check did not pass. | Use `github-ci-operations` to diagnose it. For a cancelled run beside a passed one, see below. |
| `CHANGES_REQUESTED` | A reviewer's latest decision requests changes. | Address the review. |
| `BEHIND_BASE` | A rule requires the latest base. | Update the branch, then wait for new checks. |
| `NO_CHECKS` | No required check is known. | Find the checks that policy requires and name them. |
| `CHECKS_MISSING` | A required check has no run for this head. | Compare the name with `other_checks`, then find why it did not start. |
| `REVIEW_REQUIRED` | Approvals are missing. | Ask for a review. |
| `CHECKS_PENDING` | A required check is not finished. | Use `github-ci-operations` to wait. |
| `MERGEABILITY_UNKNOWN` | GitHub is still computing the merge. | Run again after a few seconds. |
| `BLOCKED_BY_RULES` | GitHub blocks the merge for a reason that the command cannot name. | Read `rule_types` and the branch settings. Do not bypass the rule. |
| `READY` | The records read show no obstacle for this head. | Merge this exact head, if the user authorized it. |

A workflow with `cancel-in-progress` can leave a cancelled run and a passed run of one check on the same head,
for example after an edit of the PR description. `CHECKS_FAILED` then names a check that passed. Confirm that
the annotation of the cancelled run says that a newer request replaced it. Run its workflow run again with
`gh run rerun <run-id>`, wait for it, and get a new verdict. If you edit the description, do it before the push.

`READY` is not an authorization. You decide whether the user or repository
policy authorized this merge. You also decide which checks policy requires.

## Stacked pull requests

Use the `github/gh-stack` extension for a chain of dependent PRs. Check
`gh stack --help` for the installed commands. A single PR uses built-in `gh pr`.

When branches already exist on the remote, a parent changes, or the whole stack
should land together, follow [remote stacks](references/remote-stacks.md).

- When several agents or sessions change the same repository at once, run
  [the change lane](references/change-lane.md) for your branch before the first push and after each step.
  It names one next step, and every worker gets the same order without messages.
- For a new stack, run `gh stack init --base <trunk> <bottom> <top>`.
  List branches from base to tip. Inspect an existing stack with
  `gh stack view --json` and add a new top branch with `gh stack add <branch>`.
- Validate each branch against its immediate base. For local preparation,
  stop after the requested branches and commits exist.
- When publishing the entire stack is authorized, use `gh stack submit`.
  It pushes the branches, creates draft PRs by default, and can retarget
  existing PRs. For a branch-only push, push just the named branch with Git.
- Confirm each published PR's base and head with `gh pr view`. Check each
  head separately when reporting CI for the stack. GitHub evaluates every
  layer's required checks against the stack's trunk, and a layer merges only
  when the layers below it also pass. Observe the layers one at a time from the
  bottom up, and arm each observation again after a stack rebase moves its head.

## Check Green Loop

When addressing review feedback, first validate each claim against the current PR revision
and an executable oracle. Repair only mechanically supported findings, then
re-review the changed boundary. After a push, reacquire the head SHA and terminal
required checks. A passing local repair or a review of the previous revision
does not prove the current PR is ready.

When asked to babysit until green:

1. Arm a transition-only observation and invoke one bounded `await --json`.
   Emit one update only when the remote check or run state changes.
2. Treat `failure`, `cancelled`, `timed_out`, and required `action_required` as
   stop conditions that need diagnosis.
3. Treat `pending`, `queued`, and `in_progress` as wait states only while the
   run is still moving. Re-arm after processing a pending transition.
4. Stop and report if the same blocking condition recurs after three repair
   attempts or if a required secret, permission, or environment approval is not
   available locally.

## Evidence To Report

Report:

- branch name, base branch, PR number or URL, and head SHA;
- files staged or intentionally left unstaged;
- local validation commands and outcomes;
- remote check names, states, and failing run URLs when relevant;
- what remains pending or externally blocked.

## Completion Criteria

- The requested branch, commit, push, PR, ready-for-review, or merged state exists.
- User-owned unrelated work remains untouched.
- Local validation for changed source was run or the missing tool/environment is named.
- When check status or readiness is part of the result, remote checks were read
  for the current head after any push, and green claims are backed by
  structured check state rather than expectation.
- The requested publication scope is satisfied. When green checks are requested,
  evidence refers to the latest PR head; otherwise report pending checks accurately.
