---
name: kotlin-design-practices
description: "Use for production Kotlin changes and Gradle build authoring: value classes, boundary modules, nullability, sealed errors, APIs, expression flow, coroutines, isolated tests, catalogs, convention plugins, and incremental module graphs."
---

# Kotlin Design Practices

Use `type-driven-design` for the shared design procedure. Apply Kotlin
visibility, nullability, and exhaustiveness rules to the resulting contracts.

## Workflow

1. Inspect repository instructions, the Kotlin language version, declarations,
   callers, and existing tests. Name the invariant and the nearest invalid case.
   Identify the module group and its single primitive boundary owner. Read
   [boundary enforcement](references/boundary-enforcement.md) when changing
   construction, raw extraction, nullability, or module edges.
2. Resolve uncertain symbol identity or caller coverage with available semantic tools.
   Do not claim complete caller coverage from an ambiguous text search.
   To list callers with the compiler, mark the declaration `@Deprecated("find callers", level = DeprecationLevel.ERROR)`,
   compile without caches, then remove the mark. Main-source errors stop the test compile, so correct
   those calls first and compile the tests. The default level gives no warning below
   `@Suppress("DEPRECATION")`, so an empty result can hide calls.
3. Use Kotlin types to eliminate repeated predicates and impossible branches.
   For a remaining finite choice, use an exhaustive subject `when` expression
   with no `else`. Preserve smart casts, predicate order, effects, and cleanup.
4. For authorized implementation, use one focused behavior test or compiler
   rejection as the acceptance proof. Run it before the production change.
   Keep the command, fixtures, directory, and meaningful environment stable through RED and GREEN.
   Infrastructure failures do not establish RED.
   Start behavior-preserving changes from a passed characterization test.
5. Expand evidence only across affected owners and direct consumers.
   Compile each affected source set. Run focused tests for changed interop, serialization, branches, and legal transitions.
