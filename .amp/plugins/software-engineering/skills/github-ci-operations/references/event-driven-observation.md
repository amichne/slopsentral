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

## Arm One Event

Choose a concrete target and predicate:

```sh
uv run --locked --script "<path-to-skill>/scripts/ci_wait_for_actions" --repo . \
  arm --run-id <run-id> --head-sha <published-head-sha> --until status-change --timeout auto --json

uv run --locked --script "<path-to-skill>/scripts/ci_wait_for_actions" --repo . \
  arm --pr <pr-number> --head-sha <published-head-sha> --required --until terminal --timeout auto --json
```

- `status-change` resumes on the first meaningful change in run, job, or check
  state. Process that event once, then re-arm if the new state is still pending.
- `terminal` stays asleep through intermediate changes and resumes only for
  success, failure, timeout, or error.
- `--required` uses native `gh pr checks --required --json` to keep only checks
  marked required for that PR.

Every PR request binds the current head SHA, even without `--head-sha`.
Use `--head-sha` when the caller already knows the expected revision.
The observer reads the head before and after each check snapshot.
A different head returns an error instead of accepting another revision's checks.
An empty check set stays pending, including an empty `--required` result.
Run targets bind the run ID and its head SHA.

Linked worktrees share one active request per Git clone. A second waiter exits before it contacts GitHub. The arm result records the
target, baseline, predicate, expiry, resolved timeout, timeout source, and local
state path.

## Await Once Instead of Polling

After a successful arm, invoke one bounded wait:

```sh
uv run --locked --script "<path-to-skill>/scripts/ci_wait_for_actions" --repo . await --json
```

The command blocks until the predicate or bound is reached and returns the
previous and current state. Do not run status or remote snapshot commands in a
manual loop. `status --json` is local-only and is for recovery or inspection,
not listening. An armed response includes the latest observed job or check state.
An idle response includes the last result when one exists.

The observer retries at most two transient GitHub read failures. A third
consecutive error wakes the model instead of waiting indefinitely.

## Pull request events

For a pull request on github.com, `await` listens for GitHub pull request events
between reads instead of sleeping on a timer. It runs `gh event listen` for check
suite completion and head changes. This needs GitHub CLI 2.105.0 or later and an
account enabled for the [Event Streams preview](https://docs.github.com/integrations/how-tos/using-github-event-streams).

An event says that something changed, not what changed. Each event only causes
another read. The predicate and the bound head still decide the result.

- With no event, the observer still reads at least every 300 seconds. A stream
  does not replay events, and commit statuses send none.
- The result's `wake` field records how the wait paused. `events` means it
  listened. `polling` means it slept on a timer. `none` means the first read
  already satisfied the predicate.
- `polling` carries a `reason`: `run-target`, `other-host`,
  `origin-unresolved`, or `listener-refused`. A refused listener also carries
  the first line of the CLI error in `detail`.
- A refused listener is not a failure. The account may lack the preview, or the
  CLI may be older. The wait continues on its timer.

The observer does not track reviews, merges, or merge conflicts. To wait for one
of those, run one bounded listener and then read the pull request:

```sh
gh event listen --resource https://github.com/OWNER/REPO/pull/<pr-number> \
  --event com.github.pull_request.review.submitted.v1,com.github.pull_request.state.changed.v1 \
  --timeout 30m
```

Exit status 8 means the bound passed without an event. Events from before the
listener attached are not delivered, so read the current state after it starts.

## Observe a stacked pull request

Each layer of a stack is its own pull request with its own head and checks.
GitHub runs workflows and evaluates required checks for every layer as if it
targeted the stack's trunk. A layer can merge only when every layer below it
also meets those requirements.

- List the layers with `gh stack view --json`. Record each layer's pull request
  number and head SHA.
- A clone holds one armed observation. Observe one layer at a time, from the
  bottom up. A layer that is already terminal returns at once.
- A stack rebase and push moves every head above the changed layer. An armed
  observation then ends with a head-changed error. Arm it again with the new
  head. Check results from the earlier head do not carry over.
- Report each layer's result separately. Passing checks on the top layer do not
  cover the layers below it.

Use `pull-request-lifecycle` to create, rebase, publish, or land the stack.

## Timeout Selection

Prefer `--timeout auto` and inspect the arm result before yielding. Selection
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

A timeout keeps `active.json` and the original target, baseline, and predicate.
Extend its deadline explicitly, then await the same request:

```sh
uv run --locked --script "<path-to-skill>/scripts/ci_wait_for_actions" --repo . \
  resume --timeout auto --json
uv run --locked --script "<path-to-skill>/scripts/ci_wait_for_actions" --repo . await --json
```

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
