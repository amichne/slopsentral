package cache

sealed interface Read {
    sealed interface Hit : Read
    data object Fresh : Hit
    data object Stale : Hit
    data object Miss : Read
}

fun <R> Read.fold(fresh: () -> R, stale: () -> R, miss: () -> R): R = when (this) {
    Read.Fresh -> fresh()
    Read.Stale -> stale()
    Read.Miss -> miss()
}

enum class Display { Cached, Empty }
enum class Retry { Use, Refresh, Fetch }

fun display(read: Read): Display = read.fold(
    fresh = { Display.Cached },
    stale = { Display.Cached },
    miss = { Display.Empty },
)

fun retry(read: Read): Retry = read.fold(
    fresh = { Retry.Use },
    stale = { Retry.Refresh },
    miss = { Retry.Fetch },
)
