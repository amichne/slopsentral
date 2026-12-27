from datetime import UTC
from datetime import datetime as instant


def now() -> float:
    return instant.now(UTC).timestamp()
