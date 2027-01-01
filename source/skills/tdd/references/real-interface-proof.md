# Real Interface Proof

Use this procedure when the requested evidence is a running integration, live
smoke test, or installed artifact. For an isolated rule, keep the focused test;
a live stack is not a mandatory addition to every code change.

1. Name the interface the user actually reaches, the version it runs, the
   representative input, and the expected observation. Reuse existing probes.
   Keep the request's read-only and environment boundaries intact.
2. Separate readiness from behavior. Inspect available connections and tools
   before declaring the runtime unavailable. When a status command disagrees
   with an existing connection, try one bounded, authorized read through the
   public interface and retain both observations. Do not install, restart, or
   mutate a shared host merely to obtain stronger proof.
3. Exercise the requested path, including the continuation or second hop when
   that is the claim. Check identities and content against an independent
   fixture or source-backed expectation; a count or successful response can
   conceal the wrong relationship. Include the nearest relevant control.
4. For a changed behavior, capture the same discriminating case before and
   after when available. A smoke test of unchanged code needs no invented RED.
   Confirm which artifact or process executed each run; source edits do not
   update an already-running process.
5. Inspect the result and report contradictions as findings. Name what the
   real run exercised, what supporting tests checked, and what remains unproven.
   If blocked, name the attempted probe and the missing capability. Do not
   replace the requested case with an easier test and call the task complete.

## Observe an Agent Host

Before you write or review a rule about what an agent host loads, registers, or runs, observe that behavior in the host's own binary.
Do the same when you test a hook, plugin, or agent on a host.
A documentation page supplies the cases to try.

- Run an exact version. Record the version and the date with the result.
- Use an empty environment, a new home directory, and no real credential.
  When the case needs a session, use a made-up key and a scripted local model provider.
- Take the observation from the host's own action, such as a hook that appends a line to a log.
- Run a control case that the host must load, in the same setup. An empty log has more than one cause: a host that skips a hook until the user trusts it leaves the same log as a host that does not load the file.
- Compare the host with its peer. Run the origin host on the input and the target host on the converted output, then explain each difference.
  Observe each host separately before you apply a rule from one host to another.

Name each claim that still rests only on a page.

On 2027-01-01, GitHub Copilot CLI 1.0.129 ran no hook from a marketplace entry in any tried form, although its plugin reference documents that field.
Codex CLI 0.180.0 ran the default hook file when the manifest `hooks` value was `[]`, although its page says that the value replaces the file.
Codex CLI 0.180.0 ran no hook of a new plugin until the hooks were trusted. After a new installation with a changed plugin file, it skipped the hooks again until a new review, and the output of `codex exec` said nothing about it.

## Limits

Do not infer a performance gain from a passing smoke test or a baseline compared
with itself. Use runtime-performance.md for equivalence and measurement rules.
Do not launch agents or model evaluations from this procedure without applicable
authority for that work and its usage.
