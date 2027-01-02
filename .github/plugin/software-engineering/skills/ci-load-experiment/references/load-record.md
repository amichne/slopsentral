# The load record

`load_record.py` owns the record and the `Provider` protocol. The analyses read only the record.

## Add a provider

Write one class with five methods, and add it to `PROVIDERS` in `ci_load.py`:

| Method | Returns |
| --- | --- |
| `trunk()` | The name of the branch on which changes land |
| `clone_url()` | The address for a bare clone |
| `changes(window)` | Each change: number, source, base, and the times at which it opened, closed, and landed |
| `runs(window)` | Each CI run: workflow, trigger (`CHANGE` or `TRUNK`), commit, source, start, end, and result |
| `jobs(run)` | The runner minutes of each job of one run |

A source names the repository and the branch of a head. Write it the same way for a change and its runs,
because two forks can use one branch name.

`load_github.py` is the example. A CI provider that does not host the code, such as CircleCI, takes `changes`
from the host and `runs` and `jobs` from the CI provider. Git supplies every other fact, so the adapter
classifies nothing.

## Prices

- A green run costs the median runner minutes of up to six green runs of its workflow and trigger.
  This keeps the noise of one runner out of the comparison, and needs few requests.
- A cancelled run costs the share of its usual duration that it ran.
- A failed run costs a full run. This is too high when a failure stops early.
- A workflow without a green run gets its price from its failed runs, and from its cancelled runs when it has no others.
- Runner minutes of different machine types count equally. Multiply them by the price when the decision is about money.

## Check the record

- The number of landed changes agrees with the provider.
- `count.unmeasured_pushes` is zero or explained. A shallow clone has no merge base for old heads and makes
  content pushes look like moved bases. Use the full history.
- Find a rewrite of the default branch in the period. Heads from before it have no merge base.
