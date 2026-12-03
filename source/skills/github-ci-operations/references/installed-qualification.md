# Installed Discovery and Recovery

Keep source validation, package validation, installation, client discovery,
semantic invocation, and recovery as separate proof obligations. Reuse the
repository's installer, lifecycle controls, replay reports, and product gates.
Use intellij-plugin-delivery for IDE packaging and git-change-flow for
marketplace consumer setup; do not create a second installer.

Record the exact source revision, artifact identity, installed version, target
client and IDE build, and registration or handshake evidence. Start a fresh
client session, discover the real schema, and invoke a known semantic operation.
Package contents, an enabled entry, a listening process, and unit tests each
prove a narrower boundary than a successful fresh-client invocation.

Use the owner's qualification command to compare the expected revision with
the installed bytes and fresh client discovery in one pass. For Slopsentral
Codex skill fixtures, `npm run eval:preflight -- <plugin>/<scenario>` checks
the enabled version, skill file and visible entry in an isolated workspace.
This leaves selection and semantic behavior open for the execution test.

Within authorized disposable state, exercise interrupted setup, stale
registration, restart, and rollback through existing lifecycle commands. Verify
that recovery restores discovery and the same semantic operation. Preserve
unrelated work, configuration, and recoverable artifacts. Installation or restart
in a user's active environment requires authority for that effect.

If the fresh client cannot be inspected or recovery cannot be exercised, retain
the successful earlier stages and name the remaining obligations. Report partial
qualification rather than treating local tests as installed proof.
