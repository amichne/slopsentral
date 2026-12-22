# Quality Contract

Use when a task asks whether Kotlin code is good, healthy, or ready to merge.
Quality here means that the change meets named obligations and that each one has
evidence of the right kind. Report the obligations. Do not add them into a score.

## Obligations

| Obligation | Evidence | What the evidence leaves open | On failure |
| --- | --- | --- | --- |
| Invalid values and calls do not compile | A consumer compilation without friend access rejects the named misuse. See [boundary enforcement](boundary-enforcement.md) | Policy that the language permits | Block |
| Each finite choice handles every case | The compiler, on a subject `when` without `else`. See [branch preservation](branch-preservation.md) | An `else` that hides a new case. A reviewer adds a sibling case to find it | Block a compile failure. Review an `else` |
| Legal behavior and changed branches work | A focused test that failed before the change and passes after it | Paths that no test runs | Block |
| Added lines use no prohibited syntax | [The syntax lint](../SKILL.md#syntax-lint) | Types. It also reports a safe `as` and misses an unchecked `as?` | Block |
| No code uses declarations across a forbidden edge | A complete Kast answer through [the reference edge check](#check-forbidden-reference-edges) | Reflection, dependency injection, and code outside the imported Gradle model | Block a violation. An incomplete answer does not pass |
| Every caller of a changed contract was reviewed | A complete Kast answer for the [callers](#find-callers), and a reader who inspects each line | Dispatch that exists only at run time | Limit the claim |
| Core state is non-null, and raw values stay in the boundary module | The project's own semantic gate over expanded and inferred types. See [enforcement](boundary-enforcement.md#enforce-through-buildlogic-prove-through-consumers) | Source sets where the gate does not run | Block where the gate exists. Elsewhere report that it is absent |
| Each coroutine has a lifetime owner, and each test owns its state | Review. See [coroutines and Flow](coroutines-and-flow.md) and [coroutine tests](coroutine-tests.md) | Everything that the reviewer did not read | Report a finding with a reachable impact |

Kast does not supply the semantic gate in the seventh row. It resolves
references. It does not judge inferred nullable types, aliases, or platform types.

## Read the result

- Give each obligation that the change touches one state: met, violated, or not
  established. Name the obligations that the change does not touch.
- A tool that was absent, timed out, or gave an incomplete answer leaves its
  obligation not established. It never counts as met.
- A partial answer can prove a violation. It cannot prove an absence.
- `kast check` reads compiler diagnostics without a Gradle build. Use it for fast
  feedback. The Gradle compilation stays the evidence for a merge.

## Find callers

In a Gradle project where Kast is available, use its `kast` skill or `kast --help`.
Select the command by the change:

- **Edited declarations.** `kast affected --base REV` lists the uses outside the diff.
  It includes the uses of each member that a changed override overrides.
- **One function or property that can be overridden.** `kast uses --dispatch` covers the member, the members
  above it, and its overrides. Plain `kast uses` binds to the static receiver type.
  Thus a complete answer for `DiskStore.save` omits a call through `Store`.
- **Any other declaration.** `kast uses` is sufficient.

## Signals that are not obligations

Do not block a merge on the signals below, and do not combine them. Each one can
start a review, but none corresponds to a defect.

- **Size, complexity, and package shape.** These find places to read. See
  [the horizontalization heuristic](horizontalization-heuristic.md).
- **Public functions without a direct test call.** Kast can list them. A test can
  still reach the function through a caller, and a direct call can assert nothing.
- **Declarations without a reference.** A framework can call them. A scan of a
  whole workspace can also take too long to finish.
- **One health number.** It hides which obligation failed, and it can rise while
  a violated obligation stays violated.

## Check forbidden reference edges

Use this check when Gradle permits a dependency but the design forbids its use.
Examples are a migration away from a module, and a boundary whose raw API must
not reach core code. When no code needs the dependency, remove it from Gradle.
The compiler then enforces the edge, and this check has no purpose.

Copy [the rule file](../assets/ci/kotlin-reference-edges.json) to the project root
and name each edge. The script asks Kast for each static reference, including
imports and type uses, from `used_in` to a declaration in `declared_in`.
Both are directories below the root. `source_set` applies to both sides.

```sh
uv run --locked --script <skill-dir>/scripts/kotlin_reference_edges.py kotlin-reference-edges.json
```

The script prints one JSON object. Its `type` names the outcome:

| Outcome | Exit | Meaning | Next action |
| --- | --- | --- | --- |
| `HELD` | 0 | Kast completed every answer and found no reference | State the claim with its scope |
| `VIOLATED` | 1 | Kast proved a reference. With `complete: false`, more can exist | Remove each entry in `uses`. When only `confirmed` is given, correct `cause` first |
| `NOT_ESTABLISHED` | 2 | Kast did not complete an answer | Correct what `cause` names, such as an unresolved reference or a directory that is absent |
| `KAST_UNAVAILABLE` | 2 | Kast is not installed or did not start | Install Kast, or report that the edge was not checked |
| `UNSUPPORTED_CONTRACT` | 2 | This Kast build uses another public contract than 24 | Select a build that has contract 24 |
| `INVALID_RULES`, `INVALID_ARGUMENTS` | 2 | The input cannot be used | Correct what `detail` names |

Kast runs the project's Gradle build code. Run the check only on code that you
trust to build. To run it on each pull request, read [quality in CI](quality-in-ci.md).
