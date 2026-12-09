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

## Choose what survives a declaration

Separate authoring, binding, and use. Classify a closure by when it runs
and what it returns. Two forms support reuse and inspection equally well.

- A builder `Fields -> Expr` can take the required capability as its receiver.
  Keep the unbound function. Invoke it once at each declaration with that
  owner's fields. It builds data such as `Equals(fields.color, Blue)`.
- A portable expression such as `Equals(ColorKey, Blue)` can carry a typed
  symbolic field. Resolve the symbols once for each owner during setup.

Both produce inspectable data before use. Show the node and its interpreter.
Keep each owner's resolved handles private with the operation that reads them.
The bound plan takes no second owner. Explanation and evaluation interpret
the same nodes. Neither invokes author code. A stored predicate
`Row -> Boolean` still runs on every row, even when wrapped in a named node.
Use that form only when consumers need invocation alone.

Trace both directions across a call. A private handle escapes when the plan
passes it to a reader supplied by its caller. Try implementing that reader
outside the module and retaining the argument. Close the plan over the
owner's reader instead. Take immutable request data as input. If two owners
have the same static type, that type alone cannot prove instance identity.

Check the whole public surface, including the owner's lower-level API.
Try `second.use(first.resolve(key))`. If that compiles, replace the public
resolve/use pair with `owner.bind(key) -> BoundOperation`. Keep resolution,
the handle type, and handle consumption private inside the owner. Expose
only the operation on the bound value. No public or overridable signature
should accept or return the owner's handle.

## Keep effects explicit

Closures capture immutable domain values only in the core. Inject effect
capabilities at the orchestration boundary. Name callback invocation count,
ordering, lifetime, cancellation, and escape behavior when those affect the
contract. If the rejection path lacks the capability to invoke an effect,
verify that restriction at the module boundary. Otherwise check invocation
behavior directly. A function type alone does not establish purity.

Isolate each operation that can throw in a boundary function. Catch only the
specific expected exceptions from that operation. Translate each into an owned
failure with its evidence. Let defects, interruption, and cancellation propagate.
Never manufacture a stronger value when an operation fails.

For example, let `reserve(AvailableRoom, GuestId)` produce a reservation or
a conflict. Pass the successful reservation to the storage adapter with a
success-only operation such as `flatMap`. A conflict skips storage. A write
failure remains distinguishable from a conflict. Verify both paths and the
order of effects.
