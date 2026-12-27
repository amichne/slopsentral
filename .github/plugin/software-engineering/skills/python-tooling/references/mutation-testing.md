# Mutation testing

Use mutation testing on demand to find changed domain logic that the tests do not constrain.
It is a transient review step. Keep mutmut, its configuration, and its `mutants/`
output out of PEP 723 headers, script locks, self-checks, and CI.

## Scope

Mutate only the domain modules the change touched. Skip adapters, generated code, and scripts.
mutmut needs a package layout whose tests import the code by its full module name:
a source directory of `src/`, `source/`, or the project root.
It cannot mutate a standalone PEP 723 script in place.

Run it from a temporary development environment, for example
`uv run --with mutmut==VERSION mutmut run`, and configure the run in `[tool.mutmut]`:

```toml
[tool.mutmut]
source_paths = ["src/"]
pytest_add_cli_args_test_selection = ["tests/"]
```

## Budget

Set the time limits before the first run and stop when one is reached.

- Run in rounds of at most 10, then 5, then 5 minutes. Pass mutant names to
  `mutmut run` to retry only the survivors of the previous round.
- Spend at most 20 minutes in mutmut and 30 minutes in the whole review.
- If a run fails or hangs, spend at most 10 minutes restoring a clean state,
  then report the run as not completed.

## Review

List survivors with `mutmut results` and read each with `mutmut show NAME`.
Classify each one as plausible, equivalent, or outside the change.
Write a failing test for at most five plausible survivors, then confirm it kills the mutant.
Report the rest by name with their classification. Remove `mutants/` when you finish.
