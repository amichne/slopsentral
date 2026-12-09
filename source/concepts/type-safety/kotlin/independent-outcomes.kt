package observation

sealed interface Format {
    data object Done : Format
    data class Failed(val cause: FormatFailure) : Format
}

enum class FormatFailure { InvalidSource, WriteDenied }
enum class TestFailure { AssertionFailed, TimedOut }
enum class ReadFailure { PermissionDenied, Disconnected }

sealed interface Exit {
    sealed interface TestExit : Exit
    data object Passed : TestExit
    data class FormatFailed(val cause: FormatFailure) : Exit
    data class TestsFailed(val cause: TestFailure) : TestExit
}

sealed interface Observation {
    data class Compared(val changes: Changes) : Observation
    data class Unreadable(val cause: ReadFailure) : Observation
}

enum class Changes { None, Source, Tests, Both }
data class Report(val exit: Exit, val observation: Observation)

fun run(
    format: () -> Format,
    test: () -> Exit.TestExit,
    observe: () -> Observation,
): Report {
    val exit = when (val result = format()) {
        Format.Done -> test()
        is Format.Failed -> Exit.FormatFailed(result.cause)
    }
    return Report(exit, observe())
}

interface Attribution {
    fun observed(exit: Exit, changes: Changes)
    fun unavailable(exit: Exit, cause: ReadFailure)
}

fun Report.publish(to: Attribution): Unit = when (val result = observation) {
    is Observation.Compared -> to.observed(exit, result.changes)
    is Observation.Unreadable -> to.unavailable(exit, result.cause)
}
