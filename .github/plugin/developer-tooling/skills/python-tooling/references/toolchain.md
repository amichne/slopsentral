# Python toolchain

Run the distributed command with the user's available uv and its committed dependency locks.
Omit `required-version` unless a feature needs a minimum uv version. When it does,
name the feature, exercise it at the minimum, and declare `required-version = ">=VERSION"`
where the command reads its configuration. For example, check that a locked script
rejects a missing lock before it starts. An exact tool version for reproducible
CI belongs in the maintainer's toolchain configuration.
Declare Python in `.python-version` and `requires-python` as a minor-version range.
Do not pin a patch release; the lock records what was resolved.
Put shared uv settings in `uv.toml`. Set `no-build = true` to forbid source builds of dependencies.
Declare package indexes explicitly. Use `first-index` resolution.
Scope private indexes to their named packages.

## Indexes, mirrors, and lockfiles

A lockfile records the download URL of every package.
`uv run --locked` installs from those URLs and ignores the index configured in the environment.
`uv lock` does the opposite: an index configured in the environment overrides the index in the file.
A lock therefore carries the hosts of the environment that created it.

Before you create or refresh a lock, decide where the script will live.

- **Published outside the current environment.** Lock against the public index.
  Run `uv lock` where no private index or mirror is configured.
  Then run `<skill-dir>/scripts/lock_hosts.py --allow pypi.org --allow files.pythonhosted.org LOCK...`.
  Commit the lock only when every file reports `CLEAN`.
- **Kept inside one private environment.** Lock inside that environment.
  Its own configuration supplies the index, and the lock stays with the private repository.

Never copy an index or mirror URL from the environment into a script, shebang, `uv.toml`,
or any other tracked file of a published repository.
Read index settings from `UV_DEFAULT_INDEX`, `UV_INDEX`, `UV_CONFIG_FILE`, and the user `uv.toml`
only to decide which case applies.

On a host that cannot reach the public index, keep the mirror in user-level configuration.
uv 0.13.13 provides a preview proxy index that redirects a publicly locked install to a mirror:
`--preview-features proxy-index` with `UV_PROXY_INDEX=NAME=URL`,
`UV_PROXY_INDEX_<NAME>_PROXY_FOR`, and `UV_PROXY_INDEX_<NAME>_ARTIFACT_BASE_URL`.
Earlier uv releases have no redirect; a publicly locked script then needs the public index.
Keep `python-install-mirror` and `python-preference` in user-level configuration too.
The script header rejects `python-install-mirror`.

Use a named index for credentials. Supply its `UV_INDEX_<NAME>_USERNAME` and
`UV_INDEX_<NAME>_PASSWORD` from your secret store.
Keep credentials outside the index URL and configuration file.

## Certificates

Set `UV_SYSTEM_CERTS=true` when the operating system trusts the required CA.
For a PEM bundle, set `SSL_CERT_FILE` to its path. The bundle replaces uv's default trust roots.
These settings cover uv itself. A script that opens TLS connections from Python
needs its own trust decision: add `truststore` as a dependency and call
`truststore.inject_into_ssl()` before importing any HTTP library.
A script without outbound TLS keeps `dependencies = []`.

## Command runtime

Use the standard library when it meets the command's needs.
For a portable script, declare the Python range and direct dependencies in its PEP 723 header.
Use `uv lock --script PATH` to create or refresh the script lockfile.
Commit the resulting file next to the script as `PATH.lock`.
Use `uv run --locked --script PATH` to run the script.
The script metadata supplies the dependencies and index settings.
Keep type checkers, linters, and test runners out of the script's `dependencies`;
they belong to the development environment.
Give each public executable in a directory on `PATH` a name without an extension.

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

[uv scripts](https://docs.astral.sh/uv/guides/scripts/), [uv settings](https://docs.astral.sh/uv/reference/settings/), [Pyrefly configuration](https://pyrefly.org/en/docs/configuration/), [pytest practices](https://docs.pytest.org/en/stable/explanation/goodpractices.html), [LibCST](https://libcst.readthedocs.io/en/latest/)
