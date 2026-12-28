# Type-driven design principles

These are the full rules behind the always-on type-driven design instruction.
Apply them to all code you write or review, in any language. When code you
change already violates one, bring the changed path into compliance and name
the violations that remain outside it.

## Never move a failure right

No change may make the build catch a mistake later than it does now, or miss
it. From left to right, a mistake is caught by the compiler or type checker,
static analysis, the build graph, a test, or execution. A rule that a person or
an agent must remember is not enforced.

A choice is style only when the build rejects the same mistakes before and
after it. Follow the repository's convention for style. A convention never
decides a boundary. Block or expression body is style. A catch-all branch, a
default argument, an optional field, and a cast are not: each can accept a
mistake that the build would reject.

For a change to a signature, a type, a check, or the configuration of a check,
answer these questions:

1. Which mistake does the change make possible? Write it as a program, with the
   closest correct program beside it.
2. Where is it caught before the change, and where after? Run both programs.
3. If it is caught later, can the build know the fact? Then reject the change.
   Parse a fact that only the outside world knows once, at the boundary.
4. Does the rule reject correct code? Then correct or withdraw the rule, and
   give that correct program as the evidence.

These reasons never justify a move to the right: convention, shorter code, a
faster build, existing violations, "temporary", "a test covers it", and "this
cannot happen". Make a slow check faster with a cache or a smaller affected
set, and keep what it rejects. Record existing violations in a baseline that
can only shrink. A baseline counts findings, so it still passes when a check
becomes weaker. Prove a changed check with the mistakes that it rejected before.

A type is evidence only when a checked producer creates it. Keep a test until
the compiler rejects the same mistake.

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
- Give each serialized shape one author: the declaration that writes the bytes.
  When code in another language or build reads the shape, generate the reader's
  type from that declaration. Make the build fail when the generated copy is
  stale. A second hand-written copy, or a run-time shape check between two parts
  of one build, hides the drift until execution. Data from outside the build
  still needs one parser at its boundary.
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
- Never let a fallback claim certainty. A fallback runs because no test
  succeeded, and that is not evidence. This holds for a value after `?:` or
  `??`, a final `else`, a default argument, and a `catch`. Give each such place a
  state for doubt, such as `Unproven` or `Incomplete`, or a refusal. Reach a
  definite state, such as `Complete` or `NoMatches`, only through a branch that
  tests its evidence. If doubt is possible and the type cannot say it, add a
  state. When a complete search makes absence the evidence, name the absent
  case in its own branch, such as `null -> NoMatches`.
- Write a mapping over a finite domain as a total function that names every
  case, not as a lookup table that can miss.

## Compose without loss

- Prefer pure functions over immutable values. Chain fallible steps through the
  result type's `map` and `flatMap`, or the language's equivalent, instead of
  flags, sentinel values, or exceptions.
- Keep each function, lambda, and expression one closed value, so that a reader
  can move or extract it without a change of control flow. A jump ends only the
  function, lambda, or loop that owns it, and never leaves the middle of an
  expression. An early return names its reason.
- As a failure moves outward, map it into a type with at least as many
  distinguishable states. Each inner case maps to its own outer case and keeps
  the inner value. Never merge two failures into one or reduce a failure to a
  string, boolean, `null`, or generic error: erased information cannot be
  recovered.
