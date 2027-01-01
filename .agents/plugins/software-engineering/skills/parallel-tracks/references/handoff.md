# Dispatch one track

Select the narrowest role that can return the result.

| Role | Send one assignment | Return |
| --- | --- | --- |
| `impact-scout` | Trace one value to a consumer or investigate one data source. Read only. | Source and symbol, affected owner, missed boundary and search limits |
| `slice-owner` | Change one behavior and its focused tests within explicit paths. | Actual paths, patch identity, positive and negative checks, smallest missing grant |
| `proof-reviewer` | Try to falsify one claim from the supplied diff, callers and logs. Read only. | Defect or evidence gap, trigger, consequence and decisive rerun |
| `delivery-steward` | Carry one finished, committed change to the end state that the brief names. | Pull request, head SHA, worktree state, each required check and whether the end state was reached |

## Choose a dispatch mechanism

Use a named profile only if you can verify its source, its instructions match the current role and its tools fit the assignment.
If the name is missing, stale, ambiguous or incompatible, give an ordinary subagent the current role instructions and brief.
Use the duties above if no role file is readable.
If no suitable child is available, state the limitation and do the bounded pass locally.
Require no edits from readers. Only host permissions enforce tool access.

- **Codex** — Locate the enabled plugin from `<plugin>/skills/parallel-tracks/SKILL.md` or a matching saved `installedPath`. Never reinstall to locate it. Read the full role body from `developer_instructions` in `<plugin>/agents/<role>.agent.toml` when available. Check the diff because children inherit parent permissions.
- **Claude Code** — Check the plugin agent, such as `software-engineering:impact-scout`. Give readers the diff and logs because they lack shell access.
- **GitHub Copilot** — Check the plugin agent, such as `software-engineering:impact-scout`. Give readers the diff and logs because they lack shell access.
- **Pi** — Inspect each name in the dispatch directory and scope, for example with `subagent({ action: "get", agent: "impact-scout" })` from pi-subagents. Check the resolved path and tools against the installed package's `subagents/<role>.md`. A local profile can override the package. A `/slopsentral-*` prompt runs in the current session.

In Pi workflows, give independent `runs.all` items distinct keys. Keys identify results and do not isolate writes.
For concurrent writers, start from a clean Git checkout at the agreed base and set `worktree: true` on each writer.
Return each child's `artifactPaths`. Look for `handoff.json` there or in the returned run directory.
Check the base commit, changed files and referenced patch before integration.
If the checkout is dirty or managed worktrees are unavailable, run one writer at a time.

Pi can return `ok: true` even when it rejects the writer's evidence.
Have the writer supply the requested `acceptance-report`. Check each step's `acceptance` in the run's `status.json`.
Keep the track open for missing or rejected evidence and for `review-required` until the specified independent review passes.

## Brief

```text
ID / role / mode
Result and criterion IDs
Base, exact target, the one checkout or worktree and a private scratch directory
Agreed behavior, counterexample and protected behavior
Read first (guide, source, decision)
May write (literal paths or none) and exclusive resources
Reserved for parent and other owners
Accepted inputs and dependencies
Check, expected observation and stopping condition
Report a needed unowned change to the parent. Do not delegate, land or publish.
```

Name a different scratch directory for each agent. Give a reader a detached snapshot when a writer is active in the same tree.
Three collisions in one session included two agents that overwrote one helper script in a shared scratch directory, and an agent that ran its gate in another agent's checkout.

When the grant includes commits, tell the writer to run the full gate before each commit and to compare the staged content with the message.
One writer ran the full suite only after the last commit, and each intermediate commit failed an existing test.
Another writer's commit held only tests under a message that claimed the fix, and the gate failed at that commit.
In both cases, the report of "gate passed" covered only the final commit.

Across 9 published heads of three change sets, readers that challenged a named claim found a defect above low severity on 8 heads.
CI passed on all 9, and the automated pull request reviewer reported a finding on 1.

## Delivery

The last line of the brief holds for `impact-scout`, `slice-owner` and `proof-reviewer`.
For `delivery-steward`, replace that line with these lines:

```text
End state (one of pushed branch, draft, ready, green or merged pull request)
Repository, branch, base, full head SHA and the pull request number if one exists
Pull request title and description, and each check that only repository policy requires
For a merge, who authorized it (the user or a named policy) and the full head SHA to merge
Each workflow dispatch and whole-workflow re-run that you permit, or none
Edit and commit no file. Return every needed change, skipped job and other step to the parent. Do not delegate.
```

The parent still decides what to publish and when to merge. Send this brief after you accept the change on the combined tree.
Write the authorization line only when the user or repository policy authorized this merge. A green pull request or a `READY` verdict does not supply it.
The profile can hold edit tools, so compare the returned head SHA with the one that you sent.
Also run `git status` in the worktree, because an uncommitted edit does not move the head.

## Return

```text
ID and base | delivered, blocked or partial
Actual changed paths or none | revision or patch location
Criterion | exact target | command or source | observation | passed, failed, skipped or not run
Counterexample | evidence level and limit
Handoff | smallest decision, path or rerun and proposed owner
```

Repeat the evidence row per observation. Distinguish checks run from logs inspected.
For surveys, include one row per unique key with scope, counts and units. Label inference separately.

## Example — one contract change

Two scouts trace the serializer and installed consumers. The parent settles the accepted representation.
One owner updates the launcher test. A second updates an import script and its test.
A pinned older installation keeps its earlier spelling. The parent runs the upgrade on the combined tree.
A reviewer finds that only the preview was exercised. Retain that pass and leave the release candidate row open.
