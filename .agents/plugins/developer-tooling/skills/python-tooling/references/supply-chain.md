# Dependency supply chain

Run these checks after you add or upgrade a dependency or refresh a lock, and before you publish a lock.

## Lock contents

A uv lock pins each package to a version, a download URL, and a hash.
`uv sync --locked` and `uv run --locked` refuse a lock that no longer matches its metadata,
and uv verifies each download against its recorded hash.
Keep `no-build = true` so a missing wheel fails instead of running a source build.

Examine the hosts in every lock you will publish. The `portable-scripts` skill has a
`lock_hosts.py` check that also reads `uv.lock`. Without that skill, search the lock for each
`url` and `registry`, and publish it only when all hosts are public.

## Known vulnerabilities

Run `uv audit`.
It queries the OSV database and reports known vulnerabilities and adverse package
statuses, such as deprecation. It needs network access.
The command is experimental: pass `--preview-features audit-command` to acknowledge it.
Use `--ignore ID` only with a reason recorded next to the command that passes it.
A finding with no fixed version needs a decision from the owner, not a silent ignore.

## Adding a dependency

Prefer the standard library. Add a third-party package only for a capability the
command needs at runtime, and pin it exactly in the lock.
Development tools stay in the development environment.
