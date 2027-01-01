# Hooks and resources

Use hooks for configured host events.
Use resources when a consumer needs one executable or data file without a discoverable skill.

## Hook declarations and effects

`source/hooks/*.hook.json` declares canonical hooks and dependencies.
Files under `source/hooks/codex/` hold each hook in the Codex form.
xchg translates that form into the hook files of Claude Code and GitHub Copilot.
Python helpers own most shared effects.
`source/hooks/pi/adapter.ts` maps them to Pi events.

Software Engineering composes the
[agent conduct context hook](../../source/hooks/agent-conduct-context.hook.json).
It delivers [agent conduct](../../source/instructions/agent-conduct.md) and
[type-driven design](../../source/instructions/type-driven-design.md) on every harness,
then appends the user's private instructions under `## User instructions`.
That file is `$SLOPSENTRAL_USER_INSTRUCTIONS`, otherwise
`$XDG_CONFIG_HOME/slopsentral/instructions.md`, otherwise
`~/.config/slopsentral/instructions.md`. A missing file adds nothing.
A file larger than 8 KiB, or not UTF-8, is skipped with a visible warning.

The whole context is one string of at most 10,000 UTF-8 bytes.
This limit satisfies the cap of each host that runs the hook:

- [Claude Code](https://code.claude.com/docs/en/hooks#json-output) delivers
  at most 10,000 characters.
  Text never has more characters, counted in UTF-16 units, than UTF-8 bytes.
- [Codex](https://developers.openai.com/codex/hooks) delivers about 2,500 tokens by default.
  The delivery test counts 4 bytes per token.

Over its cap, a host gives the model a preview of the text.
A user file that would cross the limit is skipped whole, and the warning
names `CONTEXT_OVER_LIMIT`. The text is never truncated.
[The delivery test](../../tools/tests/instruction-delivery.test.mjs) runs the hook
with a 2,500-character personal file and checks each host's documented cap.
Token cost is a review choice: the test sets no other size budget.

Claude Code, Codex, and GitHub Copilot run the
[context helper](../../source/hooks/inject-instruction-context.py) at `SessionStart`.
Pi and Amp load the same text in process through
[the shared loader](../../source/hooks/pi/instruction-context.mjs). A projected
`instructions/context.json` tells the loader that the plugin includes the user file.
[The conformance test](../../tools/python_checks/test_instruction_context_conformance.py)
requires both paths to produce identical context and warnings.
The host owns event delivery and context consumption.
Helper output alone cannot prove that a model used those instructions.

The [generated edit guard](../../source/hooks/generated-edit-guard.py) denies a
file edit to a generated output. Git attributes are its only signal: a file is
generated when `git check-attr` reports `linguist-generated` as set or `true`.
The denial names the `generator` attribute when the repository sets one, such as
`/install.sh linguist-generated generator=installer`. The guard never reads file
contents. A path outside any Git repository stays editable. Inside a repository,
an attribute that the guard cannot read denies the edit. The guard runs
automatically in Claude Code and needs an explicit opt-in for Codex.

Software Engineering selects the context and generated edit hooks.
The other plugins select no hooks.
A standalone hook declaration does not imply automatic installation.

## Output forms by host

Each host reads the session start context in its own form.
The context helper prints the form of the host that started it:

| Host | Context at session start | Denial before a tool runs |
| --- | --- | --- |
| Claude Code | `hookSpecificOutput.additionalContext` | `hookSpecificOutput.permissionDecision` |
| Codex | `hookSpecificOutput.additionalContext` | `hookSpecificOutput.permissionDecision` |
| GitHub Copilot | top-level `additionalContext` | `hookSpecificOutput.permissionDecision` |

These forms come from the [Claude Code](https://code.claude.com/docs/en/hooks),
[Codex](https://developers.openai.com/codex/hooks), and
[GitHub Copilot](https://docs.github.com/en/copilot/reference/hooks-reference) pages,
and from the code of Claude Code 2.1.337, Codex 0.180.0, and Copilot CLI 1.0.129.
The code confirms these three facts:

- Codex rejects a session start object that has an unknown top-level key.
- Copilot ignores `hookSpecificOutput` at session start.
- Copilot reads the nested denial when the hook file names the event `PreToolUse`.

The helper identifies the host from the event that it receives.
An event with `transcript_path` comes from Claude Code or Codex, whatever else it holds.
An event without that key and with a `timestamp` string comes from Copilot.
An event with neither fails as `UNKNOWN_HOST`.
The helper supports the hook file that Slopsentral publishes for Copilot, which names events in
PascalCase, such as `SessionStart`.

The helper accepts each session source that a host documents, and delivers the same context for all.
Claude Code and Codex send `startup`, `resume`, `clear`, `compact`, and `fork`.
Copilot sends `startup`, `resume`, and `new`.
Any other source fails as `INVALID_EVENT`.

A failed context hook names its failure code:

- For Claude Code and Codex, the helper prints `continue: false` with the reason and exits with 0.
  Both hosts document `continue: false` as a stop.
- For Copilot, the helper prints the reason on stderr and exits with 2.
  Copilot shows the reason to the user, and the session continues without the policy.
- Before the host is known, the helper prints the `continue: false` object and exits with 0.
  It also prints the reason on stderr.
  Copilot ignores the object, so the session continues without the policy, and Copilot may show no message.

The helper accepts an event of at most 16 MiB,
which leaves room for the first prompt that Copilot includes.
A larger event fails as `EVENT_TOO_LARGE` before the host is known.

For Copilot, the warning about a skipped user file goes to stderr.

## Native adapters

Pi maps canonical hooks to `before_agent_start`, `tool_call`, and `agent_before_settle`.
Slopsentral hooks start off in Pi. Use `/hooks` to select them.
Its adapter preserves earlier extension messages and continuation requests.
Amp supplies turn-start instructions, while its hooks remain reference-only.

Use [Pi setup and recovery](../pi-install.md) for runtime preparation, `/hooks` controls, and event failures.
The [projection runbook](../pkl-projection.md) defines other provider limits.

## Turn optional hooks on or off in Codex

The Codex plugin registers the Software Engineering context hook.
The generated edit guard needs an explicit opt-in.
Its source declaration sets `codexActivation` to `opt-in`. The plugin includes its files for manual setup.

To turn on the guard, copy the event group from its [definition](../../source/hooks/codex/generated-edit-guard.hooks.json) into your user or project `hooks.json`.
Find the script under `source/hooks/` in a Slopsentral checkout.
Replace its relative path in the command with a quoted absolute path.
Keep the existing command options and other entries in `hooks.json`.
In Codex, open `/hooks` and review the entry you added.

To turn an entry off, use `/hooks` in the CLI or **Settings > Hooks** in the desktop app.
After an upgrade, examine user, project, and plugin entries from older installs.
If the same hook appears under several sources, turn off each unwanted entry.
See the [Codex hook guide](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks).

## Resources

A `RESOURCE` reference names one regular file and its resource dependencies.
Supported locations include a skill's `scripts/` or `assets/`, and `source/schemas/`.
A plugin selects resources directly, or a primitive selects them through `dependsOn`.

The [resource contract](../../source/schemas/primitives/resource-reference.schema.json) rejects unsupported external shapes.
Graph admission also rejects directories, symlinks, skill entry points, conflicting definitions, and dependency cycles.
Resource dependencies contain resources only.

For example, the Pkl helper resource depends on its adjacent lock.
The consumer gets both files without a second skill entry point.
[Workflow resources](../workflow-resources.md) supplies the full declaration and focused proof.

## Change evidence

Run the helper's focused tests and the source graph gate after a hook change.
After an adapter change, exercise that adapter's actual event path.
Use a rejection case for missing dependencies or invalid input.
Keep adapter results separate from native host evidence.
The [contribution guide](contribute.md#choose-the-smallest-gate) lists repository commands.
