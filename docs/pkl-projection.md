# Project a provider package

A projector turns canonical source references into complete provider packages.
The source graph validator checks plugin composition first.
xchg projects Codex, GitHub Copilot, Amp, and Claude Code. The Pkl projector projects Pi.
In the Pkl projector, Pkl defines provider manifests and copy plans.
Python runs Pkl, copies frozen assets, hashes projected files, and stages the output.
Authored source stays under `source/`. Generated trees and installed caches remain consumers.

## Evaluate, seal, publish

The Pkl projector does these steps:

1. Freeze regular source bytes and modes.
2. Examine the graph and resolve each plugin's dependency closure against those bytes.
3. Parse normalized input with `Decode.pkl` and `Schema.pkl`.
4. Evaluate `Project.pkl` for the provider manifests and copy plan.
5. Materialize payloads in memory and compute their digests.
6. Evaluate Pkl again with those digests to seal references.
7. Make sure that sealing preserves payloads and source evidence remains unchanged.
8. Write a complete sibling staging tree.
9. Publish the tree with an atomic operation that rejects an existing destination.

Missing assets, conflicting identities, cycles, incomplete plans, and changed inputs stop projection.
A failed publication removes only its owned staging directory.
Concurrent writers cannot replace a published tree.

The evaluator uses an isolated copy of versioned Pkl models.
Its allowlists permit the frozen input and explicit properties.
It cannot read ambient environment variables or remote modules.
The evaluator uses a 60-second limit and downloads no runtime.

The [native publication adapter](../tools/projection/publish_directory.py) uses `renamex_np` with `RENAME_EXCL` on macOS.
Linux uses `renameat2` with `RENAME_NOREPLACE`.
Unsupported systems or filesystems reject publication. No replacement fallback exists.

## Runtime and commands

Use a Git checkout with a resolvable HEAD.
The Python projector requires Pkl 0.32.0. xchg does not use Pkl. Source graph validation requires Node.js 22.22.0 or later and the locked npm dependencies.
[The toolchain manifest](../tools/toolchain.json) pins each platform's Pkl asset and digest.
Fetch the pinned evaluator and pass its path to the Pkl projector.

```sh
npm ci --ignore-scripts
python3 tools/toolchain.py fetch pkl
export PKL_BIN="$(python3 tools/toolchain.py path pkl)"
out="$(mktemp -d)"
python3 tools/xchg_project.py --source . --harness codex --out "$out/codex"
python3 tools/xchg_project.py --source . --harness github-copilot --out "$out/github-copilot"
python3 tools/xchg_project.py --source . --harness amp --out "$out/amp"
python3 tools/project_marketplaces.py --source . --harness pi --out "$out/pi"
python3 tools/xchg_project.py --source . --harness claude --out "$out/claude"
```

Use fresh output paths outside the checkout with existing parent directories.
Both projectors check the path before they write, and they follow links and `..` in its parent.
An existing path or link fails with `OUTPUT_EXISTS`.
For a path inside the source repository, the Pkl projector reports `UNSAFE_PATH`.
xchg reports `OUTPUT_INSIDE_SOURCE`.
The output contains the provider tree beneath that path.
On success, the Pkl projector emits `PROJECTED` on stdout, and xchg emits `XCHG_PROJECTED`.
On failure, the Pkl projector emits `PROJECTION_REJECTED` with a finite stage and code on stderr.
On failure, xchg emits one `XCHG_FAILED` object with a message on stderr and exits with status 1.
Such a failure is a source that is not a directory, a rejected source, a refused output path,
or an error from the file system, Git, or xchg.
An invalid xchg invocation prints only its usage on stderr and exits with status 2.
Pkl diagnostics name a known model location or `EVALUATION_FAILED`, without source payloads or raw process logs.

## Determinism and provenance

Inputs include frozen bytes and modes, HEAD commit time, versioned models, and the pinned evaluator.
For xchg, the commit in [the pin](../tools/xchg.json) takes the place of the models and evaluator.
Identical inputs produce identical payload bytes and modes.
Current time and temporary directory names do not enter output.

