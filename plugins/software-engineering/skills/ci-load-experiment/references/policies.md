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

Five repositories, 452 changes, and 608 runner hours. The result comes from the last three days: 327 landed
changes and 369 runner hours. The first four days chose the waits.

| Policy | Runner time saved | Mean delay of a landing |
| --- | --- | --- |
| Stack everything | 15.2% | 232 min |
| Lane | 2.7% | 31 min |
| Lane and shared run | 13.9% | 31 min |
| Settled | 16.7% | 47 min |
| Full | 33.3% | 47 min |

The order alone saves little: most of the gain comes from full runs that wait for the end of the review, and
from jobs that do not run twice for one tree.
The 90th percentile of the delay was 0 minutes for the lane and 20 minutes for the settled lane, so a few
long waits make the mean. The shared run moved the 90th percentile of the verification from 26 to 46 minutes.
Use the order of the policies as a first guess. Measure your own load before a decision.

## What agents did with the order

A replay assumes that every worker follows the policy. Three agents in a simulated repository did this, in
pairs with agents that got no instruction:

| What the agents get | Runner minutes | Runner and waiting minutes | Broken trunk |
| --- | --- | --- | --- |
| The price of each run and each wait | -32% | -10%, which can be chance | 0 of 24 |
| The price and the order in writing | -32% | -20% | 3 of 24 |
| The price and the order as a command | -33%, then -37% in a second test | -19%, then -16% | 0 of 48 |

The agents without instructions broke it 1 time in 48. So give agents the order as a command that each one
runs for its own branch. `pull-request-lifecycle` has it, with its conditions.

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
- An upper layer runs again once after the layer below it is settled, also when it waited for that layer to land.
- Changes that land together start one run, which is the run of the bottom layer.
- A push that changes its content and its base keeps its run, because the record cannot tell a resolved conflict
  from new work. No push of this week was a proven conflict. If each such push after a landing was only a resolved
  conflict, every saving of a lane would be 0.8 to 0.9 points higher.
- Two changes conflict when their heads conflicted at the first of the two landings. Final heads mislead: a change
  that was rebuilt on the other one conflicts no more, or holds its content and seems to conflict.
