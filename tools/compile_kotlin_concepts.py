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
"""Compile legal Kotlin concepts and verify the exact forbidden diagnostic."""

import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
from pathlib import Path

root = Path(__file__).resolve().parents[1]
# These compilations end before the optimizing JIT pays for itself; the first tier alone uses less CPU.
SHORT_LIVED_JVM = "-XX:TieredStopAtLevel=1 -XX:+UseSerialGC"


def compiler_environment(compiler: str) -> dict[str, str]:
    inherited = os.environ.get("JAVA_OPTS", "")
    return {
        **os.environ,
        "JAVA_OPTS": f"{SHORT_LIVED_JVM} {inherited}".strip(),
        "PATH": str(Path(compiler).parent) + os.pathsep + os.environ.get("PATH", ""),
    }


def compile_concept(compiler: str, source: Path, output: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [compiler, str(source), "-d", str(output)],
        env=compiler_environment(compiler),
        capture_output=True,
        text=True,
        check=False,
    )


def main() -> int:
    compiler = shutil.which(sys.argv[1] if len(sys.argv[1:]) == 1 else "kotlinc")
    if compiler is None or len(sys.argv[1:]) > 1:
        msg = "compile-kotlin-concepts: compiler unavailable or invalid arguments"
        raise SystemExit(msg)
    sources = sorted((root / "source/concepts").rglob("*.kt"))
    if not sources:
        msg = "compile-kotlin-concepts: no Kotlin concepts found"
        raise SystemExit(msg)
    forbidden = root / "tools/fixtures/kotlin-concepts/non-exhaustive-sealed-when.fail.kt"
    # Each compilation is its own process with its own output, so they can run side by side.
    with tempfile.TemporaryDirectory() as temporary, ThreadPoolExecutor(os.cpu_count()) as pool:
        rejection = pool.submit(
            compile_concept, compiler, forbidden, Path(temporary, "unexpected.jar")
        )
        outputs = (Path(temporary, f"concept-{index}.jar") for index in range(len(sources)))
        compiled = pool.map(compile_concept, repeat(compiler), sources, outputs)
        for source, result in zip(sources, compiled, strict=True):
            print(result.stdout + result.stderr, end="", file=sys.stderr)
            if result.returncode:
                print(f"compile-kotlin-concepts: rejected {source.relative_to(root)}")
                raise SystemExit(result.returncode)
        rejected = rejection.result()
        if rejected.returncode != 1 or "must be exhaustive" not in rejected.stderr:
            msg = "compile-kotlin-concepts: expected exhaustive-when diagnostic missing"
            raise SystemExit(msg)
    result = subprocess.run(
        [
            "node",
            str(root / "source/skills/negative-capability-proof/scripts/check-kotlin-proof.mjs"),
        ],
        env=compiler_environment(compiler),
        check=False,
    )
    if result.returncode:
        raise SystemExit(result.returncode)
    print(f"OK Kotlin concepts: {len(sources)} compiled; sealed-when misuse rejected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
