# Kotlin and Gradle: how to run the check

The core of this skill says what to prove. This page says how to prove it in a
Kotlin or Java project that Gradle builds.

## Select one test

```json
{
  "argv": ["./gradlew", ":orders:test", "--rerun", "--tests", "demo.PageTest.resumes in order"],
  "reports": "orders/build/test-results/test/TEST-*.xml",
  "test": {"classname": "demo.PageTest", "name": "resumes in order()"},
  "expected_red": {"kind": "failure", "message": "page lost an identity"}
}
```

These fields replace the same fields of the [check specification](executable-check-contract.md#check-specification).

- Name one module. `--tests` takes the class and the function name, and it accepts
  the spaces of a backtick name.
- The JUnit Jupiter report adds `()` to the function name. The selector does not.
- Keep `--rerun`. Without it, Gradle can keep or restore an earlier report, and the
  record gives `STALE_REPORT`. The option reruns only that task, so do not use
  `--rerun-tasks` or `clean`.
- Gradle reports an exception in a test as `failure` too. Choose a message that only
  the missing behavior gives.

## Let the compiler give RED

A compile error gives `NO_REPORT`, because no test ran. When the claim is that a call
must not compile, the diagnostic is the evidence. Run `:orders:compileTestKotlin`, and
require the message at the intended line. Use `negative-capability-proof` when it is installed.

## Isolate the build and its resources

- Test a Gradle plugin or build logic with a Gradle TestKit project in a temporary directory.
- Keep a Gradle home that `withTestKitDir` sets out of a JUnit `@TempDir`. Create a new
  folder below the build directory, and let no test delete it. The TestKit daemon continues
  after `GradleRunner.build()` and still writes there. The deletion can then fail with
  `DeletionException` after every assertion passed.
- Create the coroutine scope and the test dispatcher in each test. Do not replace the main
  dispatcher for a whole class.
