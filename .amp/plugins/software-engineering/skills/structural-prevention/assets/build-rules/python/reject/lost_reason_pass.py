from .limits import Limit, take


def ignored(limit: Limit) -> int:
    value = 0
    try:
        value = take(limit)
    except ValueError:
        pass
    return value
