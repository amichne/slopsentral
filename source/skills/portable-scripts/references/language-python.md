# Python: how to meet the guarantees

The core of this skill says what a script guarantees. This page says how to do it with uv.
Start from [the example](../scripts/publish_json.py). It publishes one file and meets each guarantee.

- [Locked](#locked)
- [Typed](#typed)
- [Self-contained](#self-contained)
- [Atomic](#atomic)
- [Self-checking](#self-checking)
- [Movable](#movable)

## Locked

Declare the Python range, the direct dependencies, and the index in the PEP 723 header.
Import only the standard library when it is sufficient. Set `no-build = true`, so that a
missing wheel stops the script and no source build runs.

```sh
uv lock --script PATH                  # writes PATH.lock; commit it beside the script
uv run --locked --script PATH          # refuses a missing or stale lock
uv audit --script PATH --preview-features audit-command   # known vulnerabilities; needs a network
```

The lock records a version, a download URL, and a hash for each package. uv checks each download
against the hash. Declare the Python range by minor version, such as `>=3.12,<3.14`.
Declare `required-version = ">=VERSION"` only when the script needs a feature of that uv.
Keep an exact uv pin in the CI configuration.

## Typed

Every script, short ones included, checks itself with one command:

```sh
PATH --check
```

Lock the script first. Then add the option, or update it, with this command:

```sh
<skill-dir>/scripts/embed_check.py PATH            # EMBEDDED or CURRENT
<skill-dir>/scripts/embed_check.py --verify PATH   # changes nothing; exit 1 for a missing or old check
```

It writes one marked block before the entry point and puts two shared files beside the script:
[`check_script.py`](../scripts/check_script.py) and its lock. Commit both. All scripts in one directory use the same
pair, and they need neither this skill nor a project. Change the rules in the shared file's source, never in a copy.

Pyrefly, Ruff, and pytest are in the lock of `check_script.py` alone. The script's own header and lock name only
what the script needs, so a normal run downloads no check tool. A script that you copy without the shared
files still runs, but it cannot check itself: `--check` then reports `CHECK_UNAVAILABLE` and what is
missing, with exit code 3.

`--check` stops at the first stage that fails: Pyrefly with every check on, 100% strict type
coverage, Ruff with every rule, the format, and the tests in the file. A file without a test fails.
A configuration file near the script has no effect.
Run it in CI for each script.

- The check ignores `# type: ignore`, so a comment cannot hide a type error.
  Ruff still accepts `# noqa: CODE`; write the reason after it.
- Do not add `Any` to pass. Read unknown data as `object`, and narrow it in one parser.
  Use `cast` only after a check at run time proves the shape.
- End each `match` on a closed union with `assert_never`.
- Put short tests of the script's decisions in the file. Keep process tests, such as an
  interruption, beside it.
- Import pytest only inside a test function, because a normal run does not have it.

The type check and the tests use the script's own interpreter and packages.
The rules for lock hosts and mirrors in [Movable](#movable) also apply to `check_script.py.lock`.

[The tests](../scripts/tests/test_self_check.py) add each defect to a copy and prove that `--check` rejects it.
[More tests](../scripts/tests/test_embed_check.py) prove the command that embeds it.

## Self-contained

Use this launcher, and make the file executable. A command on `PATH` has a name without an
extension; a script that callers run by its path can keep `.py`.

```python
#!/usr/bin/env -S uv run --locked --script
```

Find bundled files from `Path(__file__).resolve().parent`. Take all other paths from arguments.
Find tools and values before the first change, and name what is missing:

```python
git = shutil.which("git")
if git is None:
    return MissingTool("git")          # {"type": "MISSING_TOOL", "tool": "git"}, exit 3
```

Pass each argument of a subprocess as a list element, never through a shell.

## Atomic

`os.replace` is the one step that makes a new file visible. In the example:

- The staged file is in the destination's directory, because a rename is atomic only inside one filesystem.
- `os.fsync` runs before the replacement, so that a power loss cannot leave an empty new file.
- The script follows a symbolic link first. Without this, the replacement removes the link.
- The script copies the file mode. It does not copy the owner or extended attributes.
- A handler removes the staged file after an error. After `SIGKILL` the file stays, has a unique
  name, and has no effect on the next run.

To prove it, replace `os.replace` with a call that sends `SIGKILL` to the process. Then examine
the old file. [The tests](../scripts/tests/test_publish_json.py) also use a file-size limit in place of a full disk.

## Self-checking

Parse the input into frozen dataclasses. Return each outcome as a case of a closed union, and map
the cases to a name and an exit code in one `match` that ends with `assert_never`.
Catch only the expected exception, such as `OSError` at a file adapter. An unknown defect must stop the script.
Python uses exit code 1 for an unhandled exception and `argparse` uses 2 for bad arguments. Use 3 and
higher for named failures.

## Movable

`uv run --locked` downloads from the URLs in the lock. It ignores an index in the environment.
`uv lock` does the opposite: an index in the environment replaces the index in the file.
A lock thus names the hosts of the environment that made it. Decide where the script will live
before you lock it.

- **Published outside this network.** Run `uv lock` where no private index or mirror is configured.
  Commit the lock only when each file reports `CLEAN`:

  ```sh
  <skill-dir>/scripts/lock_hosts.py --allow pypi.org --allow files.pythonhosted.org PATH.lock...
  ```

- **Kept inside one private network.** Lock inside that network, keep the lock in the private
  repository, and give `--allow` the hosts of that network.

`<skill-dir>` is this skill's installed directory. Each file reports `CLEAN`, `FOREIGN_HOSTS` with
the hosts, `NOT_A_LOCK`, or `UNREADABLE`. Exit 0 means that each file is clean, 1 that a file
failed, and 2 that the arguments are invalid.

### Run a public lock through a corporate mirror

uv 0.13.13 and later can redirect a locked download with environment variables alone. The feature is a
preview, also in uv 0.14.0, and can change. The name `corp` is free to choose:

```sh
export UV_PREVIEW_FEATURES=proxy-index
export UV_PROXY_INDEX="corp=$MIRROR/simple"
export UV_PROXY_INDEX_CORP_PROXY_FOR=https://pypi.org/simple
export UV_PROXY_INDEX_CORP_ARTIFACT_BASE_URL="$MIRROR/packages"
```

- The artifact base replaces `https://files.pythonhosted.org/packages`. The mirror must keep the same
  path below it. A base that omits the mirror's own prefix gives a 404.
- uv still checks the hash, so a mirror that serves other contents stops the script.
- An earlier uv has no redirect, and `UV_DEFAULT_INDEX` does not replace it. The script then needs the
  public hosts or a filled uv cache.
- For credentials, set `UV_INDEX_CORP_USERNAME` and `UV_INDEX_CORP_PASSWORD` from a secret store.
- uv can also download Python itself. Install Python on the machine, or set `UV_PYTHON_INSTALL_MIRROR`.

[The tests](../scripts/tests/test_registry.py) prove these statements with a local mirror and no public host.

### Certificates

Set `UV_SYSTEM_CERTS=true` when the operating system trusts the corporate CA. For a PEM bundle, set
`SSL_CERT_FILE`; the bundle replaces uv's default roots. These settings apply to uv.
A script that opens TLS connections itself needs `truststore` as a dependency and a call to
`truststore.inject_into_ssl()` before it imports an HTTP library.

Use `python-tooling`, when it is installed, for a project with its own packages.

[uv scripts](https://docs.astral.sh/uv/guides/scripts/), [uv proxy indexes](https://docs.astral.sh/uv/concepts/indexes/#proxy-indexes)
