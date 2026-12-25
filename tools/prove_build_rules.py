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

Each language gets a disposable project that holds only its configuration. Then the `probe` command
of `structural-prevention` adds the programs. The tools come from the `ci` toolchain profile, the
locked Node packages, and the lock of the TypeScript configuration.
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "source/skills/structural-prevention"
RULES = SKILL / "assets/build-rules"
PROBE = SKILL / "scripts/build_rules.py"
PYTHON_CHECK = SKILL / "scripts/python_closed_code.py"
KOTLIN_CHECK = ROOT / "source/skills/kotlin-design-practices/scripts/kotlin_syntax_lint.py"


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


def script(*stages: tuple[str, ...]) -> tuple[str, ...]:
    """Join the stages as a build does: the first failure stops it."""
    return ("sh", "-c", " && ".join(shlex.join(stage) for stage in stages))


def kotlin(project: Path) -> tuple[str, ...]:
    compiler, config = Path(located("kotlinc")).resolve(), RULES / "kotlin/config"
    library = compiler.parents[1] / "lib/kotlin-stdlib.jar"
    detekt = ("java", "-jar", required("DETEKT_JAR"), "--analysis-mode", "full")
    return script(
        (str(compiler), f"@{config / 'compiler.args'}", "-d", str(project / "out.jar"), "src"),
        (*detekt, "--input", "src", "--config", str(config / "detekt.yml"), "-cp", str(library)),
        ("uv", "run", "--locked", "--script", str(KOTLIN_CHECK), "src"),
    )


def check_configuration(project: Path, compiler: Path) -> None:
    """Type-check the shipped lint rule here, because only this project has its packages.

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
        "files": sorted(module.name for module in project.glob("*.mjs")),
    }
    configuration = project / "tsconfig.configuration.json"
    _ = configuration.write_text(json.dumps(options), encoding="utf-8")
    _ = subprocess.run((str(compiler), "-p", str(configuration)), cwd=project, check=True)
    configuration.unlink()


def typescript(project: Path) -> tuple[str, ...]:
    for source in (RULES / "typescript/config").iterdir():
        if source.is_file():
            _ = shutil.copyfile(source, project / source.name)
    _ = subprocess.run(
        ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=project, check=True
    )
    binaries = project / "node_modules/.bin"
    check_configuration(project, binaries / "tsc")
    return script((str(binaries / "tsc"), "-p", "."), (str(binaries / "eslint"), "src"))


def python(project: Path) -> tuple[str, ...]:
    _ = shutil.copyfile(RULES / "python/config/pyrightconfig.json", project / "pyrightconfig.json")
    pyright = ROOT / "node_modules/.bin/pyright"
    return script((str(pyright),), (sys.executable, str(PYTHON_CHECK), "src"))


LANGUAGES = {"kotlin": kotlin, "typescript": typescript, "python": python}


def prove(language: str) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory(prefix=f"build-rules-{language}-") as directory:
        project = Path(directory)
        (project / "src").mkdir()
        command = LANGUAGES[language](project)
        probe = (sys.executable, str(PROBE), "probe", "--language", language)
        return subprocess.run(
            [*probe, "--source-root", "src", "--", *command],
            cwd=project,
            stdout=subprocess.PIPE,
            text=True,
            check=False,
        )


def main() -> int:
    with ThreadPoolExecutor(len(LANGUAGES)) as pool:
        results = list(pool.map(prove, LANGUAGES))
    for result in results:
        print(result.stdout, end="")
    return max(result.returncode for result in results)


if __name__ == "__main__":
    raise SystemExit(main())
