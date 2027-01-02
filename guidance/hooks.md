# Hooks and resources

Use hooks for configured host events.
Use resources when a consumer needs one executable or data file without a discoverable skill.

## Hook declarations and effects

`source/hooks/*.hook.json` declares canonical hooks and dependencies.
Its `bindings` state each hook in the form of xchg: an event, a command, and the fields that the event has.
No host form is authored. xchg writes the hook files of Codex, Claude Code, and GitHub Copilot from the bindings,
and it refuses a field that no binding has.
A command names its script as `"$XCHG_PLUGIN_ROOT/hooks/<script>"`, and xchg puts the variable of each host there.
Python helpers own most shared effects.
On Pi, the extension of xchg reads the bindings and runs the commands.

Software Engineering composes the
[agent conduct context hook](../source/hooks/agent-conduct-context.hook.json).
It delivers [agent conduct](../source/instructions/agent-conduct.md) and
[type-driven design](../source/instructions/type-driven-design.md) on every harness,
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
- On Pi, the extension of xchg delivers at most 10,000 characters.

Over its cap, a host gives the model a preview of the text.
A user file that would cross the limit is skipped whole, and the warning
names `CONTEXT_OVER_LIMIT`. The text is never truncated.
[The delivery test](../tools/tests/instruction-delivery.test.mjs) runs the hook
with a 2,500-character personal file and checks each host's documented cap.
Token cost is a review choice: the test sets no other size budget.

Claude Code, Codex, GitHub Copilot, and Pi run the
[context helper](../source/hooks/inject-instruction-context.py) at `SessionStart`.
Amp runs no hook. It loads the same text in process through
[its loader](../source/hooks/amp/instruction-context.mjs). A projected
`instructions/context.json` tells the loader that the plugin includes the user file.
[The conformance test](../tools/python_checks/test_instruction_context_conformance.py)
requires both paths to produce identical context and warnings.
The host owns event delivery and context consumption.
Helper output alone cannot prove that a model used those instructions.

The [generated edit guard](../source/hooks/generated-edit-guard.py) denies a
file edit to a generated output. Git attributes are its only signal: a file is
generated when `git check-attr` reports `linguist-generated` as set or `true`.
The denial names the `generator` attribute when the repository sets one, such as
`/install.sh linguist-generated generator=installer`. The guard never reads file
contents. In a patch, every path that a header names is an edited file, and a move
names two: the old path and the new one. A path outside any Git repository stays editable. Inside a repository,
an attribute that the guard cannot read denies the edit. The guard runs
automatically in Claude Code, Codex, GitHub Copilot, and Pi.

Software Engineering selects the context, generated edit, and skill route hooks.
The other plugins select no hooks.

| Hook | Claude Code | Codex | GitHub Copilot | Pi | Amp |
| --- | --- | --- | --- | --- | --- |
| Agent conduct context | Runs | Runs | Runs | Runs | No hook; the same text loads in process |
| Generated edit guard | Runs | Runs | Runs | Runs | Does not run |
| Skill route | Runs | Runs | Runs | Runs | Does not run |

Pi gets the hooks in `xchg/plugin.json`, which its extension reads.
Amp gets no hook file. It still gets the scripts.
xchg reports a `DROPPED` finding for each hook that does not run there.
[The registration test](../tools/python_checks/test_registered_hooks.py) states which hooks each host gets.

## Skill route

A skill can state in `governs` which edits and commands it has the procedure for.
The [skill route hook](../source/hooks/skill-route.py) runs before each file edit and each shell command.
It reads `governs` from every `skills/<name>/skill.json` in its own plugin.
The first call that matches a skill is denied once, with the name of the skill:

```text
The procedure for this call is in: /software-engineering:pull-request-lifecycle. Read each skill
in this list, then repeat the call. If you have already read them, repeat the call now. This hook
names each skill once, so the repeated call passes.
```

A later call that matches another skill is denied once too.
In one session, each agent can therefore get up to one denial for each skill that has `governs`.

Each host gets the name that it uses for a plugin skill: `/software-engineering:tdd` in Claude Code,
`$software-engineering:tdd` in Codex, and `/tdd` in GitHub Copilot.
Pi gets `/skill:tdd`.
The manifest in the plugin tells the hook which host it serves. On Pi, that file is `xchg/plugin.json`.

