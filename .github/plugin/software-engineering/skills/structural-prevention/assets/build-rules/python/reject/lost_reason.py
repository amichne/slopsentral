from .limits import Limit, take


def lost(limit: Limit) -> int | None:
    try:
        return take(limit)
    except Exception:
        return None
