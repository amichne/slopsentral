package core

/** The caller gives the time, so the same input always has the same result. */
class Window(val startedAt: Long, val length: Long)

sealed interface Admission {
    class Open(val remaining: Long) : Admission

    class Closed(val since: Long) : Admission
}

fun admit(window: Window, now: Long): Admission {
    val end = window.startedAt + window.length
    return if (now < end) Admission.Open(end - now) else Admission.Closed(now - end)
}
