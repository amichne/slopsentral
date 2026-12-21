# Optional wave check

Use Node 18+ from the skill directory. Plan one summary ID per criterion and target. Use new IDs if the decision or assignment changes. Include only ready assignments in one plan. Replan dependent work after accepting inputs. Supply actual revisions and artifact identities where known.

```json
{"base":"revision","decision":"fixed rule and exclusions","reserved":["shared/file"],"reservedResources":["integration install"],"tracks":[
  {"id":"A","role":"impact-scout","result":"Trace consumers of X","target":"revision","write":[],"resources":[],"check":"Locate the producer and first external reader."}
]}
```

Run `node scripts/wave.mjs plan.json` before dispatch. The output quotes each ID, path and resource as a JSON string. Unquoted `none` means an empty list. Send each agent the common header, its section, relevant sources, working location and the return instructions.

Assign only literal relative paths. A directory includes descendants. The checker flags case and Unicode normalization collisions conservatively and requires exact spelling in reports. Give the same mutable resource the same exact label in all briefs. Set the optional `reservedResources` list to keep the parent's installation, shared process or other resource out of worker assignments.

The checker accepts one summary report per ID. The parent keeps the detailed observation rows, including conflicting results or targets, and keeps unresolved criteria open.

Copy each summary into a separate JSON file. Bind evidence to the actual tested target. Include the command, exact patch identity, observation and limits in evidence. Use `passed`, `failed`, `skipped`, `not run` or `blocked`. Never invent evidence or a target to match the plan.

```json
{"id":"A","base":"revision","target":"revision","status":"blocked","changed":[],"evidence":"The consumer repository was unavailable. Ask its owner for the pinned source."}
```

Run `node scripts/wave.mjs plan.json A.json` with all available reports. With reports, exit 1 means missing, nonpassing or mismatched evidence. Exit 2 indicates invalid input or a scope conflict. Exit 0 means the declarations passed these checks. It cannot establish the truth of a claim, inspect the checkout, resolve links, detect resource aliases, stop a write or authorize integration. Compare the real diff and review proof separately.
