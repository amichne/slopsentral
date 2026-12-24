# Engineering practice

Software Engineering owns the shared design and delivery practice.
Engineering Excellence is a retired plugin name. Use `software-engineering@slopsentral` for its current procedures.
The [migration map](../source/MIGRATION.md) preserves the ownership change.

The practice connects an implementation, its executable evidence, and its source-backed explanation.
Each supports a different reader question. Keep their claims and evidence consistent throughout a change.

## Select The Plugin

Start with Software Engineering for invariant design, tests, Python automation, Git, PRs, and CI.
Add the language or platform specialty for the implementation in scope.
Use Repository Knowledge for substantial knowledge or documentation work.
The [installation catalog](../source/INSTALLATION.md) lists current names and composition.

The Software Engineering context hook supplies agent conduct and type-driven design principles.
The [Type-Driven Design skill](../source/skills/type-driven-design/SKILL.md) applies those principles when you design, change, or review code in any language.

## Use The Standard

Before a substantial change, name the consumer, observable result, invariant, scope, and non-goals.
Start with the implementation that owns the requested behavior.
Trace one real path when behavior crosses components.
Choose reuse, extension, a new owner, or investigation from that evidence.

Use [Directory Design](../source/skills/directory-design/SKILL.md) when several distinctions describe the same files.
Compare the branches a reader must visit for the same tasks under each proposed order.

Start by looking for runtime checks the input type could remove.
For example, a label printer that accepts only shipments with a destination can use that destination directly.
Trace every entry, including recovery and retries. A retry that forwards the same immutable shipment preserves the destination.
A loader that rebuilds shipments from storage must establish it again.
Once every route into the printer requires a destination, a unit test for printing without one has no legal input.
Test how the loader handles a missing destination.

When several alternatives remain, give one pure function the decision.
For independent policies, require one handler per leaf from each caller.
Try adding a case temporarily. After you extend the dispatcher, the compiler should still flag each caller that owes a decision.
The [Kotlin examples](../source/concepts/type-safety/core.md#reference-map) also show how to bind inspectable rules and preserve two independent failures.

Use [Semantic Ratchet](../source/skills/semantic-ratchet/SKILL.md) when later consumers need facts that an earlier operation establishes.
Parse input once into constrained values or closed failures.
Make consumer contracts accept those values. Keep unchecked construction under the invariant owner.

Use [Structural Prevention](../source/skills/structural-prevention/SKILL.md) when a class of defect keeps returning.
Give each serialized shape one author and generate the other copies.
Make the build reject the wrong form, and prove this with a deliberate break.

Give sequencing, cancellation, state transitions, and completion one coordinator when they belong to one operation.
Keep domain decisions deterministic. Pass effect results through explicit adapters.
Preserve expected failure identities and unknown failures.

## Keep the explanation with the software

Use the existing documentation owner for the system explanation.
In this repository, the guides in `docs/` and `guidance/` hold those explanations, and the [claim ledger](documentation.md) checks their facts against source.
A second wiki or copied explanation adds a competing owner.
Operational commands stay in their authored guides and link to the system concepts.

Explain the owner, entry point, flow, legal state, failures, and recovery that a reader needs.
Link material claims to source evidence and related concepts.
Prefer a specific interface or behavior over a directory inventory.
Distinguish current behavior, accepted decisions, proposals, and unresolved questions.

After a source change, examine the affected source links and freshness result.
Recheck the claim against current source before the page becomes current.
If the explanation remains accurate, confirm that review without an unnecessary prose change.
A resolving link or recent timestamp cannot establish factual freshness.
The [documentation practice](documentation.md) defines claims, links, stale evidence, and completion.

An ordinary code change needs proportionate review of affected knowledge.
It does not authorize an unrelated documentation expansion, model evaluation, or publication.

## Inspect The Evidence

Use [TDD](../source/skills/tdd/SKILL.md) for a faithful executable oracle and its nearest negative case.
A behavior-change assertion must fail for the missing behavior before implementation.
Unavailable tools, invalid fixtures, timeouts, and empty selections do not establish that failure.
Start reuse and behavior-preserving refactors from passing characterization.

Compiler rejection supports encoded type constraints. Schema rejection supports external record constraints.
Runtime evidence supports effects, concurrency, persistence, and live host claims.
A static result cannot replace evidence from the mechanism in the claim.

Documentation gates establish structure, source linkage, and freshness within their declared scope.
The prose assessment measures its fixed policy and glossary.
Neither result proves comprehension or complete semantic accuracy.
Independent source review remains necessary.

Report the result, changed owners, exact outcomes, and material gaps.
Use **passed**, **failed**, **skipped**, or **not run** for each executed or omitted gate.
Keep historical model results separate from current local, CI, native, and live evidence.
The [eval guide](skill-evals.md) defines those evidence limits.
