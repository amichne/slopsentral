# Measurement Contract

Choose a primary outcome with the build owner: developer feedback latency,
required-check completion latency, or CI compute consumption. Set project-specific
absolute and relative budgets before looking at candidate results. Cache hit rate
and CPU utilization are diagnostic measures, not universal success targets.

## Comparable Cohorts

Record source SHA, workload/task arguments, Gradle/JDK/Kotlin/plugin versions,
OS/architecture, runner image/class, CPU and memory limits, worker/test-fork limits,
daemon state, dependency availability, local/remote output-cache state, and
configuration-cache state. Record the exact change applied between revisions.
Compare within each stratum; do not pool different task sets or runner classes.

| Scenario | Controlled preparation | Question |
| --- | --- | --- |
| Cold | Disposable workspace and Gradle user home; define dependency and remote cache availability explicitly | What is first-use cost? |
| Warm no-change | Identical invocation after a successful seed build; retain outputs | Does unchanged work stay up-to-date and configuration get reused? |
| Implementation edit | Apply the same non-ABI source patch to seeded baseline/candidate trees | Is compilation incremental and limited to expected consumers? |
| ABI edit | Apply the same public-signature patch with equivalent valid consumers | Is downstream invalidation correct and bounded? |
| CI cache reuse | Fresh workspace with explicitly populated dependency/output caches | Does cache transport reduce end-to-end job time? |

`clean` removes project outputs; it does not reset dependency, remote build, or
configuration caches. `--rerun-tasks` changes reuse behavior. Neither silently
stands in for a cold or representative incremental workload. Do not delete shared
caches to simulate cold builds; isolate the experiment.

Declare the warm-up policy. Measure at least six successful runs per variant and
scenario; fewer cannot support a verdict. Alternate or randomize the
baseline/candidate order to reduce time-dependent runner noise. For controlled
paired runs, give both runs of a pair the same label. Name the percentile
estimator. Report p95 only with a sample count sufficient for the intended tail
claim, and label a small-sample tail estimate unstable. For historical cohorts,
describe confounders and avoid causal claims without reproduction.

## Get the Verdict

Do not judge the samples yourself. Write them to a JSON file and run one command,
where `<skill-dir>` is this skill's installed directory:

```sh
uv run --locked --script <skill-dir>/scripts/compare_samples.py samples.json
```

```json
{
  "schema_version": 1,
  "metric": "Gradle elapsed",
  "unit": "ms",
  "direction": "lower",
  "minimum_effect": {"kind": "percent", "value": 5},
  "design": "paired",
  "intervention": "revision",
  "baseline": {
    "identity": {"revision": "4f1c2ab", "scenario": "warm no-change", "invocation": "./gradlew assemble"},
    "unit": "ms",
    "samples": [
      {"pair": "1", "outcome": "success", "value": 8120},
      {"pair": "2", "outcome": "failed"}
    ]
  },
  "candidate": {
    "identity": {"revision": "9d03e77", "scenario": "warm no-change", "invocation": "./gradlew assemble"},
    "unit": "ms",
    "samples": [
      {"pair": "1", "outcome": "success", "value": 7450},
      {"pair": "2", "outcome": "success", "value": 7510}
    ]
  }
}
```

- `direction` names the better side: `lower` or `higher`.
- `minimum_effect` is `absolute`, in the metric unit, or `percent` of the baseline median.
- `design` is `paired` or `independent`. Omit `pair` in an independent design.
- `intervention` is `revision` or `invocation`. Only that identity field may differ.
- `outcome` is `success`, `failed`, or `cancelled`. Include every run. Only
  successful runs supply timing.

You make three decisions before you measure: the scenario, the minimum effect
that matters, and whether the cohorts are comparable. The command checks only
the identities that you declare.

| Outcome | Exit | Meaning | Next action |
| --- | --- | --- | --- |
| `IMPROVEMENT_DEMONSTRATED` | 0 | The uncertainty is separated and the median effect reaches the minimum | Check correctness, tails, and cost before acceptance |
| `REGRESSION_DEMONSTRATED` | 1 | The same evidence, in the worse direction | Revert the change or find the cause |
| `INCONCLUSIVE` | 1 | The evidence supports no claim; read `reason` | Follow the reason table |
| `EVIDENCE_UNAVAILABLE` | 2 | The input cannot be compared; read `reason` and `detail` | Correct the named problem; never supply a value that you did not measure |

