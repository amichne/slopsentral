# Quality In CI

Use when a repository must run the [quality contract](quality-contract.md) on GitHub Actions.
[The workflow](../assets/ci/kotlin-quality.yml) supplies the two checks that the
repository's own build does not. Keep the existing compile and test jobs.

## Add the workflow

1. Copy the workflow to `.github/workflows/kotlin-quality.yml`.
2. Set `TOOLKIT_COMMIT` to a reviewed commit of `amichne/slopsentral` that holds both scripts.
   The jobs stop with `MISSING_ENV` until you do.
3. If the design forbids no edge, delete the `references` job. Otherwise copy
   [the rule file](../assets/ci/kotlin-reference-edges.json) to the root and name each edge.
4. If the default branch is not `main`, change the `push` trigger.
5. Open a pull request with a deliberate violation. Require a job only after it
   failed for that reason and passed on the control.

| Job | Runs on | Needs | Require it |
| --- | --- | --- | --- |
| `syntax` | Pull requests | uv | After the control run |
| `references` | Pull requests and pushes to `main` | Kast, a Gradle import, and an index | After you measure its duration on this repository |

A change without Kotlin passes `syntax`. Each other result with exit 2 fails its
job, because a check that did not run is not a check that passed.

## Pin Kast

The workflow installs Kast from one commit and checks the digest of the installer.
The installer verifies the files that it downloads. To move to another build, change
`PINNED_KAST` and `INSTALLER_SHA256` together:

```sh
curl -fsSL "https://raw.githubusercontent.com/amichne/kast/$PINNED_KAST/install.sh" | sha256sum
```

The pinned build comes from the preview channel. Stable 0.55.2 uses an older public
contract, and the script refuses it. This template uses a Linux x86-64 runner. Kast reads Gradle projects only.

## Reuse the seed

A push to `main` exports a Kast index and saves it with the Gradle dependencies, unless a
seed with the same key exists. A pull request restores both and saves nothing. The key holds the Kast build and a
digest of the Gradle build files, because the index is useful while the libraries
stay the same. Kast scans the checkout's own sources on every run.

- **A seed is not evidence.** It changes the duration, and the verdict comes from the live answer.
- **A seed can be absent.** The first run, an eviction, or a new Kast build starts from nothing.
- **Restore the dependencies with the index.** Kast indexes each JAR again that was absent at import.
  The import prints how many were `absent`. Zero shows that the cache paths are complete.
- **Keep the state directories private.** Kast refuses a store that others can read, with
  `FOREIGN_STATE`. A cache restore creates parent directories with mode 755, so the job creates them first.
- **Do not name a workflow variable `KAST_*`.** Kast rejects each unknown one with `UNKNOWN_KEY`.

One local run of these steps on a project with 153 Kotlin files took 125 seconds to prepare
Kast without a seed and 76 seconds with one. The index had 124 MB and the dependencies 968 MB before compression.
These numbers do not predict another project. A large build can need more than 30 minutes without a seed.

For the rules about who can write a cache and which runs can read it, use
`github-ci-operations`.

## Pull requests from forks

Kast runs the Gradle build code of the pull request. Keep the `pull_request` trigger
and the read-only token. Never change the trigger to `pull_request_target`, and add no secret to
these jobs.

## What a pull request can change

These jobs find mistakes. They do not stop an author who wants to defeat them. A pull request can
edit the workflow, remove an edge from the rule file, or use its Gradle code to replace the script
before the check runs. Require an owner's review for the workflow, the rule file, and the build logic.
