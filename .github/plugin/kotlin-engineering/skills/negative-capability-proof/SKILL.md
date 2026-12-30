---
name: "negative-capability-proof"
description: "Use for a scoped Kotlin API change that must show a currently reachable illegal operation or state and then make that misuse unrepresentable."
---

# Negative Capability Proof

Prove one reduction in the Kotlin API's reachable state space. Apply
`kotlin-design-practices` for general design and `tdd` for the executable loop.
When `tdd` is not installed, the Baseline, RED, GREEN section below is the
complete loop.
Select this skill for natural-language requests that remove a reachable misuse through Kotlin types.
Ordinary review or a Gradle failure alone does not meet that trigger.

## Contract

- Stay inside the requested module, package, feature, or file set.
- Select one invariant unless the user asks for more.
- Preserve valid behavior while moving enforcement from runtime checks,
  convention, documentation, or caller discipline into Kotlin types.
- Prefer constrained constructors, sealed variants, capability-specific
  interfaces, restricted visibility, and typed state transitions.
- Do not introduce generic machinery larger than the invariant.
- Use the API and the real consumer build as the first proof. Keep a separate
  compiler fixture when it protects a restriction the build could otherwise
  lose silently, such as widened visibility. Skip redundant runtime tests.

## Find The Misuse

Inspect the existing API, construction paths, callers, and owning checks first.
If they already exclude the proposed misuse, report the characterization and
do not invent a new type change. If reachability is unresolved, identify the
missing source or executable evidence before choosing a refactor.

Within the requested scope, look for Boolean modes, mutually exclusive nullable
fields, unrestricted constructors, runtime capability checks, illegal lifecycle
transitions, or operations exposed to implementations that cannot support them.

State:

- the invariant;
- the currently reachable misuse and runtime enforcement;
- the smaller target API surface;
- the callers and valid behavior that must remain.

## Baseline, RED, GREEN

Distinguish characterization from TDD:

- **BASELINE** demonstrates that the misuse currently compiles, constructs, or
  reaches a runtime guard. It may pass; do not call it RED.
- **RED** is the desired invariant check failing because the misuse remains
  reachable.
- **GREEN** is the same check specification passing after the type-level change.

Compile the legal caller in its actual module. Try the same forbidden call
before and after narrowing the contract. The compiler should reject it at
the intended site for the intended reason. If the build already enforces the
obligation, use its diagnostic directly. A unit test need not invoke the
compiler or recreate an impossible state. For a missing toolchain, report
the unverified claim and the available declaration evidence.

Do not use a different `red.sh` and `green.sh`, invert exit codes in wrappers, or
edit the assertion between RED and GREEN. Those protocols prevent direct
comparison and let the model manufacture evidence.

## Refactor

When the baseline establishes a reachable misuse, reuse or extend its existing
invariant owner. Choose the smallest type move that removes that misuse:

- replace primitive tags or mutually exclusive fields with a sealed variant;
- split mixed-capability APIs so only capable values expose the operation;
- restrict construction and return a refined type or closed failure;
- encode lifecycle transitions in receiver and return types;
- keep raw parsing and rejection at the outer boundary.

Search all affected callers semantically when identity is ambiguous. Valid
callers must consume the refined value rather than unpacking it back into
primitives.

For a compiled example with one legal consumer and four rejected ones, read the
[Kotlin proof](references/kotlin-proof-example.md).

## Verification And Handoff

Run the focused invariant check, then the owning module and direct consumers
when the public API changed. Widen further only when the contract crosses a
generated, packaging, or installed-artifact boundary.

Report the before/after reachable state, exact RED and GREEN command and signal,
public migration impact, and any remaining escape hatch. The proof is complete
only when the original misuse is absent and valid behavior remains green.