| `INCONCLUSIVE` reason | Next action |
| --- | --- |
| `TOO_FEW_SAMPLES` | Measure at least six successful runs per variant, or six complete pairs |
| `UNCERTAINTY_OVERLAPS` | Plan a larger sample count, then measure both variants again |
| `BELOW_MINIMUM_EFFECT` | Report the effect as real but too small; do not lower the minimum |
| `CANDIDATE_FAILS_MORE_OFTEN` | Find the cause of the failures first |
| `CANDIDATE_CANCELLED_MORE_OFTEN` | The candidate looks better only among surviving runs; find the cause of the cancellations, then measure both variants again |
| `BASELINE_CANCELLED_MORE_OFTEN` | The baseline looks better only among surviving runs; take the same action |

A cancelled run is usually a slow run, so the runs that survive look better. The
cancellation rate is cancelled / all attempts, including failed attempts. The
failure rate is failed / (successful + failed). When both rates block an
improvement, the command reports the failure reason. A paired design drops a pair
that loses either run, but each lost run still counts in the rate of its cohort.

Some bias remains. The command accepts equal cancellation rates, even high ones.
It also accepts a regression when the baseline fails more often. Before you
report a verdict, read `attempts` and `compared`, and explain every lost run.

Do not add runs one at a time until the outcome changes. Repeated looks at the
data make a false verdict more likely.

The output gives the count, median, MAD, both rates, and exact median interval
of each cohort. The interval comes from binomial order statistics, with a
confidence of at least 95%. An independent design compares the two cohort
intervals. A paired design compares the interval of the paired deltas with zero.

### gradle-profiler samples

For an independent design, a cohort can name a column of `benchmark.csv` instead
of `samples`. The path is relative to the JSON file:

```json
"gradle_profiler_csv": {
  "path": "benchmark.csv",
  "scenario": "assemble_before",
  "sample": "total execution time",
  "iterations": 10
}
```

Copy `iterations` from the scenario configuration. A failed build stops its
scenario and leaves no row, so the CSV does not show the failure. The command
returns `INCOMPLETE_BENCHMARK` when the counts differ. Add `tool`, such as
`Gradle 8.14.3`, when one scenario ran with several versions. The command reads
only the default wide format. It rejects a title that contains a comma, because
gradle-profiler does not quote it.

## Metric Definitions

| Metric | Definition and interpretation |
| --- | --- |
| Gradle elapsed | Successful invocation end minus start, in ms; separate reported configuration and execution spans without assuming all spans are additive |
| Critical path | Dependency-constrained task timeline from supported scan data; summed task time is work, not wall time; label approximations |
| Configuration-cache reuse | Reused / attempts with a known reuse outcome; separately count stored, invalidated, disabled, failed, and unknown |
| Build-cache effectiveness | `FROM-CACHE` / (`FROM-CACHE` + executed cacheable tasks with known cache eligibility), task-instance denominator; report local/remote distinction only if exposed |
| Task avoidance | Counts of `UP-TO-DATE`, `FROM-CACHE`, executed, skipped, `NO-SOURCE`, failed, and unknown; do not count up-to-date work as remote cache hits |
| Incremental compilation | Incremental / compiler invocations with a known mode; include nonincremental reasons and downstream task count, not just compile duration |
| Dependency cost | Observed resolution/download durations and transferred bytes when available; distinguish network wait from configuration work |
| Resource pressure | Available CPU, peak memory, GC duration, worker concurrency, and idle/wait evidence with scope (process or runner); unavailable is explicit |
| CI latency | Event-to-required-check completion plus separately observed queue/startup/setup/build/upload/cache-save spans; do not attribute all overhead to Gradle |
| CI consumption | Sum of job running durations across matrix cells and attempts; distinguish runner-minutes from billed cost and apply documented runner rates only when known |
| Reliability | Failed attempts / all eligible attempts; report cancellation, infrastructure failure, test failure, and retry recovery separately |

Never manufacture eligible-task counts from missing cacheability fields. If the
server reports a different cache ratio, retain its name/denominator instead of
presenting it as this ratio. Zero denominators produce an unavailable ratio.
Configuration reuse and task-output caching are independent layers.

The command reports `candidate - baseline` in native units and
`100 * (candidate - baseline) / baseline` as percent change. A zero baseline has
no percent change, so declare an absolute minimum for it. Do not sum overlapping phase durations or scan builds executed
concurrently in one job. A faster build that increases tail latency, failures, or
runner consumption beyond agreed limits fails acceptance.

## Evidence Handoff

A concise Markdown report is sufficient: hypothesis, exact invocations, scenario
preparation, cohort identities/counts, metrics table, uncertainty, correctness
results, and decision. If automation persists JSON, define and validate a local
schema first: units, identities, finite outcome enums, nonnegative durations,
positive counts where required, and explicit unavailable reasons. Keep raw API
models separate from derived aggregates so transformations remain auditable.
