"""Only this directory can read the clock."""

import time

from quota.admission import Admission, Window, admit


def admit_now(window: Window) -> Admission:
    return admit(window, time.time())
