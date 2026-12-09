# API boundaries and invariant decomposition

For each operation, record these facts together:

| Obligation | Required decision |
| --- | --- |
| Input fact | What callers must already prove |
| Owner | Type or module permitted to establish it |
| Construction | Parser, constrained constructor, or legal transition |
| Success | Stronger representation retained by every consumer |
| Failure | Finite cases with evidence specific to each case |
| Effects | Explicit capabilities and when they may run |
| Proof | Accepted example and independently specified forbidden path |

Choose a member for intrinsic behavior, a pure module function for operations
spanning peers, a factory for refinement, and a capability for retained effects
or policy. Receiver syntax never establishes ownership. A generic abstraction
must eliminate an observed duplication while preserving the same obligations.

A success map changes only success. A fold names every variant. A zip or traversal
states ordering, short-circuit or accumulation behavior, and whether effects have
already occurred. Preserve failure identity unless a declared transformation
refines it. Avoid universal error bags that admit meaningless combinations.

Closures capture immutable domain values only in the core. Inject effect
capabilities at the orchestration boundary. Name callback invocation count,
ordering, lifetime, cancellation, and escape behavior when those affect the
contract. Test that a rejected precondition never calls the effect. A function
type alone does not establish purity; language enforcement varies.

Isolate each operation that can throw in a boundary function. Catch only the
specific expected exceptions from that operation. Translate each into an owned
failure with its evidence. Let defects, interruption, and cancellation propagate.
Never manufacture a stronger value when an operation fails.

For example, let `reserve(AvailableRoom, GuestId)` produce a reservation or
a conflict. Pass the successful reservation to the storage adapter with a
success-only operation such as `flatMap`. A conflict skips storage. A write
failure remains distinguishable from a conflict. Verify both paths and the
order of effects.
