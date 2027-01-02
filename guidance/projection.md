# Project a provider package

The projector turns canonical source references into complete provider packages.
The source graph validator checks plugin composition first.
Slopsentral admits the source and translates it, and [xchg](https://github.com/amichne/xchg)
writes the packages for Codex, GitHub Copilot, Amp, Claude Code, and Pi.
Authored source stays under `source/`. Generated trees and installed caches remain consumers.

## Admit, translate, write

[The project command](../tools/xchg_project.py) does these steps:

1. Refuse an output path that exists or that is inside the source repository.
2. Copy the regular files below `source/`, with their modes, to a private workspace.
3. Validate the graph against that copy.
4. Read the repository again, and stop if a file changed during admission.
5. Translate the graph into one xchg IR, which is the same for every harness.
6. Run the pinned xchg, which writes the complete tree in one step.

[Source admission](../tools/source_admission.py) owns steps 2 to 4.
It stops with one of these codes:

| Code | Cause |
| --- | --- |
| `UNSAFE_PATH` | `source/` is a link or not a directory, or holds a link or a non-regular file. |
| `SOURCE_REJECTED` | The graph, a name, or the current evidence is not valid. |
| `UNSUPPORTED_SOURCE` | The graph names a source that is not local to the repository. |
| `INPUT_CHANGED` | A source or evidence file changed during admission. |

Missing assets, conflicting identities, and cycles stop the run before xchg starts.
xchg writes to a staging directory beside the output and renames it, so a failed run leaves no
part of a tree, and one of two competing runs publishes.

## Runtime and commands

Use a Git checkout with a resolvable HEAD.
Source graph validation requires Node.js 22.22.0 or later and the locked npm dependencies.
The projection does not use Pkl.

```sh
npm ci --ignore-scripts
out="$(mktemp -d)"
python3 tools/xchg_project.py --source . --harness codex --out "$out/codex"
python3 tools/xchg_project.py --source . --harness github-copilot --out "$out/github-copilot"
python3 tools/xchg_project.py --source . --harness amp --out "$out/amp"
python3 tools/xchg_project.py --source . --harness pi --out "$out/pi"
python3 tools/xchg_project.py --source . --harness claude --out "$out/claude"
```

Use fresh output paths outside the checkout with existing parent directories.
The command checks the path before it writes, and it follows links and `..` in its parent.
An existing path or link fails with `OUTPUT_EXISTS`.
A path inside the source repository fails with `OUTPUT_INSIDE_SOURCE`.
The output contains the provider tree beneath that path.
On success, the command emits `XCHG_PROJECTED` on stdout.
On failure, it emits one `XCHG_FAILED` object with a message on stderr and exits with status 1.
Such a failure is a source that is not a directory, a rejected source, a refused output path,
or an error from the file system, Git, or xchg.
An invalid invocation prints only its usage on stderr and exits with status 2.

## Determinism and provenance

Inputs include frozen bytes and modes, HEAD commit time, and the xchg commit in
[the pin](../tools/xchg.json).
Identical inputs produce identical payload bytes and modes.
Current time and temporary directory names do not enter output.

xchg writes `xchg-lock.json`, which records the digest of each file in each plugin.
Its `provenance` holds `generatedAt`, which is the HEAD commit time, and `sourceDigest`.
`sourceDigest` is a hash of the source tree: the sorted relative paths and the source bytes,
separated by NUL bytes. Git does not know this value.
Admission excludes named output and cache directories plus `.pyc` files.
Source symlinks and non-regular files fail admission.
A digest proves byte agreement. It does not prove host discovery or instruction use.

## xchg and the Slopsentral policy

xchg owns host layouts, manifests, payload copies, hook-format translation,
entrypoints, and the lock. Slopsentral keeps the source graph and its policy.
[The IR emitter](../tools/xchg_ir.py) turns the frozen graph into an
xchg IR, schema version 9. Every harness gets its tree from this one document. It takes each skill's `invocation`
and `governs` from the skill's `skill.json`, and it rejects a missing or malformed
file by its path. It gives every host the authored bindings of each hook unread.
xchg writes the hook file that the host reads, or reports that the host runs no hook.
The emitter refuses a hook that two plugins select, because one Pi package installs every plugin.

The authored files below `source/hooks/amp/` have a use on Amp only: the instruction loader and `context.json`.
Their entries in the IR name that host, and xchg gives them to no other.
For Pi, the IR says with `FROM_HOOKS` that the context hook delivers the instructions.
The extension of xchg then does not add each of them a second time.

Each `plugin.json` states a `homepage` and a `presentation`: the display name, category, brand color,
default prompts, and the links to the privacy policy and the terms. The emitter copies both unread.
xchg refuses a field that its IR does not have. It writes each value for the hosts that show it, and
reports the others as `DROPPED`. Only Codex shows the color, the prompts, and the two links.
The entry of a skill in the `skills` of its plugin can also have a `presentation`, which only Codex shows.

The IR states the description, tools, model, preloaded skills and app connectors of each agent.
An app connector gives a session the tools of a service, such as GitHub.
The IR turns app connectors off for each agent with a `delegation` role. For every other agent, the host decides.
An agent without a `delegation` role keeps its authored file.
For Claude Code and GitHub Copilot, xchg gets the authored file of every agent and writes the header of an agent with a role from these facts.
The `tools` line there holds the limit of the role.
For Codex, xchg also gets every authored file. It writes one `<agent>.agent.toml` for each agent in place of the Markdown file.
That file has the keys `name`, `description` and `developer_instructions`.
For an agent with a role, it also has the table `[features]` with `apps = false`.
Codex CLI 0.180.0 registers a file with this table, and a start of the role carries its instructions.
No run has measured the effect of the key on the tools of an app connector.
For Pi, xchg gets every authored file too. It writes each agent as the prompt `slopsentral-<agent>`, which ends with `$ARGUMENTS` for the text that the user types.
For an agent with a role, it also writes the child profile `subagents/<agent>.md` and registers it under `pi-subagents` in `package.json`.
The `tools` line of the profile holds the limit of the role, and its `skills` line names the preloaded skills.
Amp gets the authored file.
For Codex and Amp, xchg reports the tool limit of each role as `DROPPED`. For Pi, it reports the same for the prompt, which runs with every tool of the session.
Claude Code, GitHub Copilot, Amp and Pi have no field for app connectors, so no file for them states this.
No run has measured what the tool list of a role file does to the tools of a connector there.

The Pi tree holds `xchg-lock.json`, which records per-file digests.
[The Pi packager](../tools/package_pi.py) archives that tree with its lock, and
[native setup](../tools/setup-pi.mts) checks the archive against the lock.

## Check xchg's findings

[The xchg check](../tools/xchg_check.py) projects every host and reads each tree again.
Its report type is `FINDINGS_MATCHED` when the findings are the expected ones.

The run prints xchg's findings: every value a host cannot hold.
xchg reports the Codex `statusMessage` field that Copilot drops.
An authored hook sets no context limit, so Codex applies its default threshold of 2,500 tokens
to delivered context.
A `DERIVED` finding whose subject is a kind and a path, such as `HOOKS hooks/hooks.json`, names a
stored file that the host activates because of its location. The source graph does not register that file.
If you did not intend the activation, correct the source. No harness has such a finding now.

The run passes the tree of every host to `xchg check`.
The check reads the tree, projects it to the same host, and requires an identical IR.
`CHECK_FINDINGS` lists the exact finding codes of each tree.
Another list ends the run with `CHECK_CHANGED`, and a rejection ends it with `CHECK_FAILED`.
All five lists are empty. A new host needs a list, and no host can be left out.

A value that a host cannot hold leaves a valid tree, so `xchg check` cannot show the loss.
Five tables list every finding of the projection, for each host. Each finding has one kind, and its kind selects the table.
A finding that is new, missing, or changed ends the run, and the report prints the missing and the unexpected findings of each host.
When more than one table differs, the report type names the first one in this order, and each has its own field:

| Table | Findings | Report type | Field |
| --- | --- | --- | --- |
| `HOOK_FINDINGS` | Hooks | `HOOK_FINDINGS_CHANGED` | `changedHooks` |
| `PRELOAD_FINDINGS` | The skills that an agent preloads | `PRELOAD_FINDINGS_CHANGED` | `changedPreloads` |
| `AGENT_FINDINGS` | Every other finding about an agent | `AGENT_FINDINGS_CHANGED` | `changedAgents` |
| `ELSEWHERE_FINDINGS` | Each value that the IR states for Amp or Pi alone | `ELSEWHERE_FINDINGS_CHANGED` | `changedElsewhere` |
| `OTHER_FINDINGS` | All the rest | `OTHER_FINDINGS_CHANGED` | `changedOthers` |

The tables are code, so no generator can accept a lost value.
A change to an agent, an instruction, or the catalog can change a finding. State the new finding in its table in the same change.

`HOOK_FINDINGS` lists every finding that names a hook, for each host.
Edit it only after you compare the hook files that the host gets before and after the change.
Amp has one `DROPPED` finding for each of the three hooks.
It loads the instructions of the context hook in process, and it has nothing in place of the other two.
Pi has one `UNSUPPORTED` finding. A child of an agent from another package can run without the hooks.
These `REWRITTEN` findings are accepted:

| Host | Finding | Effect |
| --- | --- | --- |
| Copilot | `SOURCES_WIDENED` | The context hook has no matcher, so it runs on every session source. |
| Copilot | `STATUS_NOT_WRITTEN` | Copilot shows no status message for any hook. |
| Pi | `STATUS_NOT_ALWAYS_SHOWN` | Pi shows no status message in its print and JSON modes. |
| Claude Code, Copilot, Pi | `TOOLS_NOT_PROVEN` | The guard and the skill route get the host's own matcher for file edits and for shell commands. In Claude Code and Pi, the matcher `Bash` leaves out the PowerShell tool. |
| Copilot | `FAILURE_BLOCKS` | Copilot refuses the tool call when the guard or the skill route exits with status 1, or when `uv` is absent. Codex runs the tool. xchg measured this with the shell tool. No run covers a timeout or a signal. |
| Pi | `FAILURE_BLOCKS` | Pi refuses the tool call when the guard or the skill route exits with status 1, runs out of time, is stopped, or has no `uv`. |
| Claude Code | `FAILURE_NOT_MEASURED` | The same two failures let the tool run, as on Codex. No run covers a timeout or a signal. |

`PRELOAD_FINDINGS` lists every finding that names the [preloaded skills](procedures.md#preloaded-skills) of an agent, for each host.
Codex and Amp have one `DROPPED` finding for each agent with a list.
Claude Code and GitHub Copilot have none, because the agent file states the list there.
Pi has one `DROPPED` finding for the prompt of each agent with a list, and one `UNSUPPORTED` finding for its child profile.
The profile names the skills, and the agent must read their texts itself.

`AGENT_FINDINGS` has three findings for Claude Code and for GitHub Copilot for each agent with a role:

| Finding | Effect |
| --- | --- |
| `REWRITTEN` | xchg wrote the header, because the authored file has no `tools` line. |
| `DROPPED` | The header has no `delegation` key. No host reads this key, and the `tools` line holds its tool limit. |
| `DROPPED` | The header does not turn app connectors off, because xchg knows no field for that. |

Amp and Pi have the same `DROPPED` finding for app connectors.
Pi also has one `REWRITTEN` finding for each prompt and each child profile, and one `DROPPED` finding for the tool limit of each agent with a role, because its prompt has no field for tools.
A `DROPPED` finding for a tool of a child profile is a defect. Do not state it in the table.
Codex has the same `DROPPED` finding for `delegation`, and one for the tool limit of each agent with a role, because its file has no key for tools.
Codex also has one `REFERENCE_ONLY` finding for each agent. Codex registers no agent from a plugin, so [the installer puts the file in the Codex home](procedures.md#named-codex-roles).

For Claude Code and GitHub Copilot, a finding that an agent loses its tools, its skills, or its description is a defect. Do not state it in the table.

Each plugin in a published tree needs its own directory. xchg rejects a tree with `UNSAFE_PATH`
when two catalog entries share a directory, or when one plugin is inside another.
The emitter names each output directory after its plugin, so an output directory has one plugin.

```sh
python3 tools/toolchain.py run -- python3 tools/xchg_check.py
```

[The pin](../tools/xchg.json) names an xchg commit. The first run
fetches that commit into the user cache with Git. Concurrent first runs are safe:
each run fetches into its own directory and publishes it with one rename.
A killed run can leave a `<commit>.*` directory in `slopsentral/xchg` in that cache. Later runs
ignore it, so remove it when no run is active.

A cached checkout is used only when its HEAD is the pin and Git finds no changed or untracked file in it.
Otherwise the run stops with `CACHE_NOT_PINNED` and names the directory.
It does not replace the directory, because another run can be using it. Remove it to fetch the pin again.

Set `XCHG_HOME` to a local checkout to test an unpinned change. The project command and the
xchg check name the xchg that ran in the `xchg` field of their JSON reports:

| `xchg.type` | Other fields | Meaning |
| --- | --- | --- |
| `PINNED` | `commit` | The cached checkout of the pin ran. |
| `OVERRIDE` | `directory`, `head` | The repository in `XCHG_HOME` ran. Its files can differ from the commit in `head`. |
| `OVERRIDE_WITHOUT_COMMIT` | `directory` | `XCHG_HOME` is not the root of a Git repository, so no commit identifies it. |

A failure report has no `xchg` field when the run stopped before it had a checkout.

## Compatibility and supported scope

xchg supports `codex`, `github-copilot`, `amp`, `claude`, and `pi`.
Only local marketplace assets are supported.
Remote resolution and provider overrides stop projection until their typed implementation exists.
A new shape needs accepted and rejected cases before distribution.

[Projection tests](../tools/tests/xchg-projection.test.mjs) exercise repeated output, copied
bytes, modes, and competing writers.
[Manifest tests](../tools/python_checks/test_published_manifests.py) hold the manifest
values that each host reads.
[Provider fixtures](../tools/tests/projection-workflow-contract.test.mjs) preserve publication relationships.
These are generated-package results. Native host behavior needs separate evidence.

[Publish Harnesses](../.github/workflows/publish-harnesses.yml) updates Codex and Copilot trees together on `main` and their provider branches.
Amp publishes only to `harness/amp`.
Claude Code publishes to `harness/claude`.
[The marketplace command](../tools/claude_marketplace.py) writes the `.claude-plugin` directory on `main` with the pinned xchg.
It comes from the IR of the Claude bundles. xchg gives each entry the directory of its bundle on `harness/claude`.
This directory is committed with its source, so its lock has no `provenance` and lists no plugin.
After a change of a plugin description, its `presentation`, the plugin list, or the pin, write it with
`python3 tools/toolchain.py run -- uv run --locked tools/generated.py --write claude-marketplace`.
[Stable releases](releases.md) keep immutable provider archives.
Local projection grants no publication authority.

## Claude Code native plugins

The marketplace manifest is `.claude-plugin/marketplace.json`. Each entry points to a bundle under `plugins/`.
Claude discovers each bundle’s skills and Markdown agents through its native directory layout.
xchg writes every hook of a plugin into the bundle's `hooks/hooks.json`.
Software Engineering registers three: the agent conduct context hook at `SessionStart`, and the generated edit guard and the [skill route](hooks.md#skill-route) at `PreToolUse`.
The matcher of both for a file edit in Claude Code is `Edit|Write|NotebookEdit`. The skill route also has the matcher `Bash`.
Each command names its script through `$CLAUDE_PLUGIN_ROOT`.
The bundle has no other hook file.

To test a local projection, run `claude plugin validate /tmp/claude-new --strict`.
Validate each bundle under `/tmp/claude-new/plugins` with the same command.
The [marketplace guide](../docs/cli-install.md) gives the installation commands.

## Amp native plugins

Amp output contains `.amp/plugins/<plugin>/index.js` plus complete skills, scripts, references, and instructions.
Use the [Slopsentral command](../docs/cli-install.md) for managed system installation from a stable archive.
For manual project installation, copy complete selected bundles into `.amp/plugins/` without replacing existing directories.
Do not install only `index.js`.

A provider-branch checkout supplies another prebuilt source:

```sh
git clone --single-branch --branch harness/amp https://github.com/amichne/slopsentral.git /tmp/slopsentral-amp-published
git -C /tmp/slopsentral-amp-published rev-parse HEAD
git -C /tmp/slopsentral-amp-published log -1 --format=%B
```

Record its revision and `Source-Commit` trailer.
Choose one installation scope before a copy.

### Updates and rollback

For managed links, use the command's explicit update or removal operation.
The command rejects edited installed files and foreign destinations.

For manual copies, get the replacement in a fresh directory.
Stop affected Amp sessions before replacement.
Move old bundles outside every plugin discovery root.
Copy complete replacements into vacant destinations and keep unrelated plugins.
Reload Amp and inspect `amp plugins list` plus each selected bundle's qualified skill.
If discovery fails, stop the affected sessions before restoration.
Restore the saved bundle and reload Amp.

Manual replacement is not atomic and `amp plugins update` does not update copied directories.
Commands still need their declared tools and dependencies.

### Capability and evidence limits

xchg writes `index.js`, which registers the skills and supplies the instructions.

| Capability | Amp behavior |
| --- | --- |
| Skills | Native registration with complete resources |
| Instructions | `agent.start` context on every turn |
| Agents, MCP | Reference material only |
| Hooks | None runs, and no hook file ships |
| Workflow profiles | Unsupported |

Missing instruction files stop initialization before skill registration.
A skill that two plugins carry appears under two bundle-qualified names with the same source.
Package context grants no authority.

Amp adds interpreter guidance to a successful skill load when the skill bundles
scripts. The packaged skill keeps its canonical bytes.
The turn-start event supplies the canonical instructions for the plugin.

`python3 tools/toolchain.py run -- uv run --locked tools/verify_marketplaces.py` exercises Codex, Copilot, and Amp adapters and installed scripts.
For optional native Amp discovery, select `AMP_BIN`:

```sh
AMP_BIN="$(command -v amp)" node --test tools/tests/amp-projection.test.mjs
```

CI runs adapter tests. The selected Amp executable also exercises native skill
discovery and the turn-start event. The helper test removes execute permissions
in a disposable copy and invokes the declared interpreter.
Neither result measures model routing or instruction adherence.
Use the [Pi guide](pi.md) for its package, hooks, and setup.

## Repository ownership

When changing provider output or its publication path, preserve these source boundaries:

- `source/adaptable.marketplace.json` is the provider-neutral marketplace source
  for `slopsentral`.
- `source/plugins/*/plugin.json` composes primitives by reference. Do not copy
  primitive payloads into plugin folders.
- `source/skills`, `source/agents`, `source/hooks`, `source/concepts`,
  `source/profiles`, `source/evals`, `source/schemas`, and `tools` are
  canonical authored roots.
- Generated provider output is published on `main` under `.agents/plugins`
  (Codex) and `.github/plugin` (GitHub Copilot), and on the corresponding
  `harness/codex` and `harness/github-copilot` branches.
- Regenerate these trees from validated authored source with the project command;
  never hand-edit them. Publication updates both trees on `main` in one commit and
  preserves all authored files.
- Installed caches under `~/.codex/plugins/cache` are consumers, never source.
- Amp directory plugins project into `.amp/plugins`. xchg owns skill registration
  and turn-start instructions. Agents and MCP
  configuration remain reference-only, no hook runs, and workflow profiles are
  unsupported.
  `Publish Harnesses` publishes Amp only to `harness/amp`, not `main`, so an
  authored checkout does not start every bundle.