An edit is matched by the path of the file from the root of the repository that holds it, whatever the working directory is.
A file that no repository holds matches no skill.
The hook searches for the root in the path as written, so a file that is reached through a link from outside its repository matches no skill either.
Each line of a command is matched on its own.
The hook runs [the search code of xchg](../source/hooks/xchg_governs.py), which
[a generator](../tools/governs_matcher.py) copies from the pinned commit, so the patterns mean the same
to the hook and to xchg.

### What the hook remembers

The hook creates one empty file for each session, agent, and skill before it denies.
The files are in the directory `slopsentral-skill-route-<user id>`, so each user has a separate one.
It is below `$XDG_RUNTIME_DIR` when that is an absolute path to a directory that only the user can write to.
Otherwise it is below the temporary directory of the system.
Their names hold the SHA-256 digest of the session identifier.
The hook uses this directory only when it is not a link, the user owns it, and its mode gives group and others no write permission.
It keeps no files in its own working directory, which Python offers when no temporary directory is usable.
Two equal calls at the same time give one denial.
Delete the directory to make the hook name each skill again.

### When a call passes

The hook denies only after it has created a file for a skill, so it cannot repeat a denial.
In each other case, it prints nothing and exits with 0.
`Passed` in the script lists these cases, such as an event without a session identifier, an invalid `skill.json`,
or a state directory that the hook cannot use.
A module that is missing beside the script and a closed standard output are such cases too.
When the hook cannot write its denial, the file for the skill already exists, so the next call also passes.

The command of the hook exits with another status when the script cannot start or is stopped:

- `uv` is not on `PATH`.
- `uv` is older than the `required-version` in the script.
- `UV_NO_SOURCES` is in the environment. `uv` refuses it together with `--frozen`.
- `UV_LOCKED` is in the environment, and `uv` is 0.11.32. `uv` 0.12.9 ignores that variable.
- `uv` can neither find nor download Python 3.12 or 3.13.
- `uv` cannot write to its cache directory.
- The script or its lock file is missing or damaged.
- A signal, such as an interrupt, ends the process. The hook does not turn this into a passed call.
- For the generated edit guard only: `tool_call.py` is missing beside the script. The guard then exits with 1.

GitHub Copilot and Pi then deny the call, so such a machine loses edits and shell commands there.
Pi also denies a call when the hook runs out of time.

