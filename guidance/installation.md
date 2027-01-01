# Command installation

Read this page before you change the `slopsentral` command, its bootstrap, or cloud setup.
[Install](../docs/cli-install.md) tells users how to install.

## Change contract

`install.sh` owns the minimal shell bootstrap for the `slopsentral` command.
It downloads pinned uv only when `uv` is absent from `PATH`.
`cloud-setup.sh` owns cloud setup scripts. It calls `install.sh` and the command, and adds no host operations.
It always exits with status 0 unless `SLOPSENTRAL_CLOUD_STRICT=1`.
Keep its uv pin equal to the minimum uv version that `tools/slopsentral.py` requires.
Validate Source runs the pinned `shellcheck cloud-setup.sh`; run it locally with `python3 tools/toolchain.py run --profile ci -- shellcheck cloud-setup.sh`.
Running the script as root in an Ubuntu 24.04 container installs the latest release, so it is an on-request check: run it after changing the script and report it separately.
`tools/slopsentral.py` owns the locked Python command and its installation, update, and removal operations.
The checkout launcher for `slopsentral audit` uses `uv.toml` and `.python-version`.
The installed launcher runs the audit with `uv run --no-project`.
Explicit host operations use `--host`.
Codex, Copilot, Claude Code, and Amp accept `--plugin` selections or `--all` for installation and updates.
`slopsentral setup` selects a bulk action and harnesses interactively.
Install and update without a host open the Gum selector. Guided removal asks for a host and its installed plugins.
Use native Codex, Copilot, and Claude Code commands for their host configuration.
Claude Code registrations use `harness/claude`.
Amp uses managed links to release archives. Pi delegates to `tools/setup-pi.mts`.
`tools/setup_assets.py` keeps the bootstrap, Python script, lock, and setup receipt.
`source/schemas/pi/setup.schema.json` owns the receipt contract.
Keep historical two-file, five-file, and seven-file inventories valid.
The nine-file inventory includes the two audit modules.
The command bundles the canonical Kotlin detector and its lock from `source/hooks/`.
Keep layout findings advisory. Inspection failures must return a nonzero status.
Reject partial inventories and duplicate filenames.
Keep upload and download lists in `.github/workflows/release-pi.yml` synchronized with that inventory.
Preserve edited managed files, foreign paths, and disabled plugin choices.
Keep installed copies and cached archives outside authored source.
Report each slow step through `step()` on a terminal stderr. Keep stdout as one JSON result.
Cache release assets only by the digest that fresh release metadata names.
Run `uv run --locked pytest tools/python_checks/test_slopsentral.py tools/python_checks/test_setup_assets.py` after command changes.
The [command reference](../docs/cli-reference.md) describes the result for users.
