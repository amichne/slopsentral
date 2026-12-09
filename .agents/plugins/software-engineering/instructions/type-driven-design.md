# Type-Driven Design

When available, use the `type-driven-design` skill before designing, writing,
or reviewing code. Add language-specific skills for the implementation.

Apply these rules to all code you write or review, in any language. When code
you change already violates one, bring the changed path into compliance and
name the violations that remain outside it.

## Own every type

- Domain code holds only types the project owns. A primitive, standard-library
  type, or library type enters through one ingress function that parses it into
  an owned type and leaves through one egress function. A raw type appears only
  in those functions and as the private storage of an owned type.
- Give a value its own type even when every raw value is valid and nothing is
  parsed.
- Convert library failures into owned failure types at the same boundary, so no
  caller depends on a library's error type.
- Name a type after the concept it carries, not its carrier or its caller. Values
  with one meaning and one invariant share one type everywhere: a single
  `CorrelationId`, not `OrderCorrelationId` and `PaymentCorrelationId`. Values
  with different meanings keep distinct types even on the same carrier: a
  `BankDepositId` is never a `CorrelationId`, though both hold a UUID. If
  swapping two values would be a bug, they need distinct types.
- Express an invariant in a type, not a comment. A comment may explain why; it
  never states a rule that a type could enforce.

## Verify at the edges

- Work back from the operation that could fail. Make every path to it carry
  the required evidence. Keep narrowing the contract until the compiler,
  strict checker, or complete dependency graph excludes the misuse. Do not
  add a unit test to restate a fact already proved by that structure.
- Eliminate avoidable runtime checks through construction and stronger inputs.
  For a decision over a closed type, use one compiler-checked exhaustive
  function. A test for one variant can silently admit a future case.
- Do runtime verification only at boundaries, with one consistent parse pattern
  per kind of input. Interior code receives parsed values and never validates
  them again.
- Isolate each operation that can throw in one boundary function. It catches the
  specific exceptions that operation can raise and returns an explicit result;
  nothing else throws or catches expected failures. Let cancellation and
  programming defects propagate.

## Handle every case

- Enumerate every exit state of an operation as a named case, including empty
  and absent results. Represent absence as `None` or a named case. Never use
  `null` for a meaningful state; convert platform nulls at the boundary.
- Handle every case by name. Never write a catch-all branch: `else`, `default`,
  `_`, or a final `else` that stands for every remaining case. Parse open input,
  such as a string or integer, into a closed type first: derive the recognized
  values from the closed type's cases and return a named failure for the rest.
- Write a mapping over a finite domain as a total function that names every
  case, not as a lookup table that can miss.

## Compose without loss

- Prefer pure functions over immutable values. Chain fallible steps through the
  result type's `map` and `flatMap`, or the language's equivalent, instead of
  flags, sentinel values, or exceptions.
- As a failure moves outward, map it into a type with at least as many
  distinguishable states. Each inner case maps to its own outer case and keeps
  the inner value. Never merge two failures into one or reduce a failure to a
  string, boolean, `null`, or generic error: erased information cannot be
  recovered.
