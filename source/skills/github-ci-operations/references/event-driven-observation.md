# Event-Driven GitHub Actions Observation

Use this reference when a run or PR check is pending. The observer keeps
unchanged remote states inside one bounded process, so the model resumes only
when it has new information to process.

## Examine runner capacity

Before you dispatch an expensive self-hosted job, examine its full label set:

```sh
uv run --locked --script "<path-to-skill>/scripts/ci_wait_for_actions" --repo . \
  capacity --label self-hosted --label macOS --label ARM64 --label kast-main --json
```

The command counts idle, busy, and offline runners with every requested label.
The GitHub runner endpoint needs repository administration access.
An idle runner can accept other work before dispatch.

## Watch one event

Choose a concrete target and predicate:

```sh
uv run --locked --script "<path-to-skill>/scripts/ci_wait_for_actions" --repo . \
  watch --run-id <run-id> --head-sha <published-head-sha> --until status-change --json

uv run --locked --script "<path-to-skill>/scripts/ci_wait_for_actions" --repo . \
  watch --pr <pr-number> --head-sha <published-head-sha> --required --json
```

- `status-change` resumes on the first meaningful change in run, job, or check
  state. Process that event once, then watch again if the new state is still pending.
- `terminal` stays asleep through intermediate changes and resumes only for
  success, failure, timeout, or error.
- `--required` uses native `gh pr checks --required --json` to keep only checks
  marked required for that PR.

`watch` requires the full verified head SHA. The default predicate is `terminal`.
The observer reads the head before and after each check snapshot.
A different head returns an error instead of accepting another revision's checks.
An empty check set stays pending, including an empty `--required` result.
Run targets bind the run ID and its head SHA.

Linked worktrees share one active request per Git clone. A second waiter exits
before it contacts GitHub. With the lock free, `watch` starts a new observation
or continues the saved one only when kind, number, head, required scope and
predicate match. It preserves a live deadline and renews an expired one once.
On `occupied`, leave the other request intact and use structured reads for
your target at meaningful transitions. Local occupancy says nothing about CI.

The command blocks until the predicate or bound is reached and returns the
previous and current state. Do not run status or remote snapshot commands in a
manual loop. `status --json` is local-only and is for recovery or inspection,
not listening. An armed response includes the latest observed job or check state.
An idle response includes the last result when one exists.

The observer retries at most two transient GitHub read failures. A third
consecutive error wakes the model instead of waiting indefinitely.

## Timeout Selection

The default `--timeout auto` applies to a new or renewed wait. Selection
uses, in order:

1. a repository-owned `.ci/github-actions-duration-profile.json` group with at
   least five matching workflow samples;
2. clone-local matching run history under the Git metadata directory;
3. a 1800-second default when no eligible samples exist.

With one to four samples the bound is twice the longest duration plus 60
seconds. With five or more it is p95 times 1.5 plus 60 seconds. Results are
clamped to 300 through 3300 seconds; explicit invocation values may be 30
through 3300 seconds.

Cancelled, startup-failure, and action-required runs do not influence automatic
timeout selection. Inspect current knowledge with:

```sh
uv run --locked --script "<path-to-skill>/scripts/ci_wait_for_actions" --repo . \
  profile show --json
```

When the team wants portable timing knowledge, explicitly export and review it:

```sh
uv run --locked --script "<path-to-skill>/scripts/ci_wait_for_actions" --repo . \
  profile export --output .ci/github-actions-duration-profile.json --json
```

Do not commit the clone-local active request or raw history. Commit an exported
profile only when the repository wants that shared policy.

## Evidence and Recovery

Runtime files live in `ci/github-actions` under the Git common directory:

- `active.json` is the single armed request;
- `progress.json` records intermediate state changes without new remote reads.
- `last-observation.json` is the latest transition, terminal event, or timeout;
- `history.jsonl` contains observed terminal run durations.

Version 0.3 starts a new local state namespace. Before upgrading from 0.2,
finish or clear an active observation and export desired duration history to
`.ci/github-actions-duration-profile.json`. The observer does not migrate
earlier active requests or clone-local history.

A timeout exits 124 and keeps `active.json` and the original baseline.
Repeat the same `watch` command only when another wait is in scope.
For a deliberate handoff, `arm` captures a baseline, `await` waits once,
and `resume` extends an expired deadline separately.

`resume` needs an expired active request and performs no remote reads.
It keeps the previous timeout report until the next wait returns.
A changed head still returns an error after renewal.
Terminal results, status changes, and errors remove the active request.
A malformed active file is quarantined instead of trusted.
An older PR request without a bound head is also quarantined.
After that rejection, arm a new request against the intended revision. Terminal run failure logs are fetched once
through `gh run view <run-id> --log-failed` after classification.

Use authenticated `gh` for PR metadata and Actions reads. The local observer
uses the same CLI. Read local repository metadata with `git`.
