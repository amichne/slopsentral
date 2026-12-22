---
name: kotlin-review
description: Use for read-only Kotlin review of invariants, branches, expression flow, coroutine and Flow lifecycles, isolated tests, and typed failures.
---

# Kotlin Review

Use `type-driven-design` for the shared review procedure. Check what the
Kotlin compiler enforces for the changed declarations and their callers.

## Operating Contract

- Review the changed code and the smallest call paths needed to establish
  behavior. Read repository instructions first and check the configured Kotlin
  language version before relying on version-specific syntax.
- Check that platform nulls, transport records, and external strings stop at
  the boundary module. For core absence, require a named sealed case with
  non-null contents. For expected failures, check exhaustive handling of
  operation-specific sealed outcomes and cancellation at suspending boundaries.
- Prefer a Kotlin value class, enum, sealed hierarchy, or restricted constructor
  that prevents the named misuse. Confirm the generated API and Java callers
  respect the intended visibility.
- Report only findings with a reachable impact and a proportionate fix. Do not
  modify the code unless the user also asks for fixes.
- When the change reaches expression flow, scope functions, coroutines, Flow,
  or unit-test isolation, read the Design Rules in `kotlin-design-practices`
  and review against them. That skill owns those rules; report a violation as a
  finding with the rule it breaks.

## Workflow

1. **Scope the change.** Inspect the diff or requested files, their public
   contracts, direct callers, relevant tests, and owning package or module. Name
   any generated or external boundary that limits the review.

2. **Trace established facts.** Use `semantic-ratchet` when a caller depends on
   a prior check. Follow the value through Kotlin smart casts, conversions,
   inline functions, and interop. Identify any path that loses the fact.

3. **Inspect the domain shape.** Check the group's single boundary owner, inferred/nested nullable types,
   public primitive factories/accessors, and closed failures. Distinguish native
   compiler barriers from semantic policy gates; verify the latter actually run
   for new modules and source sets. A naming convention is not enforcement.

4. **Audit branches as behavior.** Check whether a stronger parameter could
   remove the test. For a finite choice, try adding a sibling case. Identify
   any `if`, subjectless `when`, or broad pattern that would silently accept it.
   Require an exhaustive subject `when` without a catch-all. Parse unknown
   external input at the boundary. A guarded subtype branch must retain an
   unguarded branch for the rest of that subtype. Branch rewrites must preserve
   smart casts, exception behavior, `use` and `finally` cleanup, and transaction
   boundaries without `!!`, unchecked casts, or mutable staging.

5. **Establish evidence.** Support each finding with a type signature, reachable
   call path, branch case, test, compiler diagnostic, or focused executable
   check. Prefer a fix that makes the old misuse stop compiling or makes every
   outcome require exhaustive handling. For review-only work, do not run broad
   validation without a concrete need. When a finding depends on callers outside
   the diff and Kast is available, run `kast affected --base REV`. Its list is all
   of the uses only when the answer is complete. Otherwise report "at least these".

6. **Synthesize by root cause.** Merge symptoms when one invariant owner,
   parser, sealed outcome, state-specific type, or branch correction resolves
   them. Order findings by impact; do not invent findings to fill a category.

## Finding Standard

Lead with findings. Each finding includes:

- severity and `file:line`;
- the reachable behavior or contract at risk;
- the established fact that is lost, or the branch case whose behavior changes;
- concrete source evidence and confidence;
- the smallest Kotlin-shaped correction; and
- the compiler check or focused test that would prove the correction.

Use `P0` for reachable catastrophic loss or authority bypass, `P1` for a
demonstrated correctness or public-contract defect, and `P2` for a concrete
maintainability or verification gap. Omit preference-only style notes.

If no finding is justified, say so directly. Report the files and behavior
reviewed, evidence used, and residual uncertainty such as uninspected generated
code, missing call sites, unsupported language-version assumptions, or tests not
run.

## Completion Criteria

- Every finding names a reachable misuse or behavior change, not merely a weak
  representation in isolation.
- Recommended fixes preserve established facts and existing effects while
  reducing representable invalid states.
- Closed branches remain exhaustive, open inputs retain an explicit fallback,
  and guarded cases retain their remainder.
- Evidence strength is stated accurately; review judgment is not presented as
  compiler proof.
