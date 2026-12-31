---
name: "kotlin-gradle-validation"
description: "Explicit-only: use when the user selects this skill by name for focused Kotlin or JVM Gradle diagnosis, native report parsing, coverage, or incremental-build checks. A Gradle or compiler failure alone does not select it; run repository-native Gradle commands directly."
disable-model-invocation: true
---

# Kotlin Gradle Validation

Use this skill for a repeatable Kotlin or JVM build/test loop. Prefer the
repository's Gradle wrapper and native reports. Bundled parsers are optional
projections over existing reports; the runner is optional when a long command
needs a durable machine-readable handoff.

This skill is explicit-only. A Kotlin file, Gradle failure, or another skill's
reference does not authorize implicit invocation. Necessary repository-native
Gradle commands remain available without this skill.

## Operating Contract

- Discover the Gradle project before running broad tasks.
- Prefer the target repository's Gradle wrapper.
- Let the invoking terminal or harness capture ordinary command output. Do not
  create a second log merely to prove a short command ran.
- Read JUnit XML, JaCoCo XML, Kotlin build reports, and Gradle problem reports
  before interpreting incomplete console text.
- Run targeted module or test tasks before full suites.
- Never call a build green until the relevant Gradle command exits successfully.
- For build authoring, read the build-logic contract in `kotlin-design-practices`
  before editing. Catalogs, plugin application, lazy task dataflow, and affected
  module edges are correctness contracts, not optional performance cleanup.
- Keep domain modeling and API shape in `kotlin-design-practices`; keep CI
  topology in `github-ci-operations`, and report CI topology as out of scope
  when that skill is not installed. Use `gradle-performance-engineering` for
  performance baselines, Develocity API analysis, and cache/compilation experiments;
  this skill owns correctness and native report diagnosis.

## Workflow

1. Discover the build.
   Read settings, root build files, wrapper properties, version catalogs, and
   relevant module build files. Determine the JDK, Kotlin and Gradle versions,
   test framework, plugins, and narrowest owning task.
   Include convention builds and their separate settings/catalog scope. Map
   changed producers, consumers, module groups, and their boundary owners.

2. Name the claim.
   Choose one concrete target: compile, a specific test, module tests, coverage
   threshold, flaky-test cause, or incremental-build behavior.

3. Select execution or report inspection from the claim.
   For a current build or test result, run the narrowest command directly.
   For diagnosis of a supplied run, inspect its identified native reports first;
   those reports do not establish the current checkout's build status.

   ```bash
   ./gradlew :module:test --tests 'com.example.FocusedTest'
   ```

   `<skill-dir>` below is this skill's installed directory; run its scripts from
   the target repository.
   Use `<skill-dir>/scripts/run_gradle_task.py` only when the result must survive an
   interruption or cross-process handoff. Use `--stacktrace` only when native
   reports are insufficient.

