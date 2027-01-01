# Use Worktrunk automation

Use the upstream `worktrunk@worktrunk` plugin for CLI-owned worktrees.
Software Engineering supplies Git scope and delivery rules.
Host-managed worktrees keep their host lifecycle.
The [marketplace guide](agent-marketplaces.md) names the upstream owner.

## Project commands

The [project configuration](../.config/wt.toml) declares these operations:

| Worktrunk operation | Command | Result |
| --- | --- | --- |
| Pre-start | `python3 tools/toolchain.py run -- slopsentral-setup` | Prepare locked checkout dependencies before handoff |
| Pre-commit | `npm run check:source` | Examine source graph, catalog freshness, context file names, and diff whitespace |
| Pre-merge | `npm run verify` | Run repository gates before local integration |
| `wt verify` | `npm run verify` | Run the same gates without a commit or merge |

Inspect expanded commands with `wt hook show --expanded`.
Worktrunk owns approval for project hooks. A skipped hook supplies no passing result.

`npm run verify` needs locked Node dependencies and Pkl 0.32.0.
Run a command with `python3 tools/toolchain.py run --` in front of it to get the exact Pkl runtime.
Temporary projections stay outside authored output.

## Create and commit a CLI worktree

Fetch the intended base before a new worktree.
Resolve its complete commit SHA.
Use that SHA with the new branch:

```sh
wt switch --create <branch> --base <commit> --format=json
```

Examine the returned path and HEAD before edits.
Stage only task files before this command:

```sh
wt step commit --stage=none
```

Worktrunk's default staging can include unrelated changes.
Raw Git and host operations do not run these Worktrunk hooks.
Run the repository gates explicitly for those operations.

## Evidence limits

Source gates examine unstaged, staged, and committed task changes.
The committed range uses `origin/main...HEAD`.
An absent remote base or merge base fails that gate.

Local hooks grant no remote merge, deployment, or deletion authority.
Hosted CI still needs terminal results for the exact PR head.
The [verification guide](../guidance/verification.md) lists the local gates for each surface.

The [lifecycle tests](../tools/tests/worktrunk-automation.test.mjs) use disposable repositories and real `wt` commands.
Run them with `node --test tools/tests/worktrunk-automation.test.mjs`.
They skip locally without `wt`. CI treats a missing pinned executable as failure.
Those results prove hook behavior, not host consumption or model outcomes.
