# Evidence from Git

Read why work happened from commits and times. A transcript shows what an agent said, for the sessions that
you have. Git shows what every worker did, whatever tool the worker used.

| Question | Evidence | Meaning |
| --- | --- | --- |
| Did a push change the work? | `git patch-id --stable` of the diff from the merge base | The same identity means the same change |
| Did a push move the base? | `git merge-base` with the default branch, for both heads | A newer merge base means a rebase or a merge |
| Was the rebase needed? | `git merge-tree --write-tree` of the older head and the default branch at that minute | Exit code 1 means a conflict |
| Did two open changes need an order? | `git merge-tree` of their final heads | Exit code 1 means that one of them had to adapt |
| When was the work written? | The newest author time | A rebase keeps it |
| When was it rebased? | The newest commit time | A rebase moves it |
| Was a tree tested before? | The tree identity of the landed commit and of the green head | Equal trees give equal results for the same job |

## Work that was held back

A worker who waits for another landing leaves this trace: the author time is before the landing, the commit
time can be after it, and the change opens some minutes after it. One such case proves nothing, because landings are
frequent. `ci_load.py held` counts the cases, moves all landing times of the repository around a circle
2,000 times, and counts again. `held.excess_percent` is the surplus over chance, and `held.shift_test_p` the
share of moves with at least as many cases.

`held.same_files` counts the held changes that stand on that landing and share a file with it. These had a reason to
wait. The others are the changes that a stack, or no wait at all, would have opened earlier.

The test cannot see work that was never committed before the landing, and it does not prove intent.
