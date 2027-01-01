# CI Failure Triage

## Find the failed producer

Trace the failed gate to the job that supplied its result or artifact.
Use the job steps and logs from the same run attempt.
Record which downstream checks depend on that producer.
Keep independent failures in the same run visible.

Use the failed operation to choose the reproduction.
If dependency setup fails before a test assertion, reproduce the setup.
If tests pass and upload fails, examine the provider response and artifact inputs.
If a retained artifact is missing, examine its producer identity and retention.
For a release API failure, replay the observed status and response shape through
the existing adapter test. Use an accepted response as a control.
Remove credentials and private data from retained response fixtures.

Use this reference when a PR check or workflow run is failing.

## Useful Commands

Run these commands from the repository root before and during Actions
inspection.

```sh
git remote get-url origin
gh auth status
gh pr view <pr-number> --json url,headRefOid,baseRefName
gh pr checks <pr-number> --json bucket,link,name,state,workflow
gh run view <run-id> --json conclusion,headSha,jobs,status,url,workflowName
gh run view <run-id> --log-failed
uv run --locked --script "<path-to-skill>/scripts/ci_wait_for_actions" --repo . arm \
  --pr <pr-number> --required --until status-change --timeout auto --json
uv run --locked --script "<path-to-skill>/scripts/ci_wait_for_actions" --repo . arm \
  --run-id <run-id> --until terminal --timeout auto --json
uv run --locked --script "<path-to-skill>/scripts/ci_wait_for_actions" --repo . await --json
```

Treat `gh` JSON and typed observer results as the live
evidence contract. If a required field is absent, fail closed and update the
typed parser instead of scraping human display text.

## Quiet Waiting

Use `scripts/ci_wait_for_actions` when an Actions run or PR check suite is
still pending. Arm one target, then invoke `await --json` once. The model
receives only a meaningful transition, terminal state, timeout, or error.

Never implement listening as repeated model-driven status calls. When a
`status-change` event remains pending, process it and arm a fresh baseline.

## Triage Order

1. Identify the failing check name and whether it is a GitHub Actions run.
2. Capture the run URL, job name, failing command, and concise error snippet.
3. Match the failing command to local scripts, tests, generators, or workflow
   steps.
4. Reproduce locally with the closest command.
5. Fix the owning source.
6. Re-run the local check.
7. Re-read the head with `gh pr view` and CI state through the typed observer
   before claiming the branch is green.

When step 7 requires waiting, do not emit status updates between unchanged
states. Report queued, in-progress, terminal pass, terminal failure, and any
timeout as separate events backed by the wait evidence.

## Failure Classes

- Product or test bug: fix code or tests and run the related suite.
- Generated drift: run the generator and commit generated outputs.
- Usage error, or a missing file or flag, in a step that the pull request did
  not change: check for a [stale head](#stale-head).
- Dependency install: inspect lockfiles, package manager setup, cache key, and
  tool versions.
- Permissions: inspect workflow `permissions`, fork PR behavior, token scopes,
  and protected environments.
- Secrets: confirm the workflow expects repository/environment secrets, but do
  not print secret values.
- Cache: check whether restore keys are hiding stale state; prefer precise keys
  tied to lockfiles.
- Flake: rerun once for evidence, then look for timing, ordering, network, or
  isolation failures before changing assertions.
- Unknown status shape: update the typed parser or native `gh` JSON contract.
  Do not downgrade to display-output parsing.

### Stale head

On `pull_request`, GitHub takes the workflow file from the merge of head and base.
If the job checks out the head SHA and the head lacks a workflow change from the
base, the new command runs on the older tree. For example, the base adds
`tool --harness pi` to a step, and the head's `tool` exits with code 2 and a
usage text that does not list `pi`.

- Signal: the command in the job log is absent from the head's workflow file, or
  it uses a flag, argument, or file that the head's tree does not have. Confirm
  that the job checks out the head SHA. Run `git fetch origin <base>`, then
  `git diff <head-sha>...origin/<base> -- .github/workflows/<file>`. The output
  must show the changed command.
- Remedy: merge the base into the head. For a stacked pull request, use
  `pull-request-lifecycle` to update the stack. A rerun repeats the failure
  because it uses the same commits. A rebase rewrites a branch that others may use.
- Prevention: when you change a workflow command on the base, keep the old form
  working until the open pull requests merge, or tell their authors to merge the base.

## Reruns

- Rerun failed jobs only after deciding whether the failure might be flaky.
- Prefer `gh run rerun <run-id> --failed` for a suspected transient failure.
- Do not use reruns as the only fix for deterministic failures.
