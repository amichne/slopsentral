"""The whole check of this project. `kotlinc`, `java` and `uv` come from PATH."""

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = ("uv", "run", "--quiet", "--locked", "--script")


def commands(output: Path, compiler: Path, detekt: str) -> tuple[tuple[str, ...], ...]:
    core, edge = str(output / "core.jar"), str(output / "edge.jar")
    library = str(compiler.resolve().parents[1] / "lib/kotlin-stdlib.jar")
    options = shlex.split(os.environ.get("JAVA_OPTS", ""))
    analyze = ("java", *options, "-jar", detekt, "--analysis-mode", "full")
    build = (str(compiler), "@config/compiler.args")
    common, pure = "config/detekt.yml", "config/detekt-pure.yml"
    both = os.pathsep.join((library, core))
    return (
        # `core` compiles without `edge` on its class path, so it cannot name anything there.
        (*build, "-d", core, "core"),
        (*build, "-cp", core, "-d", edge, "edge"),
        (*analyze, "--input", "core", "-cp", library, "--config", f"{common}:{pure}"),
        (*analyze, "--input", "edge", "-cp", both, "--config", common),
    )


def main() -> int:
    detekt = os.environ.get("DETEKT_JAR")
    if not detekt:
        print("MISSING_ENV: set DETEKT_JAR to the Detekt command-line jar", file=sys.stderr)
        return 2
    compiler = shutil.which("kotlinc")
    if compiler is None:
        print("MISSING_TOOL: kotlinc is not on PATH", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory)
        for command in commands(output, Path(compiler), detekt):
            status = subprocess.run(command, check=False).returncode
            if status != 0:
                return status
        report = output / "lint.json"
        with report.open("wb") as findings:
            syntax = ("checks/kotlin_syntax_lint.py", "--rules", "checks/rules", "core", "edge")
            lint = subprocess.run((*SCRIPT, *syntax), stdout=findings, check=False)
        # The lint gives 1 for a recorded finding too, so the baseline command decides.
        if lint.returncode not in {0, 1}:
            return lint.returncode
        baseline = ("checks/finding_baseline.py", "check", "--baseline", "baseline.tsv")
        return subprocess.run((*SCRIPT, *baseline, "--report", report), check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
