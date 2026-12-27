import time

from quota.admission import Window


def age(window: Window) -> float:
    return time.time() - window.started_at
