# Focused Behavior Tests

Test the smallest boundary that owns the invariant through an interface its
caller can use. A module API, pure function, parser, compiler fixture, or adapter
can be the right boundary. Public behavior does not mean starting the entire
application, opening a browser, or launching an IDE.

## Choose Assertions That Discriminate

- Name the input, observable outcome, and plausible wrong behavior rejected by
  the test. Prefer one coherent behavior; use as many assertions as it needs.
- Obtain expected results from the contract or independently authored fixture.
  A test that calculates its expectation through the production function can
  reproduce the same bug on both sides.
- Assert identities, values, and ordering when they are part of the contract.
  Counts alone can pass despite duplicates, replay, or substitution.
- Exercise one valid control and the closest meaningful failure boundary when
  the change affects rejection, isolation, authority, or a type invariant.
- Prefer a compiler or schema assertion for a claim those mechanisms can prove.
  Keep behavioral tests for the claims they cannot prove.

```text
Given four distinct production-issued results and page size three,
when the consumer resumes the emitted continuation,
then the pages contain the four expected identities in order without replay,
and a continuation for another authority is rejected.
```

Those assertions protect one paging contract. They need not become separate
application-wide tests or a mock verification for every collaborator.

## Recognize An Injected Failure By Identity

Recognize a failure that the test injects by object identity or by a type that only the test raises. Never use its
message text. Library code between the injection point and the assertion can change the attributes and the text of
an exception, and a patch release can add such a change.

```python
class InjectedFailure(OSError):
    """Raised only by this test; the library still handles it as an OSError."""

failure = InjectedFailure("step 12")
# Inject `failure`, run the subject, and keep the exception that arrives as `caught`.

assert "step 12" in str(caught)  # Bad: the library can change the text.
assert caught is failure  # Good: the same object, whatever its text.
```

Some library code raises a new exception in place of the one that it caught. `shutil.copytree` of Python collects
each failure into its own `shutil.Error`, so neither the object nor its type arrives. There, assert the type that
the library documents, and assert separately that the injection point was reached.

A test recognized an injected `OSError` by its message. It passed locally and failed in CI, where a newer patch
release of Python ran. There, `shutil.rmtree` set `filename` on the exception, and the text became
`[Errno None] None: <path>`. When a test depends on library internals, run it on the version that CI pins before
you report it as passed.

## Vary What Must Not Matter

Tests usually vary the input that changes the result. A defect can hide in a
condition that every test holds equal.

- List what the contract says must not affect the result, such as input order,
  unrelated records, group sizes, or how difficult each group is. Change one at
  a time and require the same result. This relation is the expected value, so
  the test needs no separate answer.
- For a statistical claim, simulate data without the claimed effect and compare
  the rate of false claims with the stated limit. Include groups that differ in
  size and baseline.
- When several spellings must name one value, such as the paths that a consumer
  resolves to one file, compare parsed values and generate the spellings from
  the grammar that the consumer accepts. Measure that grammar on the consumer.
  A list of spellings written by hand proves only the cases that its author
  thought of.

A benchmark report once claimed that an equal improvement was local to one
group in 24% of simulations, against a limit of 5%. Its author had simulated
only groups of equal difficulty. One relation shows the defect directly:
adding cases that cannot improve must not change the comparison.

A check once had to find each manifest string that named one file. Four repairs
each added spellings to a list, and each review found one more: a path in a
nested object, a parent segment, a pattern, a trailing `/.`. One run of the
consumer's validator showed how it reads these forms: it resolved `./dir/.` and
`./.`, read a pattern as a literal name, and rejected each path that contains
`..`.

## Test At The Declared Limit

- Give the largest supported input one owner and derive each related limit from
  it. Reject a larger input with a named outcome.
- Run the largest accepted input in the least favorable shape, under a time and
  memory limit. A common shape can be cheap where all-different values are not.
- Test the first rejected size.

The planner of the same report accepted 1,000 cases for each group, while its
exact test ran out of 512 MiB at 200. No test used the size that the planner allowed.

## When A Check Accepts More

A rule that refuses an input also hides each defect behind it. A test that the input is now accepted proves only the first step.

- List the later steps that assumed the refused case could not occur, and test each one with the new input.
- Where a later step claims a complete or correct answer, compare it with an independent source, such as the compiler.

A tool refused builds in which two modules share a source folder. When it accepted them, a search still read the
uses of one module only and reported a complete answer. The test of the acceptance passed.

## When One Rule Fails Twice

One more example proves only the reported input. When a second defect appears in the same rule, add a property
over all cases before the next repair, and keep each reported input as a case. Keep known failures in a baseline list
that can only shrink.

Four successive repairs of one rule each closed the reported input, and each introduced a new failing input in that rule.
The sequence ended when the proof became a property: a conversion returns every input file with equal bytes,
or rejects with a declared code.

## Derive Generated Input From The Definition

A generator that is weaker than the definition hides defects in the cases that it cannot produce. Derive generated
input from the definition under test, such as the productions of a grammar. Fail the test when a production has no
generated instance.

A handwritten matcher agreed with a reference engine on generated patterns and a conformance table while it read one
class member wrongly. The generator could not produce that member. A generator derived from the grammar's own
productions exposed differences in the same code.

Give the comparison the same input that the product gets, through the product's own entry function. A harness that
cuts or cleans the input in its own way compares a different question.

A reader of one key in a document header agreed with a reference parser on 600,000 generated headers. The harness cut
the header with its own rule and compared only the first document. Three forms that the product's own cut passes to
the reader still read wrongly, and a review by reading found them.

## Keep Refactoring Cheap

Avoid assertions about private method names, helper decomposition, incidental
logging text, or internal call order. Keep tests green when implementation
structure changes but the promised behavior does not.

Call counts and ordering are useful when they *are* the boundary contract,
such as exactly-once effect dispatch or workspace serialization. Filesystem or
database inspection is appropriate when persistence is the promised observable
result. Prefer round trips through the consumer API when it owns that contract.

Use real collaborators and test-local state. Pass fixed inputs to pure decisions.
Use separate integration tests with real resources for filesystem, network, process, database, and host behavior.
Do not substitute mocks, spies, or scripted stubs for that evidence. A stand-in that the test controls is permitted for a
state that the real resource does not give on request.
Read [real components](real-components.md) for the permitted stand-ins, isolation, and lifecycle rules.

## Avoid Tests That Add Maintenance Without Evidence

Do not add a string-presence assertion for every instruction edit or a test
that simply repeats the implementation. Existing parsers, schema validators,
link checks, and formatting checks often suffice for low-impact edits. Agent
workflow behavior needs observed task execution and independent evaluation;
matching guidance text or replaying a golden fixture proves a narrower claim.
