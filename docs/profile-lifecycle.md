# Maintain a Codex profile

Use the profile lifecycle for an explicit named Codex configuration.
Ordinary plugin use needs no Slopsentral launcher or repository-profile startup hook.
The lifecycle owns the named overlay, while native Codex owns marketplace and plugin operations.

Use a prepared checkout with locked Node dependencies and Codex CLI 0.134.0 or later.
[Profile schema](../source/schemas/profiles/workflow-profile.schema.json) version 2 defines selection and reconciliation.
[Implementation](../tools/profile-lifecycle.mjs) owns planning, writes, and recovery.

## Plan And Apply

Inspect the requested profile without writes:

```sh
node tools/profile-lifecycle.mjs plan --profile local-development-default
node tools/profile-lifecycle.mjs status --profile local-development-default
```

The plan examines the Codex version, configured marketplace, selected inventory, and target overlay.
It lists ordered operations such as `MARKETPLACE_ADD_PLANNED` and `FILE_CREATE_PLANNED`.
Status returns `PROFILE_CHANGES_REQUIRED` until the needed operations complete.
Failed inventory returns `PLUGIN_INVENTORY_FAILED` before writes.
Reports exclude raw native output.

For an authorized apply, use:

```sh
node tools/profile-lifecycle.mjs apply --profile local-development-default
```

The overlay resides at `${CODEX_HOME}/<profile>.config.toml`.
The lifecycle preserves base configuration and foreign plugin selections.
A matching managed overlay with identical content creates no transaction.
An unmanaged target stops apply before marketplace or plugin changes.

Use `--replace-existing` only for an intentional replacement:

```sh
node tools/profile-lifecycle.mjs apply --profile local-development-default --replace-existing
```

The lifecycle saves original bytes and mode before replacement.

## Hook Review

The lifecycle derives selected hooks from plugin manifests.
It reports `HOOK_REVIEW_REQUIRED` with `OFF`, `ADVISORY`, or `ENFORCING` policy.
Codex owns runtime hook trust. Review exact definitions through `/hooks`.
The lifecycle never writes runtime trust state.
It preserves a host-appended `[hooks.state]` section byte-for-byte.

Software Engineering supplies concise context, shell edit guard, and instruction-scope hooks.
Kotlin Engineering selects no hooks. Its standalone hooks need explicit custom composition.
The shipped profiles do not select `required-skill-read`.
Hook inventory does not prove host trust, event delivery, or instruction adherence.

## Profile Contract

`plugins` names the selected Slopsentral plugins.
`reconciliation.unselected` chooses one of these outcomes:

- `PRESERVE` keeps unselected choices.
- `DISABLE_UNSELECTED` disables unselected plugins in the named overlay.
- `REMOVE_UNSELECTED` schedules native removal of unselected installed plugins.

Authored defaults use `DISABLE_UNSELECTED` and do not uninstall plugins.
Standalone skills use explicit `PRESENT`, `ABSENT`, or `PRESERVE` states.
`PRESENT` installs and enables a missing canonical skill.
`ABSENT` disables its path without deletion.
`PRESERVE` omits an override.
A conflicting skill directory is never replaced.

## Retired Repository Activation

The retired `activation` field and repository-profile startup hook are absent.
The current schema rejects that field.
A source marker such as `settings.gradle.kts` does not change configuration.
Existing project configuration and saved transaction records remain intact.
Saved `APPLY_REPOSITORY_PROFILE` records remain readable for recovery.
Use their exact manifest and backup root.

## Backup Location

The default root is `${CODEX_HOME:-$HOME/.codex}/backups/slopsentral`.
`--backup-root` takes precedence over `SLOPSENTRAL_BACKUP_ROOT`.
Transactions use unique directories:

```text
<backup-root>/<profile>/<transaction-id>/
  manifest.json
  files/000-before
```

A preexisting target has a saved preimage with bytes, SHA-256, length, and mode.
A new target records `FILE_ABSENT` instead.
The [transaction schema](../source/schemas/profiles/profile-transaction.schema.json) declares those variants.
Preimages are created exclusively.

## Transaction States

`PREPARED_TRANSACTION` records a saved preimage before the target write.
`COMMITTED_TRANSACTION` records the completed atomic target write.

If interruption leaves a prepared record after the write, rollback recognizes its after-image.
It completes the record before reversal.
If the target matches the preimage, rollback reports that restoration already holds.

## Roll Back

Use the exact `manifestPath` from apply:

```sh
node tools/profile-lifecycle.mjs rollback --transaction /absolute/backup/root/local-development-default/<transaction-id>/manifest.json --backup-root /absolute/backup/root
```

Rollback examines schema, path identity, saved bytes, and the current target.
A later target edit returns `PROFILE_CONFLICT` without writes.
Rollback creates a new transaction, so its manifest can restore the previous state again.

Transactions cover the TOML overlay.
They do not reverse native marketplace changes or remove newly installed standalone skills.
Keep this limit distinct from restored file bytes.

## Paths, JSON, And Exit Codes

`--codex-home` overrides `CODEX_HOME`.
`--backup-root` overrides `SLOPSENTRAL_BACKUP_ROOT`.
Operational commands emit JSON.

| Status | Meaning |
| --- | --- |
| `0` | Success |
| `1` | Runtime or I/O failure |
| `2` | Invalid request or contract |
| `3` | Safe-write or rollback conflict |

## Verify The Contracts

```sh
npm run validate:profile-contracts
node --test tools/tests/profile-lifecycle.test.mjs
node tools/validate-source-graph.mjs
```

The [focused tests](../tools/tests/profile-lifecycle.test.mjs) exercise planning, ownership conflicts, transaction states, and recovery.
They do not establish fresh-session host consumption.
The [installation concept](../openwiki/integrations/installation.md) connects profiles with native plugin selection.