In Codex, the result depends on the exit status.
The [hook page](https://learn.chatgpt.com/docs/hooks#pretooluse) documents status 2 as a denial, with stderr as the reason.

| Cause | Exit status | Documented result in Codex |
| --- | --- | --- |
| `uv` is too old, finds no Python, cannot write to its cache, or misses the script or a valid lock file | 2 | Codex denies the call. |
| `uv` is not on `PATH` | 127 | The page does not state it for this event. |
| `tool_call.py` is missing beside the guard | 1 | The page does not state it for this event. |

With status 2, both hooks deny file edits.
Only the skill route also denies shell commands, because the guard has no `Bash` matcher.
The statuses come from `uv` 0.12.9 on Linux. No test runs these failure cases in Codex.

### Limits

- No host tells a hook which skills are loaded.
  An agent that has already read the skill also gets the denial, and its text says to repeat the call.
- The hook finds the skills of Software Engineering only. A skill of another plugin is never named.
- Codex sends the session identifier of the parent for a subagent.
  Its [hook page](https://learn.chatgpt.com/docs/hooks) documents no agent identifier for this event,
  so a parent and its subagents can share one denial.
- Claude Code and Pi have a separate PowerShell tool, and the hook does not run for it.
- On Pi, a child of an agent from another package can run without the hooks of this one.
- The hook searches the first 16,384 characters of a command, and a line that crosses the limit ends there.
  For a patch, it searches the first paths that have at most that many characters together.
- On Windows, the hook has no directory that it can use and passes every call.
- In a shared temporary directory without `XDG_RUNTIME_DIR`, another user can create the directory with your user id first.
  The hook then passes every call of yours until that directory is gone.

## Output forms by host

Each host reads the session start context in its own form.
The context helper prints the form of the host that started it:

| Host | Context at session start | Denial before a tool runs |
| --- | --- | --- |
| Claude Code | `hookSpecificOutput.additionalContext` | `hookSpecificOutput.permissionDecision` |
| Codex | `hookSpecificOutput.additionalContext` | `hookSpecificOutput.permissionDecision` |
| GitHub Copilot | top-level `additionalContext` | `hookSpecificOutput.permissionDecision` |
| Pi | `hookSpecificOutput.additionalContext` | `hookSpecificOutput.permissionDecision` |

The extension of xchg gives a hook on Pi the payload of Claude Code, and reads the output form of Claude Code.
The other forms come from the [Claude Code](https://code.claude.com/docs/en/hooks),
[Codex](https://developers.openai.com/codex/hooks), and
[GitHub Copilot](https://docs.github.com/en/copilot/reference/hooks-reference) pages,
and from the code of Claude Code 2.1.337, Codex 0.180.0, and Copilot CLI 1.0.129.
The code confirms these three facts:

- Codex rejects a session start object that has an unknown top-level key.
- Copilot ignores `hookSpecificOutput` at session start.
- Copilot reads the nested denial when the hook file names the event `PreToolUse`.

The helper identifies the host from the event that it receives.
An event with `transcript_path` comes from Claude Code, Codex, or Pi, whatever else it holds.
An event without that key and with a `timestamp` string comes from Copilot.
An event with neither fails as `UNKNOWN_HOST`.
The helper supports the hook file that Slopsentral publishes for Copilot, which names events in
PascalCase, such as `SessionStart`.

The helper accepts each session source that a host documents, and delivers the same context for all.
Claude Code and Codex send `startup`, `resume`, `clear`, `compact`, and `fork`.
Copilot sends `startup`, `resume`, and `new`.
Any other source fails as `INVALID_EVENT`.

A failed context hook names its failure code:

- For Claude Code, Codex, and Pi, the helper prints `continue: false` with the reason and exits with 0.
  Claude Code and Codex document `continue: false` as a stop.
  Pi shows the reason, and the session continues without the policy. The other hooks still run.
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

The extension that xchg writes for Pi runs the three hooks. It has no command that turns one off.
Amp supplies turn-start instructions and runs no hook.
Amp has neither the generated edit guard nor the skill route.

Use [Pi packages and setup](pi.md) for runtime preparation and event failures.
The [projection runbook](projection.md) defines other provider limits.

## Trust or turn off hooks in Codex

The Codex plugin registers the three Software Engineering hooks: context, generated edit guard, and skill route.
Codex [skips a plugin hook until the user trusts it](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks).
After you install the plugin, review and trust each hook once:

- In the CLI, open `/hooks`.
- In the desktop app, select **Review hooks** in the composer or open **Settings > Hooks**.

After each update of the plugin, review the hooks again.
In a test with Codex 0.180.0, a change to any file of the plugin, followed by a new installation, set each hook to `modified`.
Codex then skipped the hooks, and `codex exec` printed no warning.

The guard runs before each `apply_patch` call.
A shell command that writes a file does not reach the guard.
The hook page calls tool hooks "a useful guardrail, not a complete enforcement boundary".
When it denies the edit, the patch does not run.
Codex gets the reason, which names the generated file and its generator when the repository records one.
In that test, Codex denied a patch to a file with the attribute `linguist-generated` and applied a patch to a file without it.

To turn an entry off, use `/hooks` in the CLI or **Settings > Hooks** in the desktop app.
Earlier versions needed a manual copy of the guard in your user or project `hooks.json`. Remove that copy, because Codex can run both.
After an upgrade, examine user, project, and plugin entries from older installs.
If the same hook appears under several sources, turn off each unwanted entry.
See the [Codex hook guide](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks).

## Resources

A `RESOURCE` reference names one regular file and its resource dependencies.
Supported locations include a skill's `scripts/` or `assets/`, and `source/schemas/`.
A plugin selects resources directly, or a primitive selects them through `dependsOn`.

The [resource contract](../source/schemas/primitives/resource-reference.schema.json) rejects unsupported external shapes.
Graph admission also rejects directories, symlinks, skill entry points, conflicting definitions, and dependency cycles.
Resource dependencies contain resources only.

For example, the Pkl helper resource depends on its adjacent lock.
The consumer gets both files without a second skill entry point.
[Workflow resources](workflow-resources.md) supplies the full declaration and focused proof.

## Change evidence

Run the helper's focused tests and the source graph gate after a hook change.
After an adapter change, exercise that adapter's actual event path.
Use a rejection case for missing dependencies or invalid input.
Keep adapter results separate from native host evidence.
Before you write or review a rule about what a host loads, registers, or runs from a plugin,
[observe the host's own binary](../source/skills/tdd/references/real-interface-proof.md#observe-an-agent-host).
The [contribution guide](contribute.md#choose-the-smallest-gate) lists repository commands.
