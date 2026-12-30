# Build rules

Use this to make a Kotlin, TypeScript or Python build reject eight classes of
defect. The compiler is the first check. A static check covers only what the
compiler accepts. No rule needs product execution, input data or a service.

| Rule | Kotlin | TypeScript | Python |
| --- | --- | --- | --- |
| `one-way-in`: only its parser creates a checked value | Compiler | Compiler | Pyright |
| `distinct-meanings`: different meanings have different types | Compiler | Compiler | Pyright |
| `failure-in-type`: a failure is part of the return type | Compiler | Compiler | Pyright |
| `every-case`: code names every case of a closed type | Compiler | Compiler | Pyright |
| `no-catch-all`: no branch hides a case that somebody adds later | Detekt | ESLint | Bundled script |
| `no-dropped-outcome`: code uses every outcome | Compiler | ESLint | Pyright |
| `no-type-escape`: source cannot cast around a type or silence a check | Compiler, Detekt, syntax lint | ESLint | Bundled script |
| `closed-expression`: no jump leaves an expression, and no failure loses its reason | Syntax lint | ESLint | Ruff |

## Find the gaps

Run this first. Replace `<skill-dir>` with this skill's installed directory.
Give the check command of the repository after `--`.

```sh
uv run --locked --script <skill-dir>/scripts/build_rules.py probe \
  --language kotlin --source-root lib/src/main/kotlin -- ./gradlew :lib:check
```

The command adds legal programs, and your build must pass. Then it adds one
prohibited program for each way to break a rule, and your build must reject each
one with its own reason. It removes the programs at the end. Use a disposable
checkout when another process uses the same files.

| Outcome | Exit | Next action |
| --- | --- | --- |
| `PROVED` | 0 | Run the same command in CI |
| `GAPS` | 1 | `ACCEPTED`: add the setting below. `OTHER_REASON`: the build failed, but not with the message of the rule |
| `CONTROL_FAILED` | 2 | Repair the build, or change the legal programs in a copy and pass it with `--cases` |
| `DESTINATION_EXISTS` | 2 | Read the directory, and remove it if an earlier probe left it |
| `COMMAND_UNAVAILABLE`, `MISSING_SOURCE_ROOT`, `INVALID_RULES`, `INVALID_ARGUMENTS` | 2 | Correct what `detail` names |

Run the probe for each source root whose tasks or settings differ. A pass for
production source says nothing about test source.

## Close the gaps

Copy the files of one language from [the assets](../assets/build-rules/rules.json)
into the repository. `accept/` also shows the type shape that the compiler needs.

Then follow the settings page of that language:

- [Kotlin](build-rules-kotlin.md)
- [TypeScript](build-rules-typescript.md)
- [Python](build-rules-python.md)

These programs each break a rule with one file. To prove the rules about the
check, the inputs, the baseline and the layers, use the [rule evals](rule-evals.md).

## Existing violations

An existing violation never excuses a disabled or narrowed rule. Turn the rule
on for new code, and record the existing findings in the same change. Remove
them in changes of their own, by a template repair where one fits.

## Open routes

The build does not reject these. Do not report them as covered.

- An `else` after a type test hides a new case in each language. Use `when`,
  `switch` or `match`.
- An explicit discard, `val _ = parse()` in Kotlin or `_ = parse()` in Python,
  drops an outcome.
- A fallback can claim a definite answer without evidence, such as
  `find(name) ?: NoMatches` or `else -> Complete` after two tests. The compiler
  accepts it, and `no-catch-all` rejects only an `else` over a closed subject.
  In a repository whose types name their doubt, write a syntax rule: when a type
  has a state such as `Unproven`, reject each definite state in a fallback.
  Permit a branch that names the absent case, such as `null -> NoMatches`.
- Two values of the same raw type, such as two `Int` parameters, can be swapped.
- A new parameter with a default value, or a new optional field in TypeScript,
  gives no failure at the callers that must decide its value. Make it required.
- In Python, a `match` over a `Literal` type can have a catch-all. Use an enum.
- A wrong type predicate, such as `x is T` or `TypeGuard`, and a declaration or
  stub that does not match its code are believed.
- Reflection, `Object.assign`, `dataclasses.replace` and native code can bypass
  a parser.
