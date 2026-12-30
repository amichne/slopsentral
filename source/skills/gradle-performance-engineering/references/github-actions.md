# Gradle on GitHub Actions

Use this reference when the slow or cached Gradle build runs in a GitHub Actions
job. `github-ci-operations` owns the workflow graph, cache trust, work selection
and quality gates for every build tool. If it is not installed, report those
parts as unassessed.

## Correlate the evidence

Examine Develocity access before collection. Match each Build Scan to its source
SHA, run ID, attempt, job, matrix dimensions, and invocation identity.
Treat Develocity authentication as its own supported API boundary. Cloud OIDC
support does not imply that Develocity supports that exchange.

Use the organization's configured Develocity instance and publishing policy.
Do not change scan terms or publish to a public service as part of optimization.

## Transport the caches

- Prefer the repository's version-compatible `gradle/actions/setup-gradle`
  integration for Gradle User Home transport. Do not manage the same directories
  through `actions/cache` or `setup-java` Gradle caching as well.
- Record configuration-cache state apart from dependency artifacts, local task
  outputs, and the remote task-output cache. A restored Gradle User Home does not
  imply a task-output hit.
- Configuration-cache transport can contain sensitive material. Use the action's
  supported encryption-key mechanism where needed, and measure the restore in
  each event context.
- Match the JDK and wrapper of the job that writes the entry to the job that reads it.

## Keep the comparison honest

Affected-task selection must include settings, version catalogs, and convention
plugins. Do not use `-x test` or `-x lint` to claim an improvement over a baseline
that ran them.

Source: [Gradle Actions setup and cache behavior](https://github.com/gradle/actions/blob/main/docs/setup-gradle.md).
Recheck the pinned action and repository policy before you change YAML.
