package scheduling

enum class Job { Import, Export }
sealed interface Jobs {
    data object Empty : Jobs
    data class Batch(val first: Job, val rest: Jobs) : Jobs
}

enum class Source { Network, Recovery }
sealed interface Admission {
    data class RejectedEmpty(val source: Source) : Admission
    data class Ready(val batch: Jobs.Batch) : Admission
}

fun admit(source: Source, decoded: Jobs): Admission = when (decoded) {
    Jobs.Empty -> Admission.RejectedEmpty(source)
    is Jobs.Batch -> Admission.Ready(decoded)
}

enum class Attempt { Completed, Busy }
sealed interface Next {
    data object Finished : Next
    data class Enqueue(val batch: Jobs.Batch) : Next
}

fun work(batch: Jobs.Batch, attempt: (Job) -> Attempt): Next = when (attempt(batch.first)) {
    Attempt.Busy -> Next.Enqueue(batch)
    Attempt.Completed -> when (val rest = batch.rest) {
        Jobs.Empty -> Next.Finished
        is Jobs.Batch -> Next.Enqueue(rest)
    }
}
