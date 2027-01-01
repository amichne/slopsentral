# Optional wave check

Use Node 18+ from the skill directory. Plan one summary ID per criterion and target. Use new IDs if the decision or assignment changes. Include only ready assignments in one plan. Replan dependent work after accepting inputs. Supply actual revisions and artifact identities where known.

```json
{"base":"revision","decision":"fixed rule and exclusions","reserved":["shared/file"],"reservedResources":["integration install"],"tracks":[
  {"id":"A","role":"impact-scout","result":"Trace consumers of X","target":"revision","write":[],"resources":[],"check":"Locate the producer and first external reader."},
  {"id":"B","role":"slice-owner","result":"Update X","target":"revision","write":["src/x"],"resources":[],"check":"Run the X tests.","worktree":"/absolute/path/to/worktree"}
]}
```

Run `node scripts/wave.mjs plan.json` before dispatch. The output quotes each ID, path and resource as a JSON string. Unquoted `none` means an empty list. Send each agent the common header, its section, relevant sources, working location and the return instructions.

Assign only literal relative paths. A directory includes descendants. The checker flags case and Unicode normalization collisions conservatively and requires exact spelling in reports. Give the same mutable resource the same exact label in all briefs. Set the optional `reservedResources` list to keep the parent's installation, shared process or other resource out of worker assignments.

Set `worktree` on each track that has its own Git worktree. Add it after dispatch if the host creates the worktree. The checker then reads the changed paths from Git. It compares the plan `base` with the commits, the index, the worktree and the untracked files. Use a commit ID for `base`, because a branch name can move. Start each worktree clean at the base, because the checker assigns every difference to that track. Two tracks cannot name one worktree.

A `delivery-steward` track changes no files. Give it an empty `write` list and list its branch and pull request in `resources`. Omit `worktree`, because the checker would assign the finished commits to this track.

The checker accepts one summary report per ID. The parent keeps the detailed observation rows, including conflicting results or targets, and keeps unresolved criteria open.

Copy each summary into a separate JSON file. Bind evidence to the actual tested target. Include the command, exact patch identity, observation and limits in evidence. Use `passed`, `failed`, `skipped`, `not run` or `blocked`. Never invent evidence or a target to match the plan.

```json
{"id":"A","base":"revision","target":"revision","status":"blocked","changed":[],"evidence":"The consumer repository was unavailable. Ask its owner for the pinned source."}
```

Run `node scripts/wave.mjs plan.json A.json` with all available reports. Read the exit code and the findings.

| Exit | Finding | Next action |
| --- | --- | --- |
| 0 | Every track passed. | Review the proof, then integrate. |
| 1 | `undeclared changes` or `declared changes that Git does not show` | Ask the owner to correct the report. Read the named diff. |
| 1 | `worktree HEAD does not descend from the base` | Find the correct base, then replan. |
| 1 | Another `OPEN` line | Get the missing or matching evidence. |
| 2 | `Outside grant` | Do not integrate the named path. Decide who owns it. |
| 2 | Another message | Correct the input or the worktree that the message names. |

A track without `worktree` still works. Its output says `Change list declared by the worker, not observed in Git`. Exit 0 does not prove that list, so compare the real diff yourself. Do the same if the host removed the worktree.

The checker does not list ignored files or work on another branch. It cannot establish the truth of a claim, detect resource aliases, stop a write or authorize integration.
