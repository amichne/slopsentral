from .limits import ZERO, Accepted, Parsed, Rejected, parse, take


def one_way_in() -> Parsed:
    return parse(1)


def every_case_named(parsed: Parsed) -> int:
    match parsed:
        case Accepted(limit):
            return take(limit)
        case Rejected():
            return ZERO.value
