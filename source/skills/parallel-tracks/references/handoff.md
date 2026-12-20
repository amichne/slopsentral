# Dispatch one track

Use the host's advertised roles and actual tool restrictions. Select the narrowest role that can return the result.

| Role | Send one assignment | Return |
| --- | --- | --- |
| `impact-scout` | Trace one value to a consumer or investigate one data source. Read only. | Source and symbol, affected owner, missed boundary and search limits |
| `slice-owner` | Change one behavior and its focused tests within explicit paths. | Actual paths, patch identity, positive and negative checks, smallest missing grant |
| `proof-reviewer` | Try to falsify one claim from the supplied diff, callers and logs. Read only. | Defect or evidence gap, trigger, consequence and decisive rerun |

## Choose a dispatch mechanism

- **Codex** — Use a named role if advertised. Otherwise send an ordinary subagent the role duties and brief. When the installed plugin is readable, take the full role body from `agents/<role>.agent.md` at the plugin root. Codex inherits parent permissions. Check the resulting changes.
- **Claude Code** — Use the advertised plugin agent, such as `software-engineering:impact-scout`. Give readers the diff and logs because they lack shell access.
- **Pi** — With pi-subagents, check the available profiles and dispatch the named roles through the subagent tool. Use the workflow's `runs.all` for independent assignments with distinct keys. If only local scout, worker and reviewer roles are available, check their tools before assigning the corresponding brief. A `/slopsentral-*` prompt runs in the current session. It cannot launch a child by itself.

If only a generic worker is available, include the duties above and require no edits for readers.
Treat instructions as limits on behavior. Only host permissions enforce tool access.
Give new agents the decision and examples directly. Keep each worker out of other tracks.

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
