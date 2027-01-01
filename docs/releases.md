# Release Slopsentral

Slopsentral uses one product version for authored plugins, checkout tooling, and provider archives.
`package.json` owns that version.
Each Release Please version PR [advances the root component by one patch](AGENTS.claims#release-patch-only).
Dependency pins and schema revisions keep separate versions.

A release promotes tested retained bytes.
Publication never rebuilds the candidates or replaces conflicting existing assets.

## Version PRs and publication

1. A main push starts `Validate Source` for its exact source revision.
2. Successful qualification keeps provider archives, the Pi package, installer assets, and source-bound receipts.
3. `Release Slopsentral` admits an unpublished shared version from a successful main run.
4. The publisher admits the original producer and every candidate digest.
5. It publishes those bytes under `slopsentral-vX.Y.Z`.
6. It examines actual downloads before the release becomes current.
7. It completes the matching merged version PR's labels.
8. `Release Please` proposes the next version after a successful release workflow.

A successful release workflow can report that no new release is needed.
Ordinary commits cannot republish an existing version.
A failed main run keeps an unpublished increment pending for repair.

Release Please counts only conventional commits that change files in the root component.
A squash title such as `Add a skill` is not a conventional commit, so it proposes no version.
A `test`, `docs`, `build`, or `refactor` title is conventional, but it also proposes no version.
When a change alters a shipped skill, agent, or hook, use `feat` or `fix`, even when most of the diff is tests.
To release those changes, merge a commit that changes a file and has a `Release-As: X.Y.Z` footer.
That commit also needs a conventional title, such as `fix: …`.
Release Please ignores the footer of a commit whose title it cannot parse.
An empty commit cannot start a release because path filtering removes it.

Release Please version PRs have a separate admission rule.
The PR must come from the configured App and advance one patch.
Its exact head must pass a complete `Validate Source` run.
It can change only declared version files and `CHANGELOG.md`.
Forks, drafts, stale heads, and mixed source changes fail admission.
The job does not merge the PR when `main` gained a `feat`, `fix`, `perf`, `revert`, or breaking commit after Release Please built it.
An empty commit, or one that changes only the excluded generated trees, does not hold the PR.
The PR then stays open with the result `SUPERSEDED`, because its changelog lacks that commit.
Release Please adds the commit when the newer `main` passes, and the refreshed PR runs admission again.
Ordinary code PRs keep their normal merge process.

The App token makes a merged version PR trigger normal main validation.
The publisher then uses the candidates from that source run.
`autorelease: pending` remains until publication succeeds.
Completion adds `autorelease: tagged` and removes the pending label.
The matching PR must belong to the released source history.

[Release configuration](../release-please-config.json) owns the complete version-target set.
It includes root npm and Python metadata, both lockfiles, canonical plugins, and marketplace plugin references.
Generated provider trees are not version-update targets.
A new plugin needs a declared version target.

[Publish Harnesses](../.github/workflows/publish-harnesses.yml) separately maintains provider branches and the Codex/Copilot trees on main.
Those branches advance. A stable release archive remains immutable.
Historical Pi `0.1.N` releases also remain immutable.
The unified version line starts at `4.0.1`.

## Required GitHub App setup

Release PR creation needs a repository-scoped GitHub App installed on `amichne/slopsentral`.
Grant Contents, Pull requests, and Issues read/write access.
The workflow needs no webhook, administration permission, or Actions-write permission.

Store these values through GitHub's private secret interface:

| Secret | Content |
| --- | --- |
| `RELEASE_PLEASE_APP_ID` | Numeric App ID |
| `RELEASE_PLEASE_APP_PRIVATE_KEY` | Complete PEM private key |

The job creates a repository-scoped token and revokes it afterward.
Publish Harnesses mints the same app's token, with Contents write only, to push the published trees to `main`.
The ruleset on `main` requires each Validate Source job and the prose check from every account, and it lets only this app bypass it.
A personal repository cannot make `GITHUB_TOKEN` a bypass actor.
When you rename or add one of these jobs, change the ruleset in the repository settings also. A pull request without a required job name cannot merge.
Gradle cacheability is not required, because it runs only for some paths and GitHub waits forever for a required check that never starts.
It does not reuse that token for release publication.
The workflow has no fallback to `GITHUB_TOKEN` for version PR creation.
Never put credentials in source, issues, or session text.
A local workflow result cannot establish remote secret configuration.

For an authorized retry on main, use:

```sh
gh workflow run release-please.yml --repo amichne/slopsentral --ref main
```

## Verification and recovery

For a release-policy change, run:

```sh
npm run check:release
node --test tools/tests/release-please.test.mjs
uv run --locked pytest tools/python_checks/test_release_version.py tools/python_checks/test_release_assets.py tools/python_checks/test_pi_release_workflows.py
```

The updater test uses the action's exact Release Please library version.
It changes a disposable checkout and makes sure that uv accepts the resulting lock unchanged.
Keep the dependency pin, action pin, and updater assertions aligned.

A failed qualification run supplies no publication authority.
If a version PR merges before failure, repair the cause through a normal PR.
The next successful main run can publish that still-unpublished version.
The publisher completes the original version PR even when the released source includes that repair.

Interrupted publication can leave a tag or draft.
Inspect that state before retry and preserve conflicting existing bytes.
After a failed Validate Source run on main, re-run all jobs, not only the failed ones.
A partial re-run keeps the Pi candidate of the failed attempt, and the publisher rejects it with `EARLIER_ATTEMPT`.
If publication succeeds but labels fail, examine downloads before the idempotent label-finalization operation.
Do not remove a pending label to imply publication success.

[Version selection](../tools/release_version.py) owns version and PR admission.
[Provider candidates](../tools/release_assets.py), [Pi candidates](../tools/pi_candidate.py), and
[setup packaging](../tools/setup_assets.py) own their receipts.
The [publisher workflow](../.github/workflows/release-pi.yml) composes those owners.
Setup receipts accept complete two-file, five-file, seven-file, and nine-file inventories.
The seven-file inventory adds the canonical Kotlin detector and its lock.
The nine-file inventory adds both audit modules.
Partial inventories and duplicate filenames fail admission.
Receipt schema 2 binds the version to `package.json` at the admitted source commit.
Run identity and producer attempts remain separate facts.

Use the [Pi recovery guide](pi-install.md#scope-updates-and-recovery) for consumer rollback.
Local tests establish policy and candidate behavior. An actual hosted run and download establish publication.
