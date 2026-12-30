# Python toolchain

Run the project with the user's available uv and its committed `uv.lock`.
Omit `required-version` unless a feature needs a minimum uv version. When it does,
name the feature, exercise it at the minimum, and declare `required-version = ">=VERSION"`
in `uv.toml`. An exact tool version for reproducible
CI belongs in the maintainer's toolchain configuration.
Declare Python in `.python-version` and `requires-python` as a minor-version range.
Do not pin a patch release; the lock records what was resolved.
Put shared uv settings in `uv.toml`. Set `no-build = true` to forbid source builds of dependencies.
Declare package indexes explicitly. Use `first-index` resolution.
Scope private indexes to their named packages.
Never copy an index or mirror URL from the environment into a tracked file of a published project.
`portable-scripts` owns the rules for mirrors, lock hosts, credentials, and certificates.
They also apply to a project's `uv.lock`.

## Development

Use `uv sync` to prepare the development environment.
Select `.venv/bin/python` in the editor on POSIX. On Windows, select `.venv/Scripts/python.exe`.
Configure Pyrefly in `[tool.pyrefly]` as the scaffold's `pyproject.toml` does:
`preset = "all"` enables every check,
`enabled-ignores = []` disables every suppression comment,
`infer-with-first-use = false` makes empty containers need annotations,
`check-unannotated-defs = true` checks every function body,
`infer-return-types = "never"` requires annotated returns,
and `ignore-errors-in-generated-code = false` keeps generated files in scope.
Run `uv run pyrefly check`, then `uv run pyrefly coverage check --strict --fail-under 100`.
Pyrefly accepts unknown configuration keys with only a warning; read its output after a change.
An existing project that configures another checker keeps it until its owner migrates.

Start `uv run pyrefly lsp` for the language server.
Start `uv run ruff server` for Ruff.
If the host lacks the language server, use the Pyrefly CLI and a focused test.
Use `uv sync --group refactor` to install LibCST for a syntax-preserving edit.

[uv settings](https://docs.astral.sh/uv/reference/settings/), [Pyrefly configuration](https://pyrefly.org/en/docs/configuration/), [pytest practices](https://docs.pytest.org/en/stable/explanation/goodpractices.html), [LibCST](https://libcst.readthedocs.io/en/latest/)
