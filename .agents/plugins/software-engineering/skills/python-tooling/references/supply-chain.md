# Dependency supply chain

Run these checks after you add or upgrade a dependency or refresh a lock, and before you publish a lock.

## Lock contents

A uv lock pins each package to a version, a download URL, and a hash.
`uv run --locked` and `uv sync --locked` refuse a lock that no longer matches its metadata,
and uv verifies each download against its recorded hash.
Keep `no-build = true` so a missing wheel fails instead of running a source build.

Check the hosts in every lock you will publish:

```sh
<skill-dir>/scripts/lock_hosts.py --allow pypi.org --allow files.pythonhosted.org PATH.lock...
```

Each file reports `CLEAN`, `FOREIGN_HOSTS` with the hosts it found, `NOT_A_LOCK`, or `UNREADABLE`.
The command exits 0 only when every file is clean, 1 when any file fails, and 2 for invalid arguments.
For a lock kept in a private environment, allow that environment's hosts instead.
[The toolchain reference](toolchain.md) explains which case applies.

## Known vulnerabilities

Run `uv audit` for a project and `uv audit --script PATH` for a locked script.
It queries the OSV database and reports known vulnerabilities and adverse package
statuses, such as deprecation. It needs network access.
The command is experimental: pass `--preview-features audit-command` to acknowledge it.
Use `--ignore ID` only with a reason recorded next to the command that passes it.
A finding with no fixed version needs a decision from the owner, not a silent ignore.

## Adding a dependency

Prefer the standard library. Add a third-party package only for a capability the
command needs at runtime, and pin it exactly in the lock.
Development tools stay in the development environment.
