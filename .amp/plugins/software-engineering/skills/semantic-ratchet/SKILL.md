---
name: semantic-ratchet
description: "Use when a later operation depends on validation, authorization, normalization, lookup, or a state check. Trace the established fact to its consumer and close any path that bypasses the check or loses the fact."
---

# Semantic Ratchet

Identify the fact a producer establishes and the operation that relies on it.
Use `type-driven-design` for general modeling decisions. Use this procedure
to determine whether the consumer can still accept an unproven value.

## Trace the fact

1. Locate the predicate, the checked value, and the successful result. Name
   exactly what the check establishes and for how long. Keep a local observation
   local when no later operation needs it.
2. Follow that value through transformations to the consumer. Inspect the
   consumer's actual precondition. A primitive or a repeated check alone
   cannot establish proof loss. For review, read the
   [audit checklist](references/audit-checklist.md).
3. Try to reach the operation without the check. Inspect alternate constructors,
   copying, mutation, deserialization, and raw extraction. If the contract
   already excludes the misuse, keep it. If the flow or obligation is unclear,
   report the missing evidence.
4. When choosing how to preserve the fact, read
   [proof discipline](references/proof-discipline.md). Make success yield a
   value that only the invariant owner can create. Require it at the consumer
   and carry it through intermediate calls. Recheck a changed resource or
   expired permission at the effect that needs current evidence.
5. For an authorized change, follow the [refactor playbook](references/refactor-playbook.md).
   When a concrete enforcement example helps, read the
   [API proof](references/api-proof-example.md) for its accepted and rejected payloads.
   For accepted and rejected calls in one language, use the skill for that language.

## Completion

For design or read-only review, show the producer, consumer obligation, path,
possible bypass, and proposed rejection check. Stay within the requested scope.
For implementation, verify that a legal call still works and the bypass fails
for the intended reason. Name the trusted construction boundary and any
remaining assumptions. A capability alone cannot guarantee fresh authorization,
single use, or unchanged external state.
