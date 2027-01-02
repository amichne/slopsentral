# Landing policies

`ci_load.py replay` keeps each landed change, its content pushes, and the time at which its owner wanted it
to land. It changes only the order, the rebases, and the runs.

| Metric prefix | Policy | What it costs |
| --- | --- | --- |
| `replay.stack_everything` | Each change stands on the newest open change | Each landing waits for everything below it |
| `replay.lane` | Only conflicting changes stack; an upper one is rebased once | A wait for the change below |
| `replay.shared_only` | One run at a time on the default branch; the newest landing covers those that wait | Each landing is verified later, and a red run names several landings |
| `replay.settled` | The lane, and the full run of a change starts after its review round | The quiet period before the first full run |
| `replay.full` | The settled lane, a shared run, and no job that already passed for the same tree | All of the above |

## What one week showed

Five repositories, 453 changes, and 616 runner hours. The result comes from the last three days: 327 landed
changes and 371 runner hours. The first four days chose the waits.

| Policy | Runner time saved | Mean delay of a landing |
| --- | --- | --- |
| Stack everything | 20.6% | 231 min |
| Lane | 9.2% | 59 min |
| Lane and shared run | 18.4% | 59 min |
| Settled | 23.1% | 73 min |
| Full | 38.2% | 73 min |

The 90th percentile of the delay was 7 minutes for the lane and 20 minutes for the settled lane, so a few
long waits make the mean. The shared run moved the 90th percentile of the verification from 26 to 43 minutes.
Use the order of the policies as a first guess. Measure your own load before a decision.

## Before you apply a policy

- **Settled** needs checks that do not run for a draft. Without that rule, a draft saves nothing.
- **Shared run** needs a concurrency group on the default branch that keeps the newest waiting run.
  Do not use it when each landing publishes its own artifact.
- **Repeated jobs** may be skipped only for an equal tree, the same job definition, and no input from outside the tree.
- **A stack that lands as one unit** needs a host that merges a stack at once, or a person who merges the top layer.
- A merge queue also gives an order. It tests every landing again, so count its runs in the comparison.

## Assumptions of the replay

- A run that a newer push follows within the quiet period finds nothing that the newer run misses.
- The observed landing time is the earliest time at which the owner wanted the change to land.
- An upper layer runs again once after the layer below it is settled.
