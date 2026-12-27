# Proof-Carrying Domain Values

Give each domain concept one owned type, even when every raw value is valid.
For example, a booking and a guest can both have UUIDs. The signature
`assign(BookingId, GuestId)` should reject a guest ID in the first position.
When the same booking reaches billing, keep its `BookingId`. A change of
caller alone gives the value no new meaning.

Prefer a representation that excludes the illegal shape intrinsically. A
non-empty collection with a required head and a tail gives callers direct
access to the first element. An opaque scalar parser
establishes its predicate only through its trusted construction boundary.
Preserve that distinction in the claimed proof.

## Rules

- Keep unchecked construction private to the owning boundary.
- Make parsing or creation return either the proven value or a finite failure.
- Normalize during construction so downstream code cannot observe an
  unnormalized valid value.
- Keep the primitive carrier hidden until an outer adapter must serialize it.
- Use a small shared trait or protocol only when several real domain values need
  the same proven behavior.
- Prefer a compact domain vocabulary reused across many endpoints over one
  wrapper per call site.

A type alias, comment, naming convention, or validator that returns the original
primitive does not preserve proof. In dynamic languages, use opaque module
construction, branded values, closed records, schemas, and executable boundary
checks to create the strongest available barrier.

## Review Questions

- Can two same-shaped values with different meanings be exchanged accidentally?
- Can callers construct an invalid or unnormalized instance?
- Does a successful check return the stronger value directly?
- Is raw extraction confined to serialization or another explicit edge?
