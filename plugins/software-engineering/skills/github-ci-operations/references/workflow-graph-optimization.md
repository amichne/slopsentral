# Workflow Graph Optimization

Use this reference when a workflow change alters dependency order, matrix
shape, repeated setup, cache reuse, artifact flow, or expected duration.

## Model Proof Before Runner Proof

Derive the graph from the workflow file and its run records. Do not write it by hand.
Save the jobs of each comparable run, then run the command:

```sh
gh api "repos/OWNER/REPO/actions/runs/RUN_ID/jobs?per_page=100" > jobs-RUN_ID.json
uv run --locked --script "<path-to-skill>/scripts/workflow_graph.py" \
  --workflow .github/workflows/NAME.yml --jobs jobs-*.json > graph.json
```

| Outcome | Exit | Meaning | Next action |
| --- | --- | --- | --- |
| `GRAPH_COMPLETE` | 0 | The file settles the graph, and each task has a duration. | Read `critical_path`. Give `model` to the checker. |
| `GRAPH_UNMEASURED` | 1 | A task or the full workflow has no usable sample. | Save another run that succeeded. Read `unmeasured` and `runs`. |
| `GRAPH_PARTIAL` | 1 | The file leaves a fact to GitHub, such as a `fromJSON` matrix, a job `concurrency` group, or a run whose workflow name cannot be confirmed. | Settle each entry in `unresolved`. |
| `INVALID_WORKFLOW` | 1 | The file has a duplicate key, a cycle, an unknown need, or another named fault. | Correct the workflow. |
| `UNMATCHED_RUN` | 2 | The run contradicts this file: another workflow name, other jobs, or a job that started before its need ended. | Save a run of this version of the file. |
| `UNUSABLE_INPUT` | 2 | An input is missing, incomplete, contradictory, or not a jobs response. | Save the input again. |

One model task is one execution, so each matrix cell is a task.
A duration is the median of the jobs that succeeded. A job without a sample stays unmeasured.
`critical_path` gives the path, its duration, and the slack of each task.
It assumes that every job runs and that no job waits for a runner.
`runs[].longest_wait` names the job that started latest after its last need ended.
The command gives no verdict on that wait, because the records do not separate a busy runner from a hidden order.
Compare it with the queue time that you expect. If it is much longer, look for an order that `needs` does not show.

If `model_gaps` is empty, the checker accepts `model` as it is.
Otherwise, add by hand only the facts that `model_gaps` lists, then copy `baseline` to `candidate`.
The checker rejects the model until you fill every gap.
`observed_names` holds the durations of jobs that the file does not name, such as the cells of a dynamic matrix.

These judgments stay with you:

- whether the runs are comparable, and whether `runs[].head_sha` used this version of the file;
- whether a run in a `RUN_IDENTITY` entry belongs to this workflow;
- whether each `needs` edge is causal;
- which proof each output ID stands for, because the command names only job checks and uploads;
- the `executionClass` of a task that the command marks `other`;
- the budgets in `expectations`, which start as a provisional comparison of the workflow with itself.

To compare a change, derive one graph from each version of the file.
Put the `baseline` plan of the changed version in `candidate`:

```sh
jq -n --slurpfile old old.json --slurpfile new new.json \
  '$old[0].model | .candidate = $new[0].model.baseline' > workflow-model.json
```

A new or changed job has no sample before its first run.
Enter an estimate for it, and keep `timingEvidenceMode` at `provisional`.

Use medians to schedule the deterministic graph. Report means to expose skew,
but do not let an outlier-heavy mean decide a blocking duration check. Treat a
model with fewer than five comparable samples per changed task as provisional;
keep it report-only until the sample floor is met.

Run the bundled checker on the model. For one graph, get it with `jq .model graph.json`.

```sh
uv run --locked --script "<path-to-skill>/scripts/ci_workflow_model.py" workflow-model.json
```

The input contract is
[workflow-graph-model.schema.json](workflow-graph-model.schema.json). The
checker always rejects missing dependencies, cycles, duplicate proof ownership,
output loss, and unjustified task growth. In `blocking` timing mode it also
rejects excessive critical path, slow fan-out gates, insufficient samples, and
models whose critical path is too far from the observed workflow median.
`provisional` timing mode reports those timing findings without letting early
runner evidence become a false deterministic gate.

For an artifact edge, examine the workflow selectors with the [partial retry fixture](artifact-retry.md).
The graph model covers declared dependencies. The fixture covers the producer and consumer selectors.

## Dependency Ordering

1. Put cheap, deterministic, high-fan-out checks first. A root preflight should
   reject malformed workflow or source contracts without installing unrelated
   toolchains.
2. Fan out producers as soon as their actual prerequisites pass. Parallelism is
   useful only when the nodes do not require one another's state or output.
3. Make consumers depend on the narrowest artifact producer. Do not use a
   cross-platform matrix aggregate when the consumer needs only the Linux
   artifact.
4. Keep independent required proofs independent. A macOS job can remain a
   required check without delaying a Linux OCI consumer.
5. Join late, at the first operation that truly requires every input. Verify
   downloaded artifacts by digest, ledger, or manifest before consumption.

## Task Cardinality

Count executions, not YAML blocks:

```text
executions = triggers x matrix cells x reusable invocations x retries
```

Also count repeated checkout, toolchain, cache restore/save, artifact transfer,
and container startup operations. A new task is justified when it shortens a
shared gate, removes a false dependency, isolates permissions or failure
domains, or creates a reusable artifact. Reject cardinality growth that only
duplicates setup or proof.

Prefer one task when checks share expensive warm state and have the same
platform, permissions, inputs, and failure policy. Prefer separate tasks when
they are independently useful, have different permissions or platforms, or
produce artifacts consumed on different paths.

## Build And OCI Boundaries

- Group cache-compatible build tasks behind one toolchain, wrapper, build cache
  directory, and daemon lifetime. Prefer one build invocation for compatible task
  sets so configuration, dependency, and task caches remain reusable.
- Split build work at real platform, permission, publication, artifact, or
  failure-domain boundaries. Publish one immutable artifact plus provenance;
  consumers should not rebuild it.
- Build an OCI image or bundle once, identify it by digest, then fan out
  environment or base-image validation from that producer. Rebuilding identical
  content in every matrix cell destroys both layer reuse and equivalence proof.
- Expand only meaningful OCI axes. Do not multiply a matrix by values that do
  not change the image, runtime contract, or supported environment.
- Keep container consumers off unrelated platform joins. Their dependencies are
  the image/bundle, its provenance, and any runtime they actually install.

## Equivalence And Forward Progress

Inventory stable proof outputs before moving tasks. The candidate graph must
retain the baseline set unless an intentionally retired output is handled in a
separate contract change. Use artifact digests, ledgers, test report identities,
and package manifests where byte-for-byte outputs are practical; use stable
proof identifiers for behavioral checks.

Forward progress requires all of the following:

- the candidate output set is equivalent;
- every dependency is causal and the graph remains acyclic;
- the median-modeled critical path and fan-out gate meet explicit budgets;
- task-count growth stays inside an explicit budget;
- the modeled critical path remains close enough to observed workflow medians
  to be representative.

Do not make live runner duration a deterministic test. Runner queues, cache
temperature, hosted image changes, and network variance belong in observation
profiles. Refresh the model from comparable successful runs, review the changed
sample set, and commit the stable summary only when the repository wants the
performance budget shared.
