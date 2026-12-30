# Let The Program Remember

## Standard

When later behavior requires a fact, encode it in the representation that
behavior accepts. A parser establishes a stronger value; a consumer requires
that value. The parser cannot be omitted while leaving the consumer type-correct.
The representation must preserve the fact through transformations and transitions.

This reduces the space of incorrect programs that remain mechanically acceptable.
The compiler retains established obligations across edits, callers, and sessions.
Reasoning then concerns the unmet requirement, rather than reconstructing a fact
from a previous guard, naming convention, comment, or remembered call order.

## Check the proof at the consumer

Use `type-driven-design` to choose the shape of a value or operation.
Then trace the successful result through each call. Ask whether two
values can share the same type while only one satisfies the consumer's
precondition. Try constructing the other value through the public API.

For a non-empty collection, inspect whether the first element is available
directly. For a permission, check which resource and action it covers. For
a protocol transition, try supplying the wrong source state. Inspect any
copy, mutable alias, or round trip through storage that could break the
invariant after construction.

Keep a fact local when no later operation depends on it. When it crosses
a boundary, make that consumer require the value that carries the fact.

## Proof Has A Scope

Compiler rejection establishes the encoded type obligation. It does not establish
the correctness of a parser body, a remote service, or mutable external state.
Schema rejection establishes the declared payload constraints, not agreement
with an external service or correctness of generated types. Explicit shell
control flow can prevent a later stage after failure; it supplies no static
type proof. Use focused evidence for each remaining obligation.

During review, trace the established fact to the consumer that requires it.
Identify where the representation stops carrying that fact. A textual pattern
alone cannot establish a defect; unresolved value flow or consumer requirements
are missing evidence. An incomplete review cannot establish absence of proof loss.

An authorization or resource witness is scoped to what it actually establishes:
principal, action, resource identity, version, and lifetime as applicable. Ordinary
typestate does not make values linear or prove a capability is used once.
Filesystem names do not prove immutable bytes. Effects must establish new facts
at the boundary where they are needed and retain the outcomes.

## Review A Ratchet

Name the fact, its construction boundary, its consumer contract, and the misuse
the new representation excludes. Check transformation and construction escape
paths. A successful change removes the invalid composition, rather than moving
the same guard or adding a test around unchanged primitive ambiguity.

Use the API example, or the proof example of the language skill, for the smallest
representative proof.
Choose production checks from the consuming repository. Do not run every bundled
example for an unrelated edit or turn sample checks into a universal ceremony.

Alexis King's [Parse, don't validate](https://lexi-lambda.github.io/blog/2019/11/05/parse-don-t-validate/)
explains retaining established facts in types. [Names are not type safety](https://lexi-lambda.github.io/blog/2020/11/01/names-are-not-type-safety/)
distinguishes constructive representations from named wrappers.
