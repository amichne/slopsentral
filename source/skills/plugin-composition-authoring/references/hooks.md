# Hook Contracts

State each hook once, at `source/hooks/<name>.hook.json`.
Keep its code under `source/hooks/`.
Declare canonical dependencies with `dependsOn`.
Never copy another primitive into the hook.

## Input and Effects

Define the event, trigger timing, input schema, output schema, timeout, and failure policy.
Parse event payloads once at the input adapter.
Pass refined values into pure decisions.
Translate known failures into finite outcomes.
Report unknown failures with bounded stage evidence.
Do not log secrets or unbounded event payloads.

Use `portable-scripts` for each hook script: its PEP 723 header, adjacent lock, and self-checks.
Use the strict type checker, Ruff, and pytest that `python-tooling` names.
Keep shell only for an unavoidable host launcher or state owned by the parent shell.
Do not place business logic, parsers, pipelines, or cleanup in shell.

Passive context hooks read bundled policy without repository writes.
They cannot claim that the host loaded their output.
Use the host's `PLUGIN_DATA` capability for plugin-owned state.
Use repository-local state only when the consuming repository opts into it.

The event's working directory can be a folder above several checkouts, as in a cloud session with more than one repository.
A hook that finds its project from that folder can return an empty reply with exit status 0, and nobody sees that it does nothing.
Search the checkouts directly below the folder, or name the skipped project in the reply.
Run a project hook once from the folder above two checkouts before you call it active.

## Output by Host

Hosts can read the result of one event at different places.
At session start, one object cannot serve all of them.
Claude Code and Codex read `hookSpecificOutput.additionalContext` for that event.
GitHub Copilot ignores that object and reads only a top-level `additionalContext`.
Codex rejects a session start object that has an unknown top-level key.
For a denial before a tool runs, all three read `hookSpecificOutput.permissionDecision`.
Copilot reads it there when the hook file names the event `PreToolUse`.
These facts come from the vendor pages and from shipped code:
Claude Code 2.1.337, Codex 0.180.0, and Copilot CLI 1.0.129.

Identify the host from the event that it sends, then print the form of that host.
At session start, Claude Code and Codex send the key `transcript_path`. Codex can set it to null.
When the hook file names the event `SessionStart`, Copilot sends a `timestamp` string without that key.
An environment variable can come from another host.
In each test, parse the output and compare the value at the place where the host reads it.
Keep one test row per host, with its event and the exact output.
A search of stdout also passes when the text is in a field that the host ignores:

```python
# Wrong: passes when Copilot receives no policy.
assert "# Agent Conduct" in stdout
# Right: Copilot reads this key at session start.
assert json.loads(stdout) == {"additionalContext": policy}
```

Before you write a rule about what a host loads or runs, use `tdd` to observe the host's own binary.
A vendor page can omit how the host treats an unknown key, an exit code, or stderr at exit 0.
Then read the shipped code of the host, and record its version beside the statement.

Set the size limit of the whole event far above a long prompt.
Report a larger event as a failure.
Copilot sends the whole first prompt at session start.
A 64 KiB limit on the event dropped the policy when the prompt was long.

## Bindings

`bindings` holds an xchg `HOOK_BINDINGS` document.
xchg writes the hook file of each host from it, so do not write one by hand.

```json
{
  "type": "HOOK",
  "source": { "type": "LOCAL_SOURCE", "path": "./" },
  "name": "edit-guard",
  "bindings": {
    "type": "HOOK_BINDINGS",
    "schemaVersion": 3,
    "bindings": [
      {
        "event": "PRE_TOOL",
        "payload": "SNAKE_CASE",
        "tool": "FILE_EDIT",
        "command": "uv run --locked --script \"$XCHG_PLUGIN_ROOT/hooks/edit-guard.py\"",
        "timeout": 10,
        "status": "Checking the edit"
      }
    ]
  }
}
```

- The events are `SESSION_START`, `PROMPT_SUBMIT`, `PRE_TOOL`, and `STOP`.
- `SESSION_START` needs `sources`, and `PRE_TOOL` needs `tool`, which is `FILE_EDIT` or `SHELL`.
- Name a script with `"$XCHG_PLUGIN_ROOT/..."`. xchg puts the variable of each host there.
- xchg refuses an unknown field. It reports each part that a host cannot hold, so read its findings.

## Codex Output

[Codex cloud](https://learn.chatgpt.com/docs/hooks) runs no command hooks from plugins or local configuration.
For behavior that must also work there, put the logic in a command, and call that command from both the hook and the agent's instructions.

Codex applies its default threshold of 2,500 tokens to delivered context.
Above the threshold, the model sees a preview of the text.

- For Codex, `SessionStart` emits JSON with `hookSpecificOutput.hookEventName` equal to `SessionStart` and bounded `additionalContext`.
- `UserPromptSubmit` can own prompt-scoped state.
- `PostToolUse` can record declared tool effects.
- `Stop` emits one Codex response object on stdout.

For `Stop`, adapt domain results to `systemMessage` or `decision: "block"` with a bounded `reason`.
Keep human reports, TOON, and domain JSON outside the host response.
Keep CLI exit codes separate from the host's decision field.

## Evidence

Run `node tools/validate-source-graph.mjs` for metadata, dependencies, hook commands, and schema-linked sidecars.
Sidecars carry their owning `$schema` under `source/schemas/`.
Run the configured command outside the plugin root with accepted, skipped, malformed, and rejected inputs.
Examine stdout as a host response, not merely parseable JSON.
Use executable assertions for timeout and failure behavior that the changed code owns.
An accepted binding does not prove host execution.
