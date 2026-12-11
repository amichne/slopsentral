# Local Vale

This skill distributes a standalone Vale CLI setup with local rules.
It has no Vale CMS or MCP connection, account, server registration, or hosted text analysis.
It does not send project prose to a server.

## Install

Use uv 0.12.9 or later and Python 3.12 or 3.13.
From this skill directory, run:

```sh
uv run --locked --script scripts/install_vale.py --destination /path/to/repository/.vale-local
```

The destination must not exist.
The installer copies `.vale.ini`, rules, licenses, and the Vale executable into that directory.
It does not change PATH, a global configuration, Git hooks, or a plugin connection.
It refuses an existing destination before a download.

The installer pins Vale 3.24.0 and compares the archive with a fixed SHA-256 digest.
It supports macOS, Linux, and Windows on ARM64 and x86-64.
Its network adapter permits only HTTPS requests to GitHub and GitHub artifact hosts.
It ignores ambient proxy settings and rejects other redirect hosts.
uv can separately get Python from its distribution source if a compatible interpreter is absent.

For an offline installation, supply the official archive for the host platform:

```sh
uv run --offline --no-python-downloads --locked --script scripts/install_vale.py \
  --destination /path/to/repository/.vale-local \
  --archive /path/to/vale_3.24.0_macOS_arm64.tar.gz
```

The offline command needs a compatible local Python interpreter.
Rules come from the skill bundle in both installation modes.
The configuration has no `Packages` setting.
Do not run `vale sync` or register CMS or MCP services for this setup.

The installer reports `INSTALLED` only after the version command and two Markdown smoke cases pass.
A failure reports `FAILED` with a finite `code`.
An I/O failure during the final copy can leave a partial destination.
Examine that directory before you remove it or choose a new destination.

## Lint

From the repository, use the installed executable and explicit configuration:

```sh
./.vale-local/bin/vale --no-global --config=.vale-local/.vale.ini --output=JSON README.md docs/
```

On Windows, use `bin/vale.exe`.
For a review comment, read it from stdin as Markdown:

```sh
./.vale-local/bin/vale --no-global --config=.vale-local/.vale.ini \
  --output=JSON --path=review-comment.md < /path/to/comment.txt
```

Keep the requested comment length and supplied facts.
A BLOCKING rule reports at `error`, which is the only level that produces a nonzero Vale exit code.
ADVISORY rules report at `suggestion`; read them even when the command returns zero.

## Defaults

Markdown, MDX, and text files use one rule set, whatever their path.
The [prose policy](prose-policy.md) lists each rule, its tier, and its edit.
The configuration has no spelling check and no vocabulary, so a technical
word or product name needs no registration.

## Evidence limits

Vale findings are lexical evidence.
They do not prove factual accuracy, reader comprehension, or complete compliance with controlled-English rules.
Examine sentence length, paragraph length, verb forms, condition order, and context-dependent word meanings yourself.
Use the bundled `check_glossary.py` command when a repository glossary exists.
For glossary creation and term selection, read [glossary authoring](glossary-authoring.md).

## Bundle integrity and development

`assets/vale/resources.lock.json` records the exact local configuration, rule, and fixture digests.
The installer rejects changed files, unlisted files, malformed locks, duplicate keys, and paths outside the bundle.
Examine the bundle without network access:

```sh
uv run --offline --no-python-downloads --locked --script scripts/install_vale.py --self-test
```

This command proves bundle integrity only.
For script diagnostics and real CLI evidence, run these commands from `scripts/`:

```sh
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked pyrefly check
uv run --locked pyrefly coverage check --strict --fail-under 100
TEST_VALE_ARCHIVE=/path/to/the/pinned/host/archive uv run --locked pytest
```

For package projections, keep the development environment and tool caches outside the skill directory.
Set `UV_PROJECT_ENVIRONMENT` and `RUFF_CACHE_DIR` to external directories, and use `pytest -p no:cacheprovider`.

Without `TEST_VALE_ARCHIVE`, pytest skips the real CLI cases.
The network-denial case uses the macOS sandbox and skips on other hosts.
Platform-selection cases do not prove Linux or Windows runtime behavior.

## Sources

The configuration uses the standalone CLI shape from [Vale quickstart](https://vale.sh/AGENTS.md).
It replaces runtime package downloads with bundled, pinned rules.
The installer uses [Vale 3.24.0](https://github.com/vale-cli/vale/releases/tag/v3.24.0).
Read the skill [provenance](provenance.md) for the measurements behind the rules.

## Structured Glossaries

Use the [JSON contract](glossary-contract.md) to store definitions and evidence.
The assessment consumes that source and generates scoped literal rules.
Use the assessment when a project glossary controls the prose.
Exported Vale rules need the same document scope in the consumer's local configuration.
A direct editor preview does not prove that its scope matches the JSON contract.
