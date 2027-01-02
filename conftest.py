"""Give every test the same user, so that no test depends on who runs it.

The real environment holds settings that change what a program does, such as `GIT_DIR` inside a hook or
a person's `UV_NATIVE_TLS`. Only the names below pass. They locate tools and caches, or carry HTTPS through a proxy.
"""

import atexit
import os
import re
import shutil
import tempfile
from pathlib import Path

KEPT = re.compile(
    r"""
    PATH | TMPDIR | VIRTUAL_ENV | PYTHONPATH | PYTHONDONTWRITEBYTECODE | PYTEST_\w+
    | JAVA_HOME(_\w+)? | GRADLE_USER_HOME | KOTLIN_\w+
    | UV_(CACHE_DIR|OFFLINE|PYTHON|PYTHON_INSTALL_DIR|PROJECT_ENVIRONMENT)
    | SLOPSENTRAL_\w+ | CLAIMS_\w+ | VALE_BIN | PKL_BIN | TEST_VALE_ARCHIVE | DETEKT_JAR | PI_BIN
    | (HTTPS?|NO|ALL)_PROXY | (https?|no|all)_proxy
    | SSL_CERT_FILE | SSL_CERT_DIR | GIT_SSL_CAINFO | NODE_EXTRA_CA_CERTS | JAVA_TOOL_OPTIONS
    """,
    re.VERBOSE,
)


def isolate() -> None:
    """Replace the environment. Each `pytest-xdist` worker inherits the result and keeps it."""
    home = Path(os.environ.get("SLOPSENTRAL_REAL_HOME") or Path.home())
    caches = {
        "SLOPSENTRAL_REAL_HOME": str(home),
        "XDG_CACHE_HOME": os.environ.get("XDG_CACHE_HOME") or str(home / ".cache"),
        "UV_PYTHON_INSTALL_DIR": str(home / ".local/share/uv/python"),
    }
    kept = {name: value for name, value in os.environ.items() if KEPT.fullmatch(name)}
    # A worker ends without its exit handlers, so the process that started it removes this directory.
    worker = "PYTEST_XDIST_WORKER" in os.environ
    user = tempfile.mkdtemp(prefix="test-user-", dir=Path.home() if worker else None)
    _ = atexit.register(shutil.rmtree, user, ignore_errors=True)
    synthetic = {
        "HOME": user,
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    os.environ.clear()
    os.environ.update(caches | kept | synthetic)


isolate()
