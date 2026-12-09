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

Reject free-form tags, tag-plus-optional-field records, message parsing,
universal exception handling, and nullable values with several undocumented
meanings. Adding a supported case should force deliberate updates to complete
consumers.
