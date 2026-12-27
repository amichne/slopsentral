# Expression Flow

Prefer expression-body functions when each path produces the declared result.
Eliminate conditions the input type can settle. Use an exhaustive subject
`when` for finite alternatives. Keep an `if` only for a genuine predicate
that the types cannot settle, such as a fresh measurement at an adapter.
Keep public result types explicit.

## Local policy

- Keep each function, lambda, and expression one closed value. A reader can then
  move or extract it without a change of control flow.
- Prohibit a return that leaves a lambda. Give the lambda a result, and decide outside it.
- Prohibit a return from the middle of an expression, such as `Ok(parse(raw ?: return Absent))`.
  Bind the value first, or combine the outcomes.
- Prohibit a binding whose fallback returns no reason, such as `val x = find(name) ?: return null`.
  Return an outcome that names why the value is absent.
- `val x = find(name) ?: return Rejected(NOT_FOUND)` is legal. The jump ends its own
  function, and the outcome keeps the reason. So is `val x = it ?: return@map Absent`
  in the lambda that `map` owns.
- Preserve evaluation order, smart casts, cancellation, resource cleanup, and transaction behavior during a rewrite.
- At a nullable interoperability boundary, use `value?.let { ... } ?: Missing`
  only when the successful result cannot be null.
- If the external contract permits a successful null result, use an explicit
  branch to distinguish it from absence, then translate both into named non-null
  domain cases. Core expressions consume those cases, not nullable state.
- Do not replace a prohibited return with `!!`, an unchecked cast, or a concealed exception.
- Keep block bodies when resource management or several effects need explicit statements.

An Elvis return exits its named function early.
An unlabeled return inside an inline lambda exits the enclosing function.
The policy rejects the second form. It rejects the first only when the return discards
the reason or leaves the middle of an expression.

## Scope selection

| Function | Object access | Result | Local purpose |
| --- | --- | --- | --- |
| `let` | Named argument or `it` | Lambda result | Transform a value or handle a non-null input |
| `run` | Receiver `this` | Lambda result | Compute a result from receiver operations |
| `apply` | Receiver `this` | Original object | Configure a fresh object before it escapes |
| `also` | Named argument or `it` | Original object | Express a visible side effect at the adapter |

Non-extension `run` groups local statements into an expression without a receiver.
Keep `apply` mutation local to construction. Keep `also` effects outside pure decisions.
Do not use either function to discard a fallible operation's result.
Name lambda arguments when `it` obscures the owner.
Avoid nested scope functions and long chains that obscure receivers or results.
Use a direct call when a scope function adds no meaning.

## Source and synthesis

The [official scope-function guide](https://kotlinlang.org/docs/scope-functions.html) defines receivers, results, selection, and nesting risks.
This repository adds expression-body preference, the closed-value rules for returns, and the effect restrictions.
These local restrictions are not claims that Kotlin rejects the syntax.
