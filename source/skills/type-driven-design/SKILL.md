---
name: type-driven-design
description: "Use before designing, writing, fixing, refactoring, or reviewing code in any language, including features and tests. Remove avoidable runtime checks and repeated conditionals with types and exhaustive functions. Skip literal searches, simple explanations, and prose-only edits."
---

# Type-Driven Design

Start at the operation that could fail. Write a legal call and the closest
illegal one. Work backward through its inputs to the owners that establish
each fact. Keep reviews read-only.

## Eliminate checks first

Challenge every guard, assertion, conditional, and pattern match on the path.
Ask what would make the operation defined for every possible input.

- **Already known?** Give the function a stronger input or move it onto the
  state that supports it. Delete the check once the type excludes the bad call.
- **Several legal alternatives?** Make the decision once in a pure, total
  function over a closed type. Require the compiler to check every case.
  An `if` testing one variant silently groups future cases with the rest.
  Wildcards, broad patterns, and defaults can hide the same gap. For a fold,
  require one typed handler per leaf with no default callbacks. Show the
  dispatcher and how each caller supplies its own decisions. Preserve shared
  behavior by passing the same action explicitly for each applicable leaf.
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
2. **Describe legal states.** Use a sum for alternatives and a product for
   independent facts. If two operations can both fail, show the value that
   preserves both failures. Make a transition accept its legal source and
   return its destination. For lifetimes, permissions, or call order, read
   [states and capabilities](references/state-and-capability-modeling.md).
3. **Write the signature.** Specify what the caller must supply and every
   possible result, including empty, absent, and failed outcomes. Keep decisions
   pure over immutable values. If behavior must be inspected or rebound,
   represent it as typed data. Show what a builder produces and what the
   consumer runs. For callbacks, effects, or traversal, read
   [API boundaries](references/api-boundaries.md).
4. **Locate the edges.** Parse raw input once into owned values. Keep unchecked
   construction and raw storage private. Convert library failures at the same
   edge and encode output in the adapter. For transport, storage, or generated
   interfaces, read [module boundaries](references/module-boundaries.md).
5. **Follow each result.** Check that each producer can return only its own
   outcomes. Pass the success value to the next step through a typed binding.
   A parse result cannot stand in for its payload. For parsing open input,
   mapping cases, or translating errors, read [closed outcomes](references/closed-outcomes.md).

When consumers depend on earlier checks, use `semantic-ratchet` to trace
the fact and close bypasses. Use language skills for local mechanisms.
Reuse contracts that already enforce the invariant.

## Prove the downstream failure is unreachable

First construct a legal input from scratch and use it from the caller's
module. A function that accepts a value nobody can create proves too little.
Check that each intended success and failure has a real producer.

Trace every path to the operation. Include values passed *out* to callbacks
and implementations supplied by callers. Can the fact be lost, forged,
leaked, or invalidated?
If a counterexample still type-checks, fix the first gap and repeat. Stop
when the contract excludes it or name the exact assumption still required.

- Compile valid callers under the project's strict settings. For a disputed
  guarantee, try the closest misuse or add a variant temporarily. Check
  the diagnostic at the intended site. A broken build alone proves nothing.
- For a graph proof, identify all entry points, edges, and the protected
  operation. Show where every path establishes the fact and why every
  remaining edge preserves it, including cycles and alternate entry points.
  An incomplete graph leaves the claim open.
- Skip unit tests that repeat a static guarantee. Test remaining behavior
  such as parser correctness, effect ordering, or decisions among legal values.

For a proposal, show the enforcing signature, data flow and caller. Identify
the impossible call and why. Separate this reasoning from checks actually run.
