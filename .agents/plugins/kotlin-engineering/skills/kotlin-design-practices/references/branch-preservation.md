# Branch Preservation

First remove any test that a more precise parameter type would settle.
For the alternatives that remain, use an exhaustive `when` expression on
a sealed type or enum. Return the result directly.

```kotlin
sealed interface CacheRead<out T : Any> {
    data class Hit<T : Any>(val value: T) : CacheRead<T>
    data object Expired : CacheRead<Nothing>
    data object Miss : CacheRead<Nothing>
}

enum class CacheAction { Serve, Refresh, Fetch }

fun <T : Any, R : Any> CacheRead<T>.fold(
    hit: (CacheRead.Hit<T>) -> R,
    expired: () -> R,
    miss: () -> R,
): R = when (this) {
    is CacheRead.Hit -> hit(this)
    CacheRead.Expired -> expired()
    CacheRead.Miss -> miss()
}

fun <T : Any> action(read: CacheRead<T>): CacheAction = read.fold(
    hit = { CacheAction.Serve },
    expired = { CacheAction.Refresh },
    miss = { CacheAction.Fetch },
)

fun <T : Any> serve(hit: CacheRead.Hit<T>): T = hit.value
```

The cache adapter observes freshness at read time. Only a hit supplies a value.
The signature of `serve` removes the need for a second test. If freshness must
hold at a later effect, establish it there. A past read cannot guarantee it.

Use the direct `when` for a single decision. When several operations need
their own handlers, the fold makes each caller supply all three functions.
Add a sibling `Unavailable` to `CacheRead` in a compiler fixture. The compiler
should reject the incomplete `when` in `fold`. Add a required handler and
dispatch to it. Now `action` should fail until it supplies that handler.
An `if` testing for a miss,
a subjectless `when`, or an `else` could silently route the new case to an old
action. Matching an open parent can hide new subtypes too.

When an external predicate is unavoidable, check the repository's Kotlin
language version before using a guard. A guarded subtype branch needs an
unguarded branch for the remainder of that subtype. For older language
versions, evaluate the predicate inside that case. Translate unknown external
strings at ingress before matching on a closed type.

A predicate may read time, consume input, or mutate state. Preserve evaluation
count and order. Follow the [expression-flow policy](expression-flow.md)
for early returns. Preserve cleanup and transaction behavior inside `use`
and `try/finally`. Check the affected behavior and compiler diagnostics.
