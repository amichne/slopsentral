package buildrulesprobe

fun jumpedFromExpression(parsed: Parsed): Int {
    val value =
        take(
            when (parsed) {
                is Parsed.Accepted -> parsed.limit
                Parsed.Rejected -> return Millis.zero.value
            }
        )
    return value
}
