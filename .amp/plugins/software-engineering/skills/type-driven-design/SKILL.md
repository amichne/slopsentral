---
name: type-driven-design
description: "Use before designing, writing, fixing, refactoring, or reviewing code in any language, including features and tests. Remove avoidable runtime checks and repeated conditionals with types and exhaustive functions. Skip literal searches, simple explanations, and prose-only edits."
---

# Type-Driven Design

Start at the operation that could fail. Write a legal call and the closest
illegal one. Work backward to the owner of each required fact. Keep reviews
read-only.

Apply the full rules in [principles](references/principles.md). The
always-on instruction gives only their summary.

## Eliminate checks first

Challenge every guard, assertion, conditional, and pattern match.

- **Already known?** Strengthen the input or move the operation onto the
  state that supports it. Give the consumer direct access to the evidence,
  such as a required head. Remove the redundant check.
- **Several legal alternatives?** Decide once with a pure, compiler-checked
  exhaustive function. An `if` testing one variant silently groups future
  cases with the rest. Wildcards, broad patterns and defaults can too.
  For a fold, require one typed handler per leaf. Show the dispatcher and
  each caller's choices, even when two leaves share an action.
- **New information?** Parse untrusted input or observe changing state at its
  boundary. Carry the result forward as data.

For remaining branches or repeated decisions, read
[total functions](references/total-functions.md).

## Design the contract

Reuse existing guarantees. Follow the relevant references.

- [Domain values](references/domain-values.md). Give each meaning one owned
  type. Make accidental swaps fail even when every raw value is valid.
- [States and capabilities](references/state-and-capability-modeling.md).
  Encode alternatives as sums and independent facts as products. Show how
  simultaneous failures coexist. Restrict transitions to legal sources.
- [API boundaries](references/api-boundaries.md). For behavior requiring
  inspection or rebinding, show the typed data a builder produces and what
  the consumer interprets. Bind once per owner. Keep handles private.
- [Module boundaries](references/module-boundaries.md). Parse raw values and
  translate library failures once. Hide storage and unchecked construction.
- [Closed outcomes](references/closed-outcomes.md). Restrict each producer
  to its own outcomes, including absence and failure. Pass the success
  payload to the next step through a typed binding.

## Prove the failure is unreachable

Construct a legal input from scratch in the caller's module. Check that
every intended result has a real producer. Use `semantic-ratchet` to trace
established facts. Include recovery, copying, values passed to callbacks
and implementations supplied by callers.

- Compile valid callers under strict settings. Try the closest misuse or
  temporarily add a variant. Require the intended diagnostic at each
  affected decision. Use language skills for local mechanisms.
- For a graph proof, show where every entry establishes the invariant and
  why every edge preserves it. Cover all inputs at joins and prove one
  arbitrary traversal of each cycle. An incomplete graph leaves the claim open.

If a counterexample still type-checks, fix the first gap and repeat until
the contract excludes it or you can name the exact remaining assumption.
Skip unit tests that restate a static guarantee. Test remaining behavior
such as parsing, effect order and decisions among legal inputs.

For proposals, show the signature, data flow, caller and excluded misuse.
Distinguish reasoning from checks actually run.
