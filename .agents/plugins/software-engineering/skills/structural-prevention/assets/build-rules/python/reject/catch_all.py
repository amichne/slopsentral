from .limits import Accepted, Parsed


def hidden(parsed: Parsed) -> int:
    match parsed:
        case Accepted():
            return 1
        case _:
            return 0
