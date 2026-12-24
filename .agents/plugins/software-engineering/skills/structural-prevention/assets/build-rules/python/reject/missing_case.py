from .limits import Accepted, Parsed


def missing(parsed: Parsed) -> int:
    match parsed:
        case Accepted():
            return 1
    return 0
