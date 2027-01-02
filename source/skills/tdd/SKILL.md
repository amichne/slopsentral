---
name: tdd
description: Use when proving behavior changes, validating an existing live integration, comparing runtime performance, auditing executable proof, planning a validation goal, or delegating independent checks, including empty test selections, runner failures, and RED/GREEN claims. Characterize refactors with existing checks; prose and formatting changes use their normal validators.
---

# Executable-Check TDD

Choose the smallest executable oracle for the changed claim: a test, compiler,
type checker, schema validator, linter, or repository command. Read the nearest
repository instructions and inspect the current owner, callers, and existing
checks first. An inherited plan describes a hypothesis, not a missing feature.

Separate static obligations from behavior before choosing a test. When the
compiler, strict checker, or a complete graph already rules out the misuse,
use that evidence directly. Skip unit tests that restate the guarantee.
Use `type-driven-design` when a reachable invalid call can be excluded by
changing the contract. Test any remaining decisions among legal values.

## Workflow

1. State the acceptance behavior and inspect whether the current code already
   satisfies it. Choose reuse, characterization, a behavior change, or a bounded
   investigation. Name the invariant, the cheapest existing entry point that
   exercises it, and the closest input that must fail. For a calculation or
   comparison, also name a condition that must not change the result and the
   largest supported input. Use a value assertion
   for a pure decision. Use a real process, protocol, or installed artifact
   when its behavior determines the result. Before you add a harness, name
   the proof that the existing entry points cannot supply.
   Do not create a duplicate implementation or manufacture RED when the existing
   invariant is proved. A validation-only request skips implementation.
2. Specify the working directory, exact command, fixtures, meaningful
   environment, assertion source, expected failure, and passing criterion.
   Check tooling readiness separately.
   When a test already fails locally, read
   [tests that already fail](references/executable-check-contract.md#tests-that-already-fail)
   before the change.
3. Select the proof path from the current behavior.
   When the requirement already holds, run its existing check and report reuse.
   For a behavior-preserving refactor, establish passing characterization.
   For a behavior change, add or tighten the focused check and run it before
   implementation. Qualify it as [RED or GREEN](#record-red-and-green) from evidence.
   If the cause is unresolved, investigate before implementing.
4. When an implementation change is required and authorized, build the smallest
   real path that satisfies the claim. Keep effects explicit and preserve
   refined domain values and finite expected failures. Validation-only work
   continues with the existing implementation.
   Do not refactor while red or add behavior outside the acceptance boundary.
5. After an implementation change, run the same check specification with the RED
   record. Refactor while green and rerun the affected check after meaningful changes.
6. Run the checks that the repository needs. Name the consumer or behavior
   that each optional wider check exercises.
   Repeat or broaden only for changed inputs, failures, or a named unresolved
   concern. Do not add implementation-mirroring tests for reversible prose or
   formatting changes.
7. Report the exact checks, observed outcomes, changed invariant, and limits.
   Keep evidence in native reports and the handoff; ordinary work needs no new
   task filesystem. Commit or push only when the requested end state or
   applicable repository policy authorizes publication. Do not request again
   for authority already supplied. A local TDD loop does not require a remote.

Remaining required work prevents completion.

## Record RED and GREEN

When the runner can write JUnit XML, take each RED or GREEN claim from this command.
Do not read it from console text. `<skill-dir>` is this skill's installed directory.

```bash
<skill-dir>/scripts/check_record.py run --spec check.json --record red.json --expect red
<skill-dir>/scripts/check_record.py run --spec check.json --record green.json --expect green --red red.json
```

[The check contract](references/executable-check-contract.md) shows the specification file.
Exit 0 means that the outcome is the expected one. Exit 1 means another outcome.
Exit 2 means that an input is unusable.

| Outcome | Meaning | Next action |
| --- | --- | --- |
| `RED` | The declared test failed with the declared kind and message. | Implement the smallest change. |
| `GREEN` | The same check gave `RED` before. It passes now, and no other test failed. | Refactor or widen the checks. |
| `INVALID` | The run proves neither. `reason` names the cause. | Repair that cause, then run again. |
| `EMPTY_SELECTION` | The run ended without the declared test. | Correct the test identity or the selection. |
| `UNUSABLE_INPUT` | An argument, the specification, or a file is unusable. | Correct the named `subject`. |

You still decide whether the check covers the requested behavior. The script proves only
that the declared test failed with the declared message and then passed with the same
declared assertion sources. A record is evidence from an honest runner. It is not
tamper-proof.

For a compiler, linter, or other check without JUnit XML, apply the check contract yourself.

## Language Pages

This skill says what to prove. A language page says how: the command, the test identity
in the report, the compiler as a check, and isolation. Read only the page for the
language of the check, before you write the check specification:

- [Kotlin and Gradle](references/language-kotlin.md)
- [Python](references/language-python.md)
- [JavaScript and TypeScript](references/language-javascript.md)

For another language, use the core and the repository's own test command.

## Reference Routing

- Read [real-interface-proof.md](references/real-interface-proof.md) when asked
  to smoke-test a live integration or verify an installed or running change.
  Passing tests are supporting checks, not a substitute for that interface.
  Also read it before you write or review a rule about what an agent host loads
  or runs, or test a hook, plugin, or agent on a host.
- Read [runtime-performance.md](references/runtime-performance.md) when the
  acceptance claim concerns runtime latency, throughput, or reduced semantic work.
  Use `gradle-performance-engineering` for build performance and `intellij-platform-testing`
  for live IDE capture when installed; otherwise apply this reference and state
  the missing specialty. This reference qualifies comparison proof.

- Read [codebase-preflight.md](references/codebase-preflight.md) when deciding
  whether a proposed implementation is needed.
- Read [executable-check-contract.md](references/executable-check-contract.md)
  when selecting a non-test oracle or qualifying RED/GREEN evidence.
- Read [isolation.md](references/isolation.md) when checks mutate state, call a
  service, or evaluate an agent in a disposable workspace.
- Read [failure-sweep.md](references/failure-sweep.md) when a program reads or
  changes files, starts processes, or uses the network. It makes each effect
  fail before a reviewer or a user meets that failure.
- Read [tracer-bullets.md](references/tracer-bullets.md) for an uncertain boundary;
  distinguish a retained real path from a disposable feasibility spike.
- Read [tests.md](references/tests.md) for behavior tests, conditions that must
  not matter, injected failures, tests at a declared limit, a second defect in
  one rule, and generated input, and
  [real components](references/real-components.md) for test-local state and external effects.
- Read [interface-design.md](references/interface-design.md) or
  [deep-modules.md](references/deep-modules.md) when test friction exposes a seam.
- Read [refactoring.md](references/refactoring.md) only after passing proof.
- Read [handoff.md](references/handoff.md) for interrupted or sustained work.

## Completion Criteria

The current-codebase decision is supported by source and consumer evidence.
The focused oracle and necessary repository gates passed.
Publication matches the requested scope.
The handoff distinguishes reuse, characterization, and measured RED/GREEN.
A narrow result supports only the mechanism that its oracle exercises.

## Optional procedures

For a validation plan or explicit goal request, read [planning and scope](references/planning-and-scope.md).
Planning alone grants no execution authority.
For independent work across agents, read [delegation](references/delegation.md).
