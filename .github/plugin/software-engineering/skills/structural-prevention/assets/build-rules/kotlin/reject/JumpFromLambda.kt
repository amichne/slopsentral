package buildrulesprobe

fun jumpedFromLambda(all: List<Parsed>): Int {
    all.forEach { parsed ->
        when (parsed) {
            is Parsed.Accepted -> return take(parsed.limit)
            Parsed.Rejected -> Unit
        }
    }
    return Millis.zero.value
}
