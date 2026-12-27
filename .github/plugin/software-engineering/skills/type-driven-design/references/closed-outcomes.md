# Closed Outcomes

Use a closed, discriminated family when the supported values or shapes are
finite. Each case owns exactly the data legal for that case, and consumers that
promise complete handling must be exhaustive.

Expected parse, validation, authorization, conflict, unsupported-variant,
transition, and recoverable dependency failures are domain outcomes. Give each
failure a stable identity and the facts needed to handle it, such as a field
path, conflict key, retryability, or source cause. Reserve exceptions, panics,
and traps for defects, violated internal assertions, resource exhaustion, or an
established platform contract.

Derive accepted external tags from the local cases. Return a named failure for
an unknown tag at ingress. Convert platform nulls to named outcomes there too.
Map every closed case explicitly. Avoid catch-all branches and partial lookups.

For example, a booking lookup can return `Found(Booking)`, `Missing`,
`Denied(AccessFailure)`, or `TimedOut(Timeout)`. Only `Found` supplies a
booking. A display operation can map it to a summary while preserving the
other three cases. If the caller has its own failure family, give each inner
failure a distinct outer case that retains the inner value. Render a message
only at the output edge.

## Check which outcomes can coexist

List the combinations before naming the cases. When an action and a later
observation can succeed or fail independently, return a record containing
both results. Keep prerequisite failures outside that record if the action
never began. A single failure channel or a success-only chain can skip the
observation or erase the earlier failure.

For example, a batch can finish, fail during preparation, or fail during
delivery. Every exit may have written data. Join those exits at one call
to observe the changes. Pair the original exit with either observed changes
or the observation failure. Let the caller use observed changes on *every*
exit. Only a successful observation can establish that nothing changed.
Show the path where both operations fail and how the caller recovers each fact.

Try producing each outcome at the adapter. A private constructor with no
factory can leave every normal return path impossible. Use a concrete value,
a lawful factory, or an explicit type parameter for data the adapter owns.
Derive dependent fields from their evidence. An independent edit list beside
an observation failure would let a caller invent changes it never saw.

For each product, try constructing every pairing from outside the owner.
If a later step needs an earlier success, nest its result inside that success.
For example, use `Unreadable(cause) | Observed(changes, saveOutcome)`
when saving requires observed changes. A separate save field permits
`Unreadable` with `Saved`. Omit the field entirely when the caller saves later.

Reject free-form tags, tag-plus-optional-field records, message parsing,
universal exception handling, and nullable values with several undocumented
meanings. Adding a supported case should force deliberate updates to complete
consumers.
