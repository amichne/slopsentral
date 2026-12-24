---
name: structural-prevention
description: "Use when a class of defect keeps returning and the build must reject it: JSON or serialized shapes that drift between languages, hand-written copies of one contract, a new lint over code with existing violations, or a baseline that must only shrink."
---

# Structural Prevention

Make the build reject a class of defect, so that no reviewer or run-time check
has to find the next one. Use `type-driven-design` for one operation inside one
language. Use `semantic-ratchet` to carry one checked fact to its consumer. Use
this procedure when the defect can return anywhere in the repository.

## Choose the mechanism

Take the first one that can exclude the defect:

1. **Remove the second author.** When two places state the same fact, keep one
   and generate the other. For a serialized shape, read
   [shared shapes](references/shared-shapes.md).
2. **Remove the route.** Change a signature so that the wrong call does not
   compile. A typed entry replaces a function that returns raw text.
3. **Reject the syntax.** When a type cannot express the rule, write a static
   rule. Use `ast-grep` or the parser of the language's own compiler.

Do not add a run-time check for a fact that the build can know. Data from
outside the build still needs one parser at its boundary.

## Make it hold

Each prevention needs these five parts. Name the file or command for each one.

- **Authority:** one declaration owns the rule or the shape.
- **Detector:** a command in the normal build fails on a violation. It must also
  fail when it did not read a file, or found nothing to read.
- **Bypass check:** list the ways around the mechanism, and close each with a
  type or a detector. State the routes that stay open.
- **Existing violations:** repair them all in the same change when you can. When
  you cannot, record exact counts with
  [the baseline command](references/finding-baseline.md).
- **Break test:** make each wrong change in a disposable copy and require the
  build to reject it. Include a stale copy, a renamed field, a new variant, and
  each bypass. An unchanged control must pass.

A rule must state the harm that it prevents. Before you adopt one, run it on the
repository and read a sample of the findings. If legal code matches, correct the
rule. Do not record false findings in a baseline.

## Completion

Report the mechanism, the five parts, and each break test with the message that
rejected it. Name every open bypass, and each claim that rests on the detector
and not on a compiler. A detector that no required build runs prevents nothing.
