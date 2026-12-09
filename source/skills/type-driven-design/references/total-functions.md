# Make the operation total

Write the signature first. For each input the type permits, ask what result
the implementation can return. An assertion, a partial lookup, or an
“impossible” arm points to a mismatch between the signature and the operation.

## Remove a question the caller already answered

A shipping label needs a destination. An order draft can lack one. If every
printer checks for a destination, the printer accepts too many orders.

```text
prepare  : Draft -> MissingDestination | Ready
Ready    = { destination: Destination, items: PackedItems }
label    : Ready -> Label
```

Have preparation construct `Ready` with the destination itself. Keep the
constructor under the owner of preparation. A wrapper around a draft with an
optional destination still forces the printer to handle absence. A closure
that captures a checked but mutable draft can lose the guarantee too. Capture
the immutable value. Try passing a draft directly to `label`.

If missing destinations are a legitimate result of the operation, include
that case in its output. Never invent a destination to make the function total.

## Decide once when alternatives remain

Suppose several consumers print a label whenever a request isn't a pickup.
Adding digital delivery would silently authorize printing. Replace that
negative test with one decision owned by fulfillment.

```text
Fulfillment = Pickup(Store) | Ship(Ready)
Dispatch    = CollectAt(Store) | Print(Label)

plan : Fulfillment -> Dispatch
plan(Pickup(store)) = CollectAt(store)
plan(Ship(ready))   = Print(label(ready))
```

Pass the plan to the effect adapter. Callers that only forward the plan need
no branches. When callers supply different behavior, a single exhaustive fold
can require one typed handler per case. Keep the handler set closed and
mandatory. An optional callback or a dictionary with a fallback loses coverage.
Choose handlers at the leaves where policy can differ. Sharing an action
today does not mean every future descendant should inherit it.

## Make the next change expose omissions

Add `Digital(Recipient)` to the input in a temporary compiler fixture. Leave
`plan` unchanged. Check that the build rejects the missing case, then handle
it and compile again. When exhaustiveness is a warning, require it to fail
the check. For a fold, check twice. First leave the dispatcher unchanged.
Then extend its signature and implementation with the required handler.
Each unchanged policy owner should now fail at its call site. If it still
compiles, look for a default, overload, or handler for a whole subtree.

A guarded pattern covers only the values satisfying its guard.
A wildcard, a parent-type match, a string pattern, or a predicate chain can
accept new cases silently. Check what the compiler actually covers.

Keep checks for genuinely new facts, such as a permission that can expire
before a write. Evaluate the fact at the effect boundary and preserve evaluation
order, cancellation, and cleanup. Where static coverage is unavailable, test
every declared case and unknown external input. Report the runtime limit.

## Further reading

Alexis King explains how to strengthen a partial function's input in
[Parse, don't validate](https://lexi-lambda.github.io/blog/2019/11/05/parse-don-t-validate/).
[Names are not type safety](https://lexi-lambda.github.io/blog/2020/11/01/names-are-not-type-safety/)
shows why consumers need access to the structure that proves the invariant.
