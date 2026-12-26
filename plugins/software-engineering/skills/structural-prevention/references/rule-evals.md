# Rule evals

Use this to prove that a repository's own check enforces the twelve build-time
rules. It depends on the [build rules](build-rules.md): those programs prove the
rules that one wrong file can break. The evals prove the other rules, where the
check must reject a change to the project.

| Rule | The build must reject | Proof |
| --- | --- | --- |
| `check-can-fail` | A check that read nothing, or that skips a source root | Case |
| `declared-inputs` | An input that the check does not declare, or a report that changes with the directory or the time zone | Every run |
| `debt-decreases` | A new violation, and a repair that leaves its row in the baseline | Case |
| `one-way-in` | A checked value that its parser did not create | Program |
| `distinct-meanings` | One meaning in the place of another | Program |
| `failure-in-type` | A failure that the caller does not handle | Program |
| `every-case` | A case that no code names, or a branch that hides it | Program |
| `no-dropped-outcome` | An outcome that nobody uses | Program |
| `effects-at-edges` | A clock, a random value, a file, the network or the environment in the core | Case |
| `inward-dependencies` | An import from the core to the edge | Case |
| `one-author` | A copy of a shape that differs from its author | Case |
| `closed-expression` | A jump out of an expression, or a failure that loses its reason | Program |

## Write the evals

Put `evals.json` and its files in one directory of the repository, such as
`config/rule-evals`. The programs, cases and baselines of a repository stay in
that repository. Start from the project for your language:
[Kotlin](../assets/rule-evals/kotlin/evals/evals.json),
[TypeScript](../assets/rule-evals/typescript/evals/evals.json) or
[Python](../assets/rule-evals/python/evals/evals.json).

| Key | Content |
| --- | --- |
| `schema_version` | `1` |
| `inputs` | Every file, directory or glob that the check reads |
| `tools` | Installed directories that a link can supply, such as `node_modules` |
| `command` | The check, as a list of arguments |
| `report` | A file with the result, when the output of the check has times or paths |
| `cases` | `name`, `rule`, the `reason` as a regular expression, and `edits` |
| `programs` | `language`, `source_root`, and `cases` for a directory with your own programs |
| `not_applicable` | A rule and the reason why this project cannot break it |

An edit is `{"write": path, "from": file}`, `{"replace": path, "old": text, "new": text}`
or `{"delete": glob}`. The old text must occur one time. The `reason` must name
the rule or the diagnostic. A reason such as `error` accepts every failure.

## Run them

```sh
uv run --locked --script <skill-dir>/scripts/rule_evals.py run \
  --root . --evals config/rule-evals --jobs 4
```

The command never changes the repository. It copies the inputs to a new
directory for each case, so an input that you did not declare is absent. The
unchanged project must pass in two directories and two time zones, with one
report. Then each case must fail with its own reason.

| Outcome | Exit | Next action |
| --- | --- | --- |
| `PROVED` | 0 | Run the same command in a required CI job |
| `GAPS` | 1 | Read `shortfall` |
| `CONTROL_FAILED` | 2 | Add the missing input, or repair the check |
| `COMMAND_UNAVAILABLE`, `INVALID_EVALS`, `INVALID_ARGUMENTS` | 2 | Correct what `detail` names |

| Shortfall | Meaning | Repair |
| --- | --- | --- |
| `ACCEPTED` | The check passed with the defect | Add the setting or the detector |
| `OTHER_REASON` | The check failed, but not because of the rule | Read `detail`. Correct the plant before the reason |
| `REPORT_DIFFERS` | Two runs of the same input gave different reports | Remove the time, path or random order |
| `UNCOVERED` | A rule has no evidence | Add a case. Use `not_applicable` only when the project cannot break the rule |

Never delete a case, or make its reason wider, to get `PROVED`. If the violation
already exists in the repository, record it in a [baseline](finding-baseline.md).

## Enforce the two new boundaries

A pure core needs a directory of its own. The compiler can then refuse the edge.

| Language | Pure core | Dependency direction |
| --- | --- | --- |
| Kotlin | `config/detekt-pure.yml` on the core only | Compile the core without the edge on its class path |
| TypeScript | `config/tsconfig.pure.json`, which has no Node or browser types, and `config/pure.mjs` for time and random values | A project reference for each directory, and `tsc --build` |
| Python | `config/ruff-pure.toml` with `--ignore-noqa` | A Pyright execution environment for each directory |

In Gradle, a module without a dependency on the edge gives the same class path.
In Kotlin Multiplatform, `commonMain` has no JVM library, so the compiler also
refuses files and the environment there.

## Open routes

The evals do not prove these. Do not report them as covered.

- The copy does not hide an absolute path, an environment variable or a network
  service that the check reads.
- The deny lists for a pure core name the usual functions of the standard
  library. A library that has its own effect needs its own row.
- In Python, `input()`, and a method on a path that the core received, are not
  rejected.
- TypeScript project references permit a cycle between files of one directory.
- A person can increase a baseline row by hand. Run the baseline command with
  `--since`, as [the baseline guide](finding-baseline.md) describes.