6. After you change Kotlin source, run [the syntax lint](#syntax-lint) on the change.
7. Report exact commands, outcomes, changed contracts, and evidence limits.
   Use `kotlin-review` for read-only review. Read `kotlin-gradle-validation` only when the user explicitly selects that skill.
   Its explicit-only policy does not prevent necessary repository-native compiler or Gradle commands.

## Design Rules

- Use value classes with private construction for constrained scalars.
  Use sealed variants for finite states and case-specific failures.
- For behavior bound to an owner, hide the implementation class and keep
  its constructor callable by the owner. For example, declare a public
  `sealed interface Operation`, then put `private inner class Bound : Operation`
  and `fun bind(): Operation = Bound()` inside the owner. The inner class can
  use the owner's private state directly. An enclosing class cannot call a
  nested class's private constructor or its companion's private factory.
  Compile a legal caller in a second module. Then try to supply a substitute
  implementation there. An open interface lets that caller inject arbitrary
  behavior even if the real implementation and every handle are private.
  Follow each sealed branch down to a final implementation.
- Require domain types wherever scalar meaning crosses an owner or module.
  Keep raw ingress/egress in the group's designated boundary module; do not
  expose `.value`, public primitive factories, or aliases as escape hatches.
- Core declarations and inferred state must be non-null. Model absence as
  domain-named sealed alternatives with non-null contents; normalize nullable
  platform and library results at the boundary. Do not replace null with a
  nullable payload inside a wrapper or an open `Throwable` failure channel.
- Guarded subtype branches need an unguarded branch for the rest of that subtype.
  Use guards only when the configured Kotlin language version supports them.
- Preserve `use`, `finally`, cancellation, transactions, and exception behavior.
  Do not bypass compiler rejection with `!!`, unchecked casts, or mutable staging.
- Prefer expression-body functions with explicit result types for public contracts.
  Keep each function, lambda, and expression one closed value. `val x = y ?: return Rejected(reason)`
  is legal; a fallback that returns no reason, or a return out of a lambda or an argument, is not.
  Choose `let`, `run`, `apply`, or `also` by receiver and result semantics.
  Avoid nested scopes and effects hidden inside value transformations.
- Give each coroutine and Flow collector an explicit lifetime owner.
  Preserve cancellation and define completion, failure, buffering, and replay behavior.
- Keep unit-test state inside each test invocation. Use real components and explicit inputs.
  Prohibit mock-based tests, spies, scripted stubs, and a fake that no shared contract suite compares with the real component.
  Do not use class fixtures, global state, ambient clocks, or shared dispatcher overrides.
- Use repository-native evidence. Do not create `.agent-turn/`, scorecards, copied payloads,
  or separate RED/GREEN scripts for an ordinary uninterrupted change.
  Add a wrapper only when a stable command is absent and the wrapper has lasting regression value.
- Use `tdd` for an executable-check contract and interrupted-work handoff.
  When `tdd` is not installed, workflow step 4 is the acceptance contract.
  Use `negative-capability-proof` when the claim concerns forbidden construction or calls.

## Syntax Lint

Run the lint from the target repository. Replace `<skill-dir>` with this skill's
installed directory and `REV` with the base branch or commit:

```sh
uv run --locked --script <skill-dir>/scripts/kotlin_syntax_lint.py --changed-since REV
```

This form reports only the lines added since the merge base of `REV` and `HEAD`,
including uncommitted and untracked files.
To scan whole files, replace the option with paths.

| Rule | Prohibited syntax |
| --- | --- |
| `elvis-return` | A binding or assignment with a branch that returns no reason: no value, `null`, a constant, `Unit`, or an empty string or collection |
| `lambda-return` | An unlabeled `return` inside any lambda, including `forEach` |
| `nested-return` | A `return` in an argument, operand, condition, receiver, or string template |
| `not-null-assert` | `!!` |
| `unchecked-as` | `as`; `as?` stays legal |
| `broad-suppress` | `@Suppress` with a group, a qualified name, another letter case, a constant or an alias |
| `global-scope` | `GlobalScope` |
| `dispatchers-set-main` | `Dispatchers.setMain` |
| `mock-library-import` | An import from a known mock library |

The script prints one JSON object. Its `type` names the outcome:

| Outcome | Exit | Meaning | Next action |
| --- | --- | --- | --- |
| `CLEAN` | 0 | No rule matched the scanned lines | Judge the design rules that syntax cannot show |
| `FINDINGS` | 1 | A rule matched, or a suppression does not hold | Fix each line in `findings` |
| `UNPARSED_SOURCE` | 2 | The parser did not read a whole file | Compile the file, then review it by hand if it is valid Kotlin |
| `NO_KOTLIN_FILES` | 2 | An input in `paths` holds no `.kt` or `.kts` file. When `paths` is empty, no Kotlin file changed | Correct the selection, or report that the lint does not apply |
| `UNREADABLE_SOURCE` | 2 | Some source was not read: a permission, an encoding, a lone carriage return, or a link that leaves the selected paths | Correct what `detail` names. For a link, select its target too |
| `MISSING_INPUT`, `INVALID_ARGUMENTS` | 2 | An argument cannot be used | Correct the argument that `detail` names |
| `INVALID_RULES` | 2 | A rule file is absent or wrong | Correct the rule that `detail` names |
| `GIT_FAILED` | 2 | Git gave no usable answer | Correct the revision or fetch its history |

When an external contract forces one of these forms, suppress that rule on that line:

```kotlin
// kotlin-syntax-lint: allow unchecked-as -- The plugin API returns Any.
val service = lookup(key) as Service
```

Put the comment on the same line or directly above it. The lint reports a
suppression that is unused, gives no reason, or names an unknown rule.

The lint reads syntax. It is not compiler enforcement and it resolves no types.
It misses `return@label`, `break`, and `continue` that leave a nearer lambda.
`unchecked-as` therefore also reports a cast that is safe, and it misses an
unchecked generic `as?`. The reader still judges broad catches, `runCatching`
around suspending work, `else` over a closed type, nullable core state,
fakes without a contract suite, and test state that outlives one test.

A project can copy [the lint directory](assets/syntax-lint/sgconfig.yml) with its
`rules` and `rule-tests`. The `ast-grep` CLI runs the same rules with
`ast-grep scan --config`, but it does not read these suppressions.
Pass `--rules DIR` to run the script with the project's copy.

## Reference Routing

- Before changing Gradle scripts, catalogs, convention plugins, generators, or
  module edges, read [the build-logic contract](references/build-logic-contract.md).
  These correctness rules apply without selecting the explicit-only Gradle
  diagnostic skill. Use focused repository-native checks directly.
- Before changing domain construction, read [domain types](references/types-domain-modeling.md).
  For external-input parsing, read [parse examples](references/parse-dont-validate-examples.md).
  When selecting the enforcement mechanism, read [type-safety patterns](references/type-safety-patterns.md).
- For finite failures and their tests, read [errors and tests](references/types-errors-and-testing.md).
- For function placement or outcome combinators, read
  [function ownership](references/function-ownership-and-composition.md).
- For equality, serialization, Java interop, or boxing, read
  [domain value surfaces](references/domain-value-surfaces.md).
- For expression bodies, scope functions, or null branches, read
  [expression flow](references/expression-flow.md).
- For coroutine or Flow ownership, read [coroutines and Flow](references/coroutines-and-flow.md).
- For isolated coroutine or Flow tests, read [coroutine tests](references/coroutine-tests.md).
- For conditionals, guards, early returns, or evaluation order, read
  [branch preservation](references/branch-preservation.md).
- Use `directory-design` to choose the order of directories and name their contents.
  For Kotlin package ownership, read [layout](references/layout-package-code-style.md).
  For structural warning signs, read [antipatterns](references/kotlin-antipatterns.md)
  and [the horizontalization heuristic](references/horizontalization-heuristic.md).
  Treat these signals as review aids, never proof of a defect.
- For a DSL or generic constraint, read [DSL types](references/types-dsls-and-generics.md)
  and [DSL choices](references/api-dsl-choices.md).
- For parameter contracts, read [parameters](references/api-parameter-selection.md).
  For extension or factory placement, read [extensions and factories](references/api-extensions-and-factories.md).
  For staged construction or configuration, read [builders](references/api-builders-and-configuration.md).
- For API compatibility or a focused design review, read
  [surface stability](references/api-surface-stability.md) and
  [review guides](references/api-review-guides.md).
- For a local syntax decision, read [idioms](references/idioms.md).
- For source attribution, read [API sources](references/api-sources.md),
  [API provenance](references/api-provenance.md), and
  [branch provenance](references/branch-provenance.md).
  Their upstream license remains in [Apache-2.0.txt](references/Apache-2.0.txt).

## Completion

Each invariant has one owner. Consumers accept its stronger values.
Legal behavior passes the focused test. Named invalid calls fail at the stated enforcement mechanism.
For changed boundaries, exercise an external consumer that swaps same-shaped
IDs, constructs unchecked values, reads raw storage, or omits an outcome case.
For nullable or primitive policy beyond Kotlin's native rules, run the semantic
gate on an intentionally violating fixture and a valid control. Report absent
enforcement rather than treating an ordinary compilation as proof of the policy.
Compiler evidence proves only its encoded obligation. External effects, freshness,
single consumption, and installed behavior need separate evidence when the claim includes them.
