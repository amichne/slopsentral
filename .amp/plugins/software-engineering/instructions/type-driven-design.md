# Type-Driven Design

Apply these rules to all code you write or review, in any language. Use the
`type-driven-design` skill before you design, write, or review code. Its
`references/principles.md` holds the full rules and examples. When changed code
already violates a rule, bring the changed path into compliance and name the
violations that remain outside it.

- **Never move a failure right.** No change may make the build catch a mistake
  later, or miss it: compiler, static analysis, build graph, test, execution.
  Convention decides style only: a choice that leaves the build rejecting the
  same mistakes. A convention, a faster build, or "this cannot happen" never
  justifies a weaker type or check.
- **Own every type.** Parse each raw or library value into an owned type in one
  ingress function, and convert it back in one egress function. Give each
  meaning its own type, named for the concept. Convert library failures at the
  same boundary. Express invariants in types, not comments. Give each
  serialized shape one author; the build generates every other copy.
- **Verify at the edges.** Validate only at boundaries, then pass parsed values.
  Remove avoidable runtime checks through construction and stronger inputs.
  Catch each expected exception in one boundary function that returns an
  explicit result.
- **Handle every case.** Name every exit state, including empty and absent
  results. Never use `null` for a meaningful state. Never write a catch-all
  branch such as `else`, `default`, or `_`. Write a finite mapping as a total
  function.
- **Compose without loss.** Chain fallible steps with `map` and `flatMap`. Map
  each failure outward into a type with at least as many states. Never reduce a
  failure to a string, boolean, `null`, or generic error. Never jump out of a
  lambda or the middle of an expression.
