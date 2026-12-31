# Executable Check Contract

Use this contract when a command proves RED and GREEN.
[check_record.py](../scripts/check_record.py) applies it to every runner that writes
JUnit XML. Apply it yourself to a compiler, a linter, or another check.

## Check Specification

Treat a check as one value. The script reads it from a JSON file:

```json
{
  "schema_version": 1,
  "working_directory": ".",
  "argv": ["uv", "run", "--locked", "pytest", "--junitxml=build/check.xml", "tests/test_page.py"],
  "environment": {"PAGE_SIZE": "3"},
  "timeout_seconds": 120,
  "reports": "build/check.xml",
  "test": {"classname": "tests.test_page", "name": "test_resumes_in_order"},
  "assertion_sources": ["tests/test_page.py", "tests/fixtures/pages.json"],
  "expected_red": {"kind": "failure", "message": "page lost an identity"}
}
```

- `working_directory` and `assertion_sources` are relative to `--root`. The default root
  is the Git root that holds the specification file.
- `argv` is a list of arguments. The script starts no shell.
- `environment` is optional. It adds variables to the inherited environment.
- `reports` is a glob relative to `working_directory`. Name only reports that this
  command writes.
- `test` is the exact identity in the report. After `EMPTY_SELECTION`, `reported_tests`
  lists the identities that the run did report.
- `assertion_sources` names every test and fixture file that decides the result.
  The script cannot find one that you omit.
- `message` is a literal part of the failure message. Choose text that only the intended
  gap produces. `kind` is `failure` or `error`, as the runner reports it. The page for your
  [language](../SKILL.md#language-pages) says which one.

A changed argument, working directory, declared variable, assertion source, or
expected result makes a different check. It breaks the RED-to-GREEN comparison.
Take RED again after such a change. Name each inherited variable that affects the
result in `environment`.

The record holds the full specification, so put no secret in it. Name only the
inputs that can affect the result.

The script never replaces a record. Give each run a new `--record` path outside
the source tree, unless the repository has a place for such evidence.

## Qualifying A Check

A useful TDD check is:

- focused enough that its failure explains the next implementation slice;
- repeatable with controlled inputs;
- non-zero when the acceptance behavior is absent;
- zero only when the acceptance behavior is present;
- observational: it may create caches or temporary output, but it must not edit
  the implementation or silently repair the subject under test;
- fast enough to rerun through the focused loop.

If a raw tool does not map the target claim onto exit status, wrap it with the
smallest assertion script or existing test harness. Make a complex or reusable
wrapper a checked-in repository script rather than a fragile shell one-liner.

## Valid And Invalid RED

Valid RED proves the intended gap. A focused assertion, compiler diagnostic, schema
rejection, or linter finding names the behavior being added.

Invalid RED proves only that the check cannot yet be trusted. The script names
the cause in `reason`:

| Reason | Meaning and repair |
| --- | --- |
| `NOT_STARTED` | The process could not start. Repair the tool or `argv`. |
| `TIMEOUT` | The time limit ended the process group. Find the hang before you raise the limit. |
| `NO_REPORT` | No report came from this run, as after a compile error. Read the console output. |
| `NOT_COLLECTED` | The test is absent and another entry failed, as after an import error. Repair collection. |
| `STALE_REPORT` | Only an earlier run or a build cache supplied the result. Add the runner's rerun option to `argv` and take RED again. |
| `MALFORMED_REPORT` | A report is incomplete or is not JUnit XML. Repair the reporter. |
| `AMBIGUOUS_TEST` | Several results have the declared identity. Select one. |
| `SKIPPED` | The runner skipped the test. Enable it. |
| `EXIT_CONTRADICTS_REPORT` | The exit status and the report disagree, or a signal ended the command. Find the other cause. |
| `WRONG_FAILURE_KIND`, `WRONG_FAILURE_MESSAGE` | The test failed for another cause. Investigate it before you implement. |
| `ANOTHER_TEST_FAILED` | The declared test passed and another one failed. Repair or isolate it. |
| `PASSED_WITHOUT_RED` | The test passes and no RED record exists. Report it as baseline or reuse evidence. |
| `SPECIFICATION_CHANGED`, `ASSERTION_SOURCE_CHANGED` | The check is not the one that gave RED. Take RED again. |
| `ASSERTION_SOURCE_CHANGED_DURING_RUN` | The command edited its own assertion source. Make the check observational. |

You still have to exclude three causes. A command can restore an old report that has no
timestamp. Use a command that runs the test. A flaky failure can carry the declared message.
So can a network, permission, or service failure when the message is too general.

Repair or isolate an invalid RED, then rerun before touching the implementation.
Never weaken the check merely to obtain GREEN.

## Qualifying GREEN And Reuse

For a check without JUnit XML, inspect the result for the selected assertion and
relevant skips. Exit zero from a check that examined nothing does not prove the behavior.

A cache hit may reuse prior verification only when the runner's input tracking
covers the changed implementation and the relevant assertion/fixture. For the
initial RED/GREEN demonstration, force only the focused check to execute if
the report cannot establish that relationship. Do not disable caching globally.

If an unchanged current-code check already passes, classify it as baseline or
reuse evidence. Investigate weak coverage against the requested requirement;
do not demand failure as a prerequisite to recognizing existing capability.

When new edge cases are added after GREEN, report their own baseline and result.
If recovering an earlier RED is necessary, use an isolated checkout with the
same check source against the earlier implementation; never reset shared user
work to manufacture a retrospective failure.

## Shell Boundaries

- Prefer checked-in wrappers and argument arrays over shell interpolation.
- Preserve the real exit status; avoid `|| true`, accidental pipeline masking,
  and other constructs that convert failure into success.
- Use a temporary fixture or disposable worktree when RED would otherwise damage
  shared state.
- Keep setup or preflight commands separate from the check specification so a
  setup failure cannot impersonate RED.
- When a check requires external state, record that dependency and distinguish
  product failure from network, authentication, or service failure.

## Widening Rings

The focused check owns RED and GREEN. Broader commands are verification rings,
not substitutes for the missing focused failure:

1. the same focused check;
2. neighboring module or package checks;
3. repository-wide build, lint, or validation;
4. remote CI or deployment proof when the requested scope requires it.

Name the intended rings and why each is needed before implementation. Complete
mandatory repository checks even when they are broader than the focused loop.
Stop widening at the smallest ring that proves the affected surface. If a wider
ring fails for an unrelated reason, report it separately without erasing the
focused GREEN evidence.

Report completed checks once. Rerun after changed inputs, a failure, or a named
unresolved risk, not because another agent or phase has started. Wall time is
useful for choosing a cheaper equivalent check; it is not correctness evidence.

### Tests That Already Fail

A test that fails locally for an environment reason hides a regression in the same test.
Before a change, find each such test that the change can affect and make it runnable. Fetch the missing input or install the tool only when the task already permits it.
If you cannot, record the test as unverified for this change and save its failure message.
A test name alone does not identify a known failure. Compare its message with the saved baseline message.
Read the CI result for exactly those tests before you report the change as proved.
Without a CI result, report those tests as unverified.

Four compatibility tests failed in a development container at every commit because pinned history was absent.
A writer and the coordinator both reported them as known container failures. A change then broke the same four
tests for a real cause. Only CI showed it, after the change was published and reviewed.
