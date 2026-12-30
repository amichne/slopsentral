# JavaScript and TypeScript: how to run the check

The core of this skill says what to prove. This page says how to prove it with the
Node.js test runner. For another runner, read its JUnit XML once and correct these fields.

## Select one test

```json
{
  "argv": ["node", "--test", "--test-name-pattern=resumes in order",
    "--test-reporter=junit", "--test-reporter-destination=build/check.xml", "page.test.mjs"],
  "reports": "build/check.xml",
  "test": {"classname": "page", "name": "resumes in order"},
  "expected_red": {"kind": "failure", "message": "page lost an identity"}
}
```

These fields replace the same fields of the [check specification](executable-check-contract.md#check-specification).

- `classname` is the name of the enclosing `describe`. A test at the top level has `test`.
- A file that fails to load gives a `failure` whose name is the file name. It is not RED.
- A test at the top level has no timestamp in the report. An old report then looks new.
  Put the test in a `describe`, or make sure that the command always runs the test.

## Let the compiler give RED

Node.js does not check types. For a claim about types, run the type checker of the
repository, and require the message at the intended line.