4. Read structured artifacts when diagnosis or a claim needs them.

   - Tests: `<skill-dir>/scripts/parse/junit_results . --require-pass`.
   - Coverage: `<skill-dir>/scripts/parse/jacoco_report . --threshold 80`.
   - Incremental compilation: `<skill-dir>/scripts/parse/kotlin_build_report .`.
   - Gradle problem reports own configuration and deprecation details.

   Take the result from `verdict` and the exit code. [Report verdicts](#report-verdicts)
   gives the next action for each one.

   Parser stdout is enough for an uninterrupted turn; do not persist another
   JSON file unless a caller requires one.

5. When the task includes a fix, change the narrow boundary.
   Map evidence to source, test, configuration, or infrastructure. Do not hide a
   focused failure behind a broad refactor or aggregate build.
   For diagnosis-only work, report that boundary and the missing evidence without a source edit.

6. Verify proportionately.
   After a fix, rerun the focused command. Widen to the owning module, direct consumers, or a
   required aggregate task only when the changed contract reaches that ring. Do
   not repeat an unchanged successful check merely to fill a sequence.
   For incremental claims, an identical rerun is a different experiment: verify
   reuse, source/ABI invalidation, and added/removed generator inputs as applicable
   using the build-logic contract. Never substitute `clean` for these checks.

## Failure Handling

- Compilation: start with the first stable compiler diagnostic and source span.
- Tests: start with JUnit assertion data and the relevant stacktrace head.
- Coverage: inspect the lowest relevant class or branch; do not chase a number
  with implementation-mirroring tests.
- Configuration: check plugin, Gradle, and JDK compatibility plus generated
  sources.
- Flakiness: isolate time, randomness, ordering, filesystem, network, coroutine
  scheduler, and shared-container coupling.

## Completion

Report the exact commands and outcomes, native report paths or parser output
used for diagnosis, the fixed boundary, and any wider validation not run. A
claim is supported by the focused command result and relevant native artifact;
runner JSON and copied logs are optional transport, not stronger proof.

## Script Map

- `scripts/parse/junit_results`: JUnit XML test verdict and failure details.
- `scripts/parse/jacoco_report`: JaCoCo XML line coverage verdict.
- `scripts/parse/kotlin_build_report`: Kotlin incremental compilation verdict.
- `scripts/run_gradle_task.py`: optional durable capture for a long-running or
  transferred Gradle command.

## Report Verdicts

Each parser prints one JSON object with a closed `verdict`. Exit 0 supports the
claim. Any other exit code does not. No parser proves that a report belongs to
the current checkout, so run the Gradle task first.

No parser follows a linked directory. `errors` names each unreadable directory
and each link that could lead to reports. Correct the access or the link, or
select one part with `--module` or `--report`.

### Tests

Record the start time, run the Gradle task, then select its reports:

```bash
started="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
./gradlew :app:test
<skill-dir>/scripts/parse/junit_results . --module :app --since "$started" --require-pass
```

With `--require-pass`, exit 0 means `PASSED` and exit 1 means any other verdict.
Without it, exit 0 means only that parsing completed, even when tests failed.
`--since` excludes older and undated reports and lists them in `staleReports`.

| Verdict | Meaning | Next action |
| --- | --- | --- |
| `PASSED` | At least one test passed and none failed | Compare `suites` with the request |
| `FAILED` | At least one execution failed, including a failed retry | Read `failures` |
| `NO_TESTS` | The reports contain no test | Correct the filter or the task |
| `ALL_SKIPPED` | Every test was skipped | Find the skip condition |
| `NO_REPORTS` | No report matches | Run the test task |
| `STALE_REPORTS` | Every report predates `--since` | Rerun with Gradle's `--rerun` option |
| `INCOMPLETE` | A report is unusable, or a directory was not searched | Read `errors`; do not use `partial` as a total |

### Coverage

| Verdict | Exit | Meaning | Next action |
| --- | --- | --- | --- |
| `COVERAGE_REPORTED` | 0 | All reports parsed; no threshold was given | Read `aggregate` |
| `THRESHOLD_MET` | 0 | Line coverage reaches the threshold | Compare `modules` with the build |
| `BELOW_THRESHOLD` | 1 | Line coverage is lower | Read `lowest_coverage_classes` |
| `NO_REPORTS` | 2 | No report matches | Enable the XML report and run `jacocoTestReport` |
| `NO_LINE_DATA` | 2 | The reports contain no lines | Select a module with classes |
| `INCOMPLETE` | 2 | A report is unusable, or a directory was not searched | Read `errors` |
| `OVERLAPPING_REPORTS` | 2 | Two reports count the same class | Select one set with `--report` |
| `INVALID_ARGUMENTS` | 2 | For example, the threshold is `90%` | Give a number from 0 to 100 |

### Incremental compilation

Set `kotlin.build.report.output=file` in `gradle.properties` before the build.
The parser judges only the newest build. Use `--report FILE` for another build.

| Verdict | Exit | Meaning | Next action |
| --- | --- | --- | --- |
| `INCREMENTAL` | 0 | Every Kotlin compilation that ran was incremental | Check that `compilations` lists the edited module |
| `NON_INCREMENTAL` | 1 | At least one compilation was not incremental | Read its `reason`; a first build is expected here |
| `NO_COMPILATION` | 1 | No Kotlin compilation ran | Edit a source file and rebuild |
| `BUILD_FAILED` | 1 | The recorded build failed | Correct the build first |
| `UNRECOGNIZED` | 2 | A task or report has no known evidence | Read the report itself |
| `NO_REPORTS` | 2 | No report was found | Enable the report and rebuild |
| `UNREADABLE_REPORT` | 2 | The newest report cannot be read | Rebuild |
| `INCOMPLETE` | 2 | A directory that can hold a newer report was not searched | Read `errors`, then select a file with `--report` |
| `INVALID_ARGUMENTS` | 2 | The command line is wrong | Read `error` |

The reader still decides whether the tested tasks cover the claim, whether a
module lacks a report, and whether a non-incremental reason is acceptable.

## Standalone Hook Primitives

Kotlin Engineering selects no hooks. The standalone `gradle-check-green` primitive needs explicit composition and configuration.
Without an explicit command it skips
and claims no verification. To require a focused command at Stop, configure
`INTELLIGENCE_GRADLE_CHECK` or a single argument line in
`.intelligence/gradle-check-command`, for example
`:app:test --tests com.example.FocusedTest`. Use explicit tasks;
`{changedTasks}` inference is unsupported. `off` disables the check.

An opted-in command runs when build-owned files changed, even if a manual
check already passed. Choose this extra repository gate deliberately; the hook
does not reuse a previous success without proof of identical inputs. The Codex
adapter does not rerun on a Stop continuation; report unresolved failures and
rerun the focused command directly when needed.

Ordinary invocation streams output without evidence files. Set
`INTELLIGENCE_GRADLE_LOG_DIR` only when durable capture is required. The Codex
adapter reports bounded outcomes without copying build output into model
context; use native reports or invoke the check directly for diagnosis.
