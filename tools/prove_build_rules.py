#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = []
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Prove the portable build rules with the real compiler and linters of each language.

Each language has one reference project in `structural-prevention`. A disposable copy of it gets the
shipped configuration and pinned copies of the checks, as a repository that adopts the rules does.
Then `rule_evals.py` runs every eval. The tools come from the `ci` toolchain profile, the locked Node
packages, and the lock of the TypeScript configuration.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "source/skills/structural-prevention"
RULES = SKILL / "assets/build-rules"
PROJECTS = SKILL / "assets/rule-evals"
SCRIPTS = SKILL / "scripts"
KOTLIN_LINT = ROOT / "source/skills/kotlin-design-practices"
# Each copy starts its own compilers.
JOBS = 4
# A short run of a compiler finishes earlier without the optimizing JVM compiler.
JAVA_OPTS = "-XX:TieredStopAtLevel=1 -XX:+UseSerialGC"

SCRIPTS_PATH = "import sysconfig; print(sysconfig.get_path('scripts'))"


def located(command: str) -> str:
    path = shutil.which(command)
    if path is None:
        msg = f"prove-build-rules: MISSING_TOOL {command}; use the ci toolchain profile"
        raise SystemExit(msg)
    return path


def required(variable: str) -> str:
    value = os.environ.get(variable, "")
    if not value:
        msg = f"prove-build-rules: MISSING_ENV {variable}; use the ci toolchain profile"
        raise SystemExit(msg)
    return value


def adopt(checks: Path, *files: Path) -> None:
    """Copy each check with its lock, because an eval sees only what its project declares."""
    checks.mkdir()
    for file in files:
        _ = shutil.copy2(file, checks / file.name)


def kotlin(project: Path) -> str:
    _ = located("kotlinc")
    _ = required("DETEKT_JAR")
    lint = KOTLIN_LINT / "scripts/kotlin_syntax_lint.py"
    baseline = SCRIPTS / "finding_baseline.py"
    adopt(
        project / "checks",
        lint,
        lint.with_name(f"{lint.name}.lock"),
        baseline,
        baseline.with_name(f"{baseline.name}.lock"),
    )
    _ = shutil.copytree(KOTLIN_LINT / "assets/syntax-lint/rules", project / "checks/rules")
    return os.environ["PATH"]


def check_configuration(project: Path, compiler: Path) -> None:
    """Type-check the shipped lint configuration here, because only this project has its packages.

    `tools/check-javascript.mjs` leaves these modules to this command.
    """
    options = {
        "extends": "./tsconfig.json",
        "compilerOptions": {
            "allowJs": True,
            "checkJs": True,
            "skipLibCheck": True,
            "exactOptionalPropertyTypes": True,
            "types": ["node"],
            "typeRoots": [str(ROOT / "node_modules/@types")],
        },
        "files": [
            *sorted(module.name for module in project.glob("*.mjs")),
            "../eslint.config.mjs",
        ],
    }
    configuration = project / "tsconfig.configuration.json"
    _ = configuration.write_text(json.dumps(options), encoding="utf-8")
    _ = subprocess.run((str(compiler), "-p", str(configuration)), cwd=project, check=True)
    configuration.unlink()


def typescript(project: Path) -> str:
    # The configuration has its own TypeScript, so its packages stay beside it.
    config = project / "config"
    for name in ("package.json", "package-lock.json"):
        _ = shutil.move(config / name, project / name)
    _ = subprocess.run(
        ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=project, check=True
    )
    check_configuration(config, project / "node_modules/.bin/tsc")
    return os.environ["PATH"]


def project_tools() -> Path:
    """The directory of the tools that `uv.lock` pins; this script has an environment of its own."""
    result = subprocess.run(
        ["uv", "run", "--locked", "--project", str(ROOT), "python", "-c", SCRIPTS_PATH],
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    )
    return Path(result.stdout.strip())


def python(project: Path) -> str:
    tools = project_tools()
    if not (tools / "ruff").is_file():
        msg = "prove-build-rules: MISSING_TOOL ruff; uv.lock must pin it"
        raise SystemExit(msg)
    adopt(project / "checks", SCRIPTS / "python_closed_code.py", SCRIPTS / "finding_baseline.py")
    return os.pathsep.join((str(ROOT / "node_modules/.bin"), str(tools), os.environ["PATH"]))


LANGUAGES = {"kotlin": kotlin, "typescript": typescript, "python": python}


def prove(language: str) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory(prefix=f"build-rules-{language}-") as directory:
        project = Path(directory) / language
        _ = shutil.copytree(PROJECTS / language, project)
        _ = shutil.copytree(RULES / language / "config", project / "config")
        path = LANGUAGES[language](project)
        command = (sys.executable, str(SCRIPTS / "rule_evals.py"), "run", "--jobs", str(JOBS))
        return subprocess.run(
            [*command, "--root", str(project), "--evals", str(project / "evals")],
            env={**os.environ, "PATH": path, "JAVA_OPTS": JAVA_OPTS},
            stdout=subprocess.PIPE,
            text=True,
            check=False,
        )


def main() -> int:
    languages = sys.argv[1:] or list(LANGUAGES)
    with ThreadPoolExecutor(len(languages)) as pool:
        results = list(pool.map(prove, languages))
    for language, result in zip(languages, results, strict=True):
        print(f"{language}:\n{result.stdout}", end="")
    return max(result.returncode for result in results)


if __name__ == "__main__":
    raise SystemExit(main())
