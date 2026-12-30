---
name: portable-scripts
description: Create, change, or verify one standalone script, such as an automation, setup, or CI script. Use for dependency locks, package registries and mirrors, atomic writes, safe reruns, self-checks, or exit codes. A project with packages and a test environment uses its language tooling.
---

# Portable Scripts

This skill says what to guarantee and prove.
A [language page](#language-pages) says how to do it.
Extend a script that already owns the task, and keep its contract.

## The Five Guarantees

| Guarantee | The script | Proof |
| --- | --- | --- |
| Locked | Each dependency has an exact version and a hash. A missing or stale lock stops the script. | Remove the lock, make it stale, and supply a valid package with other contents. Each run stops before the script's code. |
| Self-contained | It runs from any directory, and it names each missing tool or value. | Run it from another directory, with spaces and shell characters in the paths. Remove one tool or value. |
| Atomic | It completes its change or leaves the old state. A second run is safe. | Stop it immediately before the change becomes visible. Read the old state, then run it again. |
| Self-checking | It checks its inputs before it acts and its result after. Each failure has a name and an exit code. | Give it the nearest invalid input. Change the result after the write. |
| Movable | The registry comes from the environment. The script and its lock do not change. | Run it with only a mirror reachable. Compare the script and the lock with their old bytes. |

## Workflow

1. Name the inputs, the state that the script changes, the result, and each failure.
   Include inputs that can change between runs, such as a network or a clock.
2. Read the language page. Use the standard library when it is sufficient.
3. Check all inputs, tools, and values before the first change.
4. Prepare the new state beside the old one and check it. Then make it visible in
   one step, such as a rename. When a change needs more steps, order them so that
   a second run completes the work.
5. When the desired state already exists, report that and write nothing.
6. Read the result back. A successful call does not prove the result.
7. Prove each guarantee that the change affects. Interrupt a real process.

For a remote change, send an idempotency key or read the current state first.
Give an unknown result its own name.

## Registries

Lock a script that will leave this network against the public registry, then
examine the hosts that the lock names. Keep mirror addresses, credentials, and
certificates in the environment or in user-level configuration, outside each
published file. A redirect must keep the hash check.

## Language Pages

Read the page for the script's language before you write:

- [Python](references/language-python.md)

Add a page only when that language can meet all five guarantees. For another
language, apply the guarantees and report each one that the script cannot meet.

## Completion

Report each guarantee as proved, not affected, or not met, with its check.
Design a public command with `cli-creator`, when installed.
