# Kotlin Engineering

Use Kotlin types to retain domain proofs: value classes or constrained
constructors for meaningful scalars, sealed hierarchies for finite alternatives,
and exhaustive `when` expressions without catch-all branches for closed domains.
Parse external values once and pass refined values inward.

For every Kotlin production change, read `kotlin-design-practices` before editing;
for Gradle scripts, catalogs, plugins, generators, or module edges, read
its build-logic contract. That skill owns the detailed rules for nullability,
expression flow, scope functions, coroutines and Flow, test isolation, and
build policy. Keep `kotlin-gradle-validation` explicit-only; necessary
repository-native Gradle commands do not require that skill. Apply these rules
to each changed owner, not only when the task explicitly requests type safety.

Declare module groups in build settings and designate exactly one primitive
boundary module per group. It owns raw ingress/egress and constrained value
construction; other modules consume domain types. Local arithmetic and private
value-class storage are not primitive domain contracts. Keep raw accessors
hidden from consumers. Wire dependency and resolved-type checks through the
repository's BuildLogic convention plugin; a plugin name is not enforcement.

Keep core code non-null and confine platform nullability to the boundary.
Expected failures are closed domain outcomes, not `Result<T>` with an open
`Throwable` channel, null, or exceptions. Preserve cancellation and defects.
Keep pure decisions separate from Gradle, filesystem, network, IDE, clock, and
process effects.

Run the narrowest relevant Gradle or Kotlin check first, then the
repository-required validation. A clean build does not prove no-change reuse or
correct source/ABI invalidation. For existing violations, migrate the smallest
complete caller path; do not silently widen the task into a repository rewrite.
Name any remaining violation, compatibility exception, or missing checker.
Never claim compiler enforcement from policy prose, a skill read, a regex scan,
or a passing ordinary build.
