# Dispatch one track

Select the narrowest role that can return the result.

| Role | Send one assignment | Return |
| --- | --- | --- |
| `impact-scout` | Trace one value to a consumer or investigate one data source. Read only. | Source and symbol, affected owner, missed boundary and search limits |
| `slice-owner` | Change one behavior and its focused tests within explicit paths. | Actual paths, patch identity, positive and negative checks, smallest missing grant |
| `proof-reviewer` | Try to falsify one claim from the supplied diff, callers and logs. Read only. | Defect or evidence gap, trigger, consequence and decisive rerun |

## Choose a dispatch mechanism

Use a named profile only if you can verify its source, its instructions match the current role and its tools fit the assignment.
If the name is missing, stale, ambiguous or incompatible, give an ordinary subagent the current role instructions and brief.
Use the duties above if no role file is readable.
If no suitable child is available, state the limitation and do the bounded pass locally.
Require no edits from readers. Only host permissions enforce tool access.

- **Codex** — Locate the enabled plugin from `<plugin>/skills/parallel-tracks/SKILL.md` or a matching saved `installedPath`. Never reinstall to locate it. Read the full role body from `<plugin>/agents/<role>.agent.md` when available. Check the diff because children inherit parent permissions.
- **Claude Code** — Check the plugin agent, such as `software-engineering:impact-scout`. Give readers the diff and logs because they lack shell access.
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
Base, working location and exact target
Agreed behavior, counterexample and protected behavior
Read first (guide, source, decision)
May write (literal paths or none) and exclusive resources
Reserved for parent and other owners
Accepted inputs and dependencies
Check, expected observation and stopping condition
Report a needed unowned change to the parent. Do not delegate, land or publish.
```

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
