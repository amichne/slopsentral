# Qualify Slopsentral through Microsoft APM

APM 0.35.0 can preserve complete Slopsentral Codex bundles at user scope with Codex CLI 0.163.0 on macOS arm64.
The qualification covers local package acquisition, disabled native registration, direct hook execution, admission refusals, frozen reinstall, and owned removal.
Automatic hook delivery, model behavior, remote acquisition, and other platforms remain untested.
The 2026-11-04 result predates the removal of the Software Engineering context hook. The current probe targets the `generated-edit-guard` file-edit hook and has not run yet.

Use the existing [host installer](cli-install.md) for normal Slopsentral installation.
This guide records a separate APM qualification boundary.
The [versioned APM contract](https://github.com/microsoft/apm/blob/v0.35.0/docs/src/content/docs/consumer/installing-from-marketplaces.md#codex-compatibility-bundles-through-apm) requires explicit executable approval and leaves activation, trust, and authentication with Codex.
New registrations stay disabled.
The version gate accepts only Codex 0.163.0; a newer installed Codex does not satisfy it.

The [compatibility record](../tools/apm-compatibility.json) separates qualified pins from observed stable releases and the upstream Codex admission rule.
APM 0.35.0 is current, while stable Codex 0.166.0 exceeds its admitted version.
uv 0.13.7 passed the complete candidate qualification and is now the qualified uv pin.
The record owns qualification pins. Repository tooling and Pi provisioning keep their separate version owners.

## Run the isolated qualification

The [qualification command](../tools/qualify_apm.py) runs on macOS arm64.
It needs Python 3.12 or 3.13, the executables pinned in the compatibility record, and Git.
Supply reviewed executables through absolute paths.
Download separate binaries from the [APM release](https://github.com/microsoft/apm/releases/tag/v0.35.0) and [Codex release](https://github.com/openai/codex/releases/tag/rust-v0.163.0), and verify their published checksums.
The command does not download tools, use credentials, or change active user configuration.

```sh
slopsentral-qualify-apm \
  --source /absolute/path/to/slopsentral \
  --out /tmp/slopsentral-apm-qualification \
  --apm /absolute/path/to/apm-0.35.0 \
  --codex /absolute/path/to/codex-0.163.0 \
  --uv /absolute/path/to/uv-0.13.7 \
  --python /absolute/path/to/python3.12
```

Add the checkout's `bin/` directory to the command's `PATH`, or invoke the script with `uv run --locked --script tools/qualify_apm.py` and the same arguments.
Copy the script, adjacent lock, and `apm-compatibility.json` together to run outside the checkout.
The compatibility record belongs beside the copied script, or at an explicit `--compatibility` path.
The runtime validates the record without fetching its editor schema or importing checkout code.
Use `--self-test` for its dependency-free oracle check.

The output directory must be new.
It retains disposable homes, per-command JSON logs, and the independent payload inventory.
The final JSON response and retained `report.json` identify actual executable versions, digests, observed outcomes, and untested layers.
They also bind the qualifier and compatibility record digests.
`QUALIFIED_MECHANISMS` requires every positive and negative control to pass.
If the loose conversion changes, the current negative control stops for reassessment.
After reviewing evidence, remove only that run's output directory.
The harness never removes an existing directory or edits the source bundle.

## Maintain qualified pins

Use `--show-compatibility` to inspect the record without runtime or network effects.
The [schema](../source/schemas/apm/compatibility.schema.json) and runtime parser reject ranges, missing fields, and unsupported shapes.
Qualified pins and latest release observations have different meanings.
Finding a newer release does not establish support.

Refresh stable release observations through the official GitHub endpoints:

```sh
slopsentral-qualify-apm --check-updates --out /tmp/apm-latest.json
```

This creates a new record with fresh release observations and unchanged qualified pins.
It installs nothing and does not edit the checked-in record.
Download and verify candidate binaries separately.
Repeat the qualification command above with `--candidate`, `--compatibility /tmp/apm-latest.json`, fresh output, and the candidate executable paths.
Candidate mode permits unpinned inputs at the local version check. APM still owns native admission.

`CANDIDATE_QUALIFIED_MECHANISMS` means every existing mechanism and rejection control passed for the observed versions.
`UPSTREAM_REFUSED` exits 3 and records the required and observed Codex versions.
Other check failures are `REJECTED` and exit 1.
Refused and failed candidates cannot generate pin proposals.
On 2026-11-04, APM 0.35.0 explicitly refused stable Codex 0.166.0; the command preserved that refusal without enabling a fallback.

After a passing candidate run, generate a separate proposed record:

```sh
slopsentral-qualify-apm \
  --compatibility /tmp/apm-latest.json \
  --propose-pins /tmp/apm-candidate/report.json \
  --out /tmp/apm-proposed.json
```

The proposal requires complete control results and the same qualifier and compatibility record digests.
Changing either input requires another candidate run.
Review the logs and proposed diff, then replace `tools/apm-compatibility.json` with the proposed bytes.
Rerun the normal pinned qualification and the focused Python checks before committing the record and guide.
Source admission evidence names an immutable upstream commit; refresh it only after examining that source.
These operations do not edit APM code, authorize native activation, or change the user's active configuration.

## What the checks establish

The published package under `.agents/plugins/<plugin>/` includes its compatibility manifest, skills, hooks, instructions, scripts, and locks.
The native APM route transfers the complete package rather than deploying loose skills.
The [assertions](../tools/python_checks/test_qualify_apm.py) reject missing policy, incorrect events, byte or executable-bit changes, indirect payloads, and inherited configuration.

The native qualification:

1. Installs every catalog plugin from local published packages into a credential-free home, with explicit hook approval.
2. Compares every installed file and executable bit against the source, and rejects duplicate loose skill deployment.
3. Checks that every registration is disabled and a foreign registration remains intact.
4. Runs the installed Software Engineering `generated-edit-guard` command in a fixture repository. It requires a reasoned denial that names the generator for a file that Git attributes mark as generated, and no output for an authored file.
5. Requires no output for an event without an edit. Any output other than silence or a reasoned denial fails, so a zero process exit alone establishes no outcome.
6. Repeats a frozen installation and checks preservation of explicit activation and unrelated settings.
7. Checks that removal refuses an activated entry and retains its APM declaration and native configuration.
8. Retires the fixture's activation, removes owned packages, and checks preservation of foreign plugins and unrelated settings.
9. Rejects unapproved executables and project-scope native installation before native configuration changes.

On 2026-11-04, published bundles from revision `ecc73dcec123a0b03993be98f3e9f0c9828ed143` passed these checks:

| Plugin | Files preserved |
| --- | ---: |
| Developer Tooling | 104 |
| IntelliJ Plugin Development | 16 |
| Kotlin Engineering | 62 |
| Repository Knowledge | 171 |
| Software Engineering | 127 |

These are historical observations for Slopsentral 4.0.8, APM 0.35.0, and Codex 0.163.0.
Rerun the qualification for changed bytes.
Native registration and direct execution do not establish automatic delivery to a running agent.
No model or MCP process starts in this qualification.
Only Software Engineering's scope command receives semantic execution checks; the other hooks receive payload checks.

## Why loose Copilot conversion is unsupported

The separate Copilot control installs `.github/plugin/software-engineering` through APM with hook approval.
Installation exits successfully and writes hook declarations, but the deployed command retains `$PLUGIN_ROOT` and fails when run without a plugin environment.
The APM 0.35.0 [command-path parser](https://github.com/microsoft/apm/blob/v0.35.0/src/apm_cli/integration/hook_command_paths.py) recognizes braced plugin-root variables.
Slopsentral's commands use unbraced `$PLUGIN_ROOT` and read sibling hook assets.
Rewriting the variable alone does not establish a complete executable closure or the correct host event protocol.

The harness records this unsupported result and checks removal of the owned loose hook declaration.
It does not run a Copilot agent or claim every loose primitive is unsupported.
Use the native host path until complete dependency delivery and semantic host execution have independent proof.
