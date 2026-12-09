# Function Ownership And Composition

Use this reference when selecting a Kotlin function owner or designing a
higher-order public API.

## Ownership Decision

Choose the smallest accurate semantic owner:

| Meaning | Prefer |
| --- | --- |
| Behavior intrinsic to a project-owned type | Member |
| Stateless operation spanning peers with no single owner | Top-level function |
| Construction, parsing, or refinement | Factory on the target type or a named top-level parser |
| Retained policy, state, I/O, clock, locale, randomness, or dependency | Focused capability or collaborator |
| Operation valid for every receiver value with clearer receiver syntax | Narrow extension |

Do not move a correct private member merely because it does not read instance
state. Ownership is semantic, not a data-flow heuristic.

For extensions on primitives, collections, `Flow`, framework types, or
third-party types, require all of the following:

- private or internal cohesive scope;
- validity for every receiver value;
- no hidden policy, effect, or dependency;
- materially clearer receiver syntax;
- no better project-owned owner.

If any condition fails, use a member, named top-level function, parser, or
capability instead. Preserve or deprecate existing public entry points unless a
breaking change is explicitly in scope.

## Kotlin outcome transforms

Use `type-driven-design` for callback ownership, sequencing, and failure
composition. In Kotlin, use an exhaustive `when` expression over the sealed
outcome to implement a fold. Require a typed function parameter for every
case. Omit default lambdas so a new case forces callers to choose a handler.

For a success transform, return each failure subtype unchanged. Check that
type inference keeps the declared sealed result instead of widening it to
`Any`. Inspect inline lambdas for non-local returns and hidden effects.
When an operation suspends, preserve cancellation and the caller's scope.
