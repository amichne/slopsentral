---
name: portable-scripts
description: Create, change, or verify one standalone script, such as an automation, setup, or CI script. Use for dependency locks, strict types, package registries and mirrors, atomic writes, safe reruns, self-checks, or exit codes. A project with packages and a test environment uses its language tooling.
---

# Portable Scripts

This skill says what to guarantee. A [language page](#language-pages) says how.
Extend a script that already owns the task.

## The Six Guarantees

| Guarantee | The script | Proof |
| --- | --- | --- |
| Locked | Each dependency has an exact version and a hash. A missing or stale lock stops the script. | Remove the lock, make it stale, and supply a changed package. Each run stops. |
| Typed | The strictest type check covers all code, with no suppression, untyped value, or unhandled case. | Add a wrong type, an untyped function, and a missing case. `--check` rejects each one. |
| Self-contained | It runs from any directory, and it names each missing tool or value. | Run it from another directory, with shell characters in the paths. Remove one tool or value. |
| Atomic | It completes its change or leaves the old state. A second run is safe. | Stop it before the change is visible. Read the old state, then run it again. |
| Self-checking | It checks its inputs before it acts and its result after. Each failure has a name and an exit code. | Give it the nearest invalid input. Change the result after the write. |
| Movable | The registry comes from the environment. The script and its lock do not change. | Run it with only a mirror reachable. Compare both files with their old bytes. |

## Workflow

1. Name the inputs, the changed state, the result, and each failure.
   Include inputs that vary between runs, such as a network or a clock.
2. Read the language page. Prefer the standard library.
3. Check all inputs, tools, and values before the first change.
4. Prepare the new state beside the old one and check it. Then make it visible in
   one step, such as a rename. Order several steps so that a second run
   completes the work.
5. When the desired state already exists, write nothing. Read each result back.
6. Give the script a `--check` option that runs a locked type check, lint, and
   its tests. Lock its tools apart; a normal run needs none.
   Run it after each change and in CI.
7. Prove each guarantee that the change affects. Interrupt a real process.

For a remote change, send an idempotency key or read the current state first.

## Registries

Lock a script that will leave this network against the public registry, then
examine the hosts that the lock names. Keep mirror addresses, credentials, and
certificates in the environment, outside each published file. A redirect must keep the hash check.

## Language Pages

Read the page for the script's language before you write:

- [Python](references/language-python.md)

Add a page only when that language can meet all six guarantees. For another
language, report each guarantee that the script cannot meet.

## Completion

Report each guarantee as proved, not affected, or not met, with its check.
