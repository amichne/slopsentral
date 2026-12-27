from typing import cast

from .limits import Limit


def asserted(raw: object) -> Limit:
    return cast(Limit, raw)
