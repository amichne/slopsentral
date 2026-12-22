# Analysis Index Seeds

Use when a CI job starts a code analysis tool from an index that an earlier run made.
A seed is that index, with the dependencies it describes. It shortens the run.
It is not evidence about a commit: the verdict comes from the analysis of the
current checkout.

## Decide who writes and who reads

| Run | Restore | Save | Reason |
| --- | --- | --- | --- |
| Push to the default branch | Yes | Yes, when no seed has the exact key | The code was reviewed |
| Pull request from the same repository | Yes | No | A save fills the quota with an entry that only this pull request can read |
| Pull request from a fork | Yes | No | The analysis can run the build code of the fork |

- Use separate restore and save steps. A combined cache action also saves on a pull request.
- Use `pull_request` with a read-only token. A `pull_request_target` job runs with
  the authority of the default branch, so untrusted build code could write a trusted seed.
- Assume that anyone who can open a pull request can read the seed. A project
  model or a file content cache can reveal private paths and source. Export the
  smallest index, and never put a private repository's seed in a public registry.

## Choose the key

Put each fact that the tool requires to match in the key. A Kast index requires
the same build of Kast, operating system, processor, store path, and Gradle home.
Then add a digest of the files that select the libraries, such as Gradle build
files and version catalogs.

Do not use the commit as the key when the tool scans the checkout again on each
run. Each push would then save a large entry that gives no more reuse.
Permit a prefix match on the tool build, because an index with some of the
libraries still helps. Never permit a prefix match across tool builds.

Restore the dependency files before you import the index. A tool can discard the
index of a library that is absent.

## Keep the result correct

- A seed that is absent, evicted, or refused gives a slow run, not a failed one.
- An analysis that times out or answers in part is not a pass, with or without a seed.
- When a seed is suspected, run the same commit without it and compare the verdicts.
- Measure both starts on the target repository before you require the check. Record
  the seed size against the cache quota.

## Share seeds between repositories

Keep one producer for each repository. An index records absolute paths and the
exact libraries of its build, and a shared writer becomes a trust boundary for
each reader. What repositories can share is the workflow and its pinned scripts.

Reconsider a shared seed when several repositories resolve the same libraries and
the measured time for a repository's first run is a problem. Then publish an
immutable artifact from one trusted workflow, and let each reader pin its digest.

Sources: [Kast index reuse](https://github.com/amichne/kast/blob/main/docs/public/reuse-index.mdx)
and [GitHub cache scope](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#restrictions-for-accessing-a-cache).
