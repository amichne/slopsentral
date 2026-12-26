from .limits import Limit, take


def jumped(limit: Limit) -> int:
    try:
        return take(limit)
    finally:
        return 0
