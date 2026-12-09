---
name: type-driven-design
description: "Use before designing, writing, fixing, refactoring, or reviewing code in any language, including features and tests. Remove avoidable runtime checks and repeated conditionals with types and exhaustive functions. Skip literal searches, simple explanations, and prose-only edits."
---

# Type-Driven Design

Sketch a valid call and the nearest misuse before writing the body. Inspect
existing declarations, callers, and tests. Keep reviews read-only.

## Eliminate checks first

Challenge every guard, assertion, conditional, and pattern match on the path.
Ask what would make the operation defined for every possible input.

- **Already known?** Give the function a stronger input or move it onto the
  state that supports it. Delete the check once the type excludes the bad call.
- **Several legal alternatives?** Make the decision once in a pure, total
  function over a closed type. Require the compiler to check every case.
  An `if` testing one variant silently groups future cases with the rest.
  Wildcards, broad patterns, and defaults can hide the same gap. For a fold,
  require one typed handler per case with no default callbacks.
- **New information?** Parse untrusted input or observe changing state at its
  boundary. Return the result as data and carry it forward.

When a branch remains or a check appears in several callers, read
[total functions](references/total-functions.md). Try adding a variant.
An incomplete decision should fail to compile.

## Design the contract

1. **Name the values.** Reuse one owned type for one meaning and invariant
   across callers. Give different meanings distinct types even when every
   input is valid. If swapping two arguments would be a bug, make the swap
   fail. For identity, normalization, or constrained collections, read
   [domain values](references/domain-values.md).
2. **Describe legal states.** Group data that must coexist. Give each alternative
   only its own data and operations. Make a transition accept its legal source
   and return its destination. For lifetimes, permissions, or call order, read
   [states and capabilities](references/state-and-capability-modeling.md).
3. **Write the signature.** Specify what the caller must supply and every
   possible result, including empty, absent, and failed outcomes. Keep decisions
   pure over immutable values. For function placement, callbacks, effects, or
   traversal, read [API boundaries](references/api-boundaries.md).
4. **Locate the edges.** Parse raw input once into owned values. Keep unchecked
   construction and raw storage private. Convert library failures at the same
   edge and encode output in the adapter. For transport, storage, or generated
   interfaces, read [module boundaries](references/module-boundaries.md).
5. **Follow each result.** Compose fallible operations without losing failure
   cases or their data. Handle each alternative by name. For parsing open input,
   mapping cases, or translating errors, read [closed outcomes](references/closed-outcomes.md).

When consumers depend on earlier checks, use `semantic-ratchet` to trace
the fact and close bypasses. Use language skills for local mechanisms.
Reuse contracts that already enforce the invariant.

## Check the result

For implementation, change the smallest complete path. Check the legal call and the misuse
with the compiler, type checker, schema, or focused runtime test.
Check parser behavior and external effects separately. With dynamic types,
state exactly which calls the tested boundary protects.

For design or review, show the signature, the relevant caller, and the
proposed check. Distinguish a reachable error from a policy violation or
an unresolved question. Report checks run, remaining gaps, and related
violations outside the changed path without expanding the edit.