The Pkl projector writes `marketplace-lock.json`, which records projected hashes and `generatedAt`.
Its `sourceSha` is a canonical source-tree hash, not a Git commit ID.
It includes sorted relative paths and source bytes separated by NUL bytes.
xchg writes `xchg-lock.json`, which records the digest of each file in each plugin.
Its `provenance` holds the same source hash as `sourceDigest`, and `generatedAt`.
The projector excludes named output and cache directories plus `.pyc` files.
Source symlinks and non-regular files fail admission.
A digest proves byte agreement. It does not prove host discovery or instruction use.

## xchg migration

[xchg](https://github.com/amichne/xchg) is replacing the Pkl projector.
xchg owns host layouts, manifests, payload copies, hook-format translation,
entrypoints, and the lock. Slopsentral keeps the source graph and its policy.
[The IR emitter](../tools/xchg_ir.py) turns the frozen graph into an
xchg IR, schema version 2, for each harness. It takes each skill's `invocation`
and `governs` from the skill's `skill.json`, and it rejects a missing or malformed
file by its path. It writes Slopsentral's policy files beside the
graph: hook adapters, hook metadata, `AGENTS.md`, agent TOML, and Amp
capabilities. The hook adapters keep the authored Codex form. For Claude Code and
GitHub Copilot, xchg translates them into the hook file that the host reads.

xchg publishes Codex, GitHub Copilot, Amp, and Claude Code through
[the project command](../tools/xchg_project.py).
The Pkl projector still publishes Pi.
[The shadow check](../tools/xchg_shadow.py) projects Pi both ways
and compares the trees. JSON files are compared as values.
[The baseline](../tools/xchg-shadow.json) lists the accepted differences, and
CI fails when the observed set changes in either direction:

- xchg writes `xchg-lock.json` instead of `marketplace-lock.json`.
- xchg omits the empty root `AGENTS.md` and `native-inventory.json`.
  The lock records per-file digests in place of the inventory.
  [The Pi packager](../tools/package_pi.py) writes both files into the release archive.
- Pi hook files hold the commands its runtime receives, without `$PLUGIN_ROOT`.

The run also prints xchg's findings: every value a host cannot hold.
xchg reports the Codex `statusMessage` field that Copilot and Pi drop.
The Pkl projector drops it for Pi without a report.
An authored hook sets no context limit, so Codex applies its default threshold of 2,500 tokens
to delivered context.
A `DERIVED` finding whose subject is a kind and a path, such as `HOOKS hooks/hooks.json`, names a
stored file that the host activates because of its location. The source graph does not register that file.
If you did not intend the activation, correct the source. No harness has such a finding now.

The run also passes the published tree of every host to `xchg check`: the Pkl tree of Pi, and the
trees that xchg projects for Codex, GitHub Copilot, Amp, and Claude Code.
The check reads the tree, projects it to the same host, and requires an identical IR.
`CHECK_FINDINGS` in the shadow check lists the exact finding codes of each tree.
Another list or a rejection fails the run, and `--update-baseline` does not change that list.
All five lists are empty. A new host needs a list, and no host can be left out.

A hook that a host cannot hold leaves a valid tree, so `xchg check` cannot show the loss.
`HOOK_FINDINGS` in the shadow check lists every finding that names a hook, for each host.
Another set of findings ends the run with `HOOK_FINDINGS_CHANGED`, and `changedHooks` prints
the missing and the unexpected findings.
The table is code because `--update-baseline` could accept a lost hook in a regenerated file.
Edit it only after you compare the hook files that the host gets before and after the change.
The table has no `DROPPED` finding. These `REWRITTEN` findings are accepted:

| Host | Finding | Effect |
| --- | --- | --- |
| Copilot | `SOURCES_WIDENED` | The context hook has no matcher, so it runs on every session source. |
| Copilot | `STATUS_NOT_WRITTEN` | Copilot shows no status message for either hook. |
| Claude Code, Copilot | `TOOLS_NOT_PROVEN` | The guard gets the host's own matcher for file edits. |
| Claude Code | `${PLUGIN_ROOT} -> ${CLAUDE_PLUGIN_ROOT}` | A reference copy names Claude's root. |
| Claude Code, Copilot | Merged or translated files | The host gets one hook document. |

Each plugin in a published tree needs its own directory. xchg rejects a tree with `UNSAFE_PATH`
when two catalog entries share a directory, or when one plugin is inside another.
Both projectors name each output directory after its plugin, so an output directory has one plugin.

```sh
python3 tools/toolchain.py run -- python3 tools/xchg_shadow.py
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
shadow check name the xchg that ran in the `xchg` field of their JSON reports:

| `xchg.type` | Other fields | Meaning |
| --- | --- | --- |
| `PINNED` | `commit` | The cached checkout of the pin ran. |
| `OVERRIDE` | `directory`, `head` | The repository in `XCHG_HOME` ran. Its files can differ from the commit in `head`. |
| `OVERRIDE_WITHOUT_COMMIT` | `directory` | `XCHG_HOME` is not the root of a Git repository, so no commit identifies it. |

A failure report has no `xchg` field when the run stopped before it had a checkout.

`--update-baseline` rewrites the baseline after a reviewed change.

## Compatibility and supported scope

The Pkl projector supports `pi`; xchg supports `codex`, `github-copilot`, `amp`, and `claude`.
Only local marketplace assets are supported.
Remote resolution and provider overrides stop projection until their typed implementation exists.
A new shape needs accepted and rejected cases before distribution.

[Projection tests](../tools/tests/pkl-projection.test.mjs) exercise repeated output, copied bytes, modes, changed inputs, and competing writers.
[Provider fixtures](../tools/tests/projection-workflow-contract.test.mjs) preserve publication relationships.
These are generated-package results. Native host behavior needs separate evidence.
Historical projector comparisons remain in Git history rather than current qualification claims.

[Publish Harnesses](../.github/workflows/publish-harnesses.yml) updates Codex and Copilot trees together on `main` and their provider branches.
Amp publishes only to `harness/amp`.
Claude Code publishes to `harness/claude`.
`node tools/catalog.mjs --write` writes the `main` catalog that points to those bundles.
[Stable releases](releases.md) keep immutable provider archives.
Local projection grants no publication authority.

## Claude Code native plugins

The marketplace manifest is `.claude-plugin/marketplace.json`. Each entry points to a bundle under `plugins/`.
Claude discovers each bundle’s skills and Markdown agents through its native directory layout.
xchg writes each hook declaration with `claudeActivation: "automatic"` into the bundle's `hooks/hooks.json`.
Software Engineering registers two: the agent conduct context hook at `SessionStart` and the generated edit guard at `PreToolUse`.
The guard's matcher in Claude Code is `Edit|Write|NotebookEdit`.
Each command names its script through `$CLAUDE_PLUGIN_ROOT`.
Every `hooks/<name>.hooks.json` file in the bundle is a reference copy that Claude Code does not load.

To test a local projection, run `claude plugin validate /tmp/claude-new --strict`.
Validate each bundle under `/tmp/claude-new/plugins` with the same command.
The [marketplace guide](agent-marketplaces.md#install-in-claude-code) gives the installation commands.

## Amp native plugins

Amp output contains `.amp/plugins/<plugin>/index.js` plus complete skills, scripts, references, and instructions.
Use the [Slopsentral command](cli-install.md) for managed system installation from a stable archive.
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

[The IR emitter](../tools/xchg_ir.py) owns the declared `capabilities.json`.
xchg writes `index.js`, which registers the skills and supplies the instructions.

| Capability | Amp behavior |
| --- | --- |
| Skills | Native registration with complete resources |
| Instructions | `agent.start` context on every turn |
| Hooks, agents, MCP | Reference material only |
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
Use the [Pi guide](pi-install.md) for its separate native adapter.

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
- Regenerate these trees from validated authored source with the projector that publishes each one;
  never hand-edit them. Publication updates both trees on `main` in one commit and
  preserves all authored files.
- Installed caches under `~/.codex/plugins/cache` are consumers, never source.
- Amp directory plugins project into `.amp/plugins`. xchg owns skill registration
  and turn-start instructions. Hooks, agents, and MCP
  configuration remain reference-only; workflow profiles are unsupported.
  `Publish Harnesses` publishes Amp only to `harness/amp`, not `main`, so an
  authored checkout does not start every bundle.
