---
name: "openapi-contract-authoring"
description: "Create, revise, or review OpenAPI contracts, operations, component schemas, and compatibility. Use for constrained variants, typed errors, schema examples, or evidence-backed contract findings."
---

# OpenAPI Contract Authoring

Use the specification or its typed generator as the API contract authority.
Use one workflow for operations, component schemas, and contract review.
A review request authorizes inspection and evidence collection, not implementation.

## Workflow

1. Find the owning source, callers, existing specification, schemas, generator, and repository policy.
   Reuse the canonical specification or typed generator for an existing API.
   Create a new contract owner only when the requested API has none.
2. Name the OpenAPI version, schema dialect, supported keywords, and acceptance command.
3. For review, trace domain concepts, finite variants, constraints, legal transitions,
   and expected failures in the current contract. For authoring, define the changed contract before schema syntax.
4. Reuse named components for shared identifiers, envelopes, errors, and variant families.
   Before changing a shared component, inspect its affected operations and generated consumers.
5. When an operation changes, cover its parameters, body, response, headers,
   status codes, security, and examples. A component-only change does not require remodeling unrelated operations.
6. For each changed invariant, choose the strongest supported schema construct.
   In review, identify any invariant the existing construct admits incorrectly.
7. Run [the contract lint](#contract-lint) on the document, before a rating and after each edit.
8. Exercise valid examples and the nearest illegal payload with the repository's validator or generated consumer.
9. For review, report evidence-backed findings before scores or uncertain conclusions.
10. For authorized edits, change the canonical owner and regenerate its consumers.

## Schema Contract

Use `oneOf` for exclusive variants and a required discriminator for finite families.
Use `type` as the discriminator unless an established contract names another field.
Use `allOf` for intersections and `anyOf` only for intentional overlap.
Close object shapes unless the extension point has typed keys and values.
Constrain strings, numbers, arrays, maps, and finite codes.
Keep absent, null, empty, blank, and invalid values distinct.
Use null only when the domain defines its meaning.
Preserve the repository's OpenAPI profile and generator limits.

## Contract Lint

`uv run --locked --script scripts/openapi_lint.py [--accept FILE] DOCUMENT`
finds the mechanical part of these rules in one OpenAPI 3.0.x or 3.1.x file.
Run it from this skill's directory and give `DOCUMENT` as an absolute path.
It prints one JSON object. Each finding has a `rule`, `axis`, `pointer`, `line`, and `owner`.
`owners` lists the operations and components that use each owner.

| Outcome (exit code) | Meaning | Next action |
| --- | --- | --- |
| `CLEAN` (0) | No rule found a weakness. | Judge what the lint does not cover. |
| `FINDINGS` (1) | The listed places break a rule. | Correct the schema or accept the finding. |
| `UNRESOLVED_REFERENCES` (2) | A named `$ref` was not read. | Bundle the document or correct the reference. |
| `EMPTY_CONTRACT` (2) | No operation or schema exists. | Find the real document. |
| `NOT_OPENAPI`, `UNSUPPORTED_VERSION` (2) | The rules do not apply. | Use the validator for that format. |
| `UNREADABLE_INPUT`, `MALFORMED_INPUT` (2) | The file or its structure is unusable. | Correct the named problem. |
| `INVALID_ACCEPTANCE`, `INVALID_ARGUMENTS` (2) | The call is wrong. | Correct the acceptance file or arguments. |

Accept a finding only when the domain permits it, such as a null with a defined meaning.
The acceptance file is a YAML or JSON list. Each entry has exactly `rule`, `pointer`, and `reason`.
An entry that matches no finding becomes an `UNUSED_ACCEPTANCE` finding.

The lint is not an OpenAPI validator. It does not check examples or runtime behavior.

## References

- Read [operation contracts](references/operation-contracts.md) for requests, responses, errors, and security.
- Read [component ownership](references/component-ownership.md) for reusable schemas and generated models.
- Read [subtypes and constraints](references/subtypes-and-constraints.md) for schema keywords and profile differences.
- Read [invariant examples](references/invariant-examples.md) for variants, constrained values, collections, and forbidden payloads.
- Read [rating rubric](references/rating-rubric.md) for a requested score or review severity.
- Read [evidence and output](references/evidence-and-output.md) for findings and evidence limits.

The three bundled YAML fixtures use a non-null contract profile.
Their helper proves YAML parsing and that fixture policy only.
It does not prove full OpenAPI acceptance or generated-client behavior.

When checking or changing these bundled fixtures, run the scripts from this
skill's installed directory with uv and their bundled locks:

```sh
uv run --locked --script scripts/validate-yaml-examples.py
uv run --locked --script scripts/tests/test_validate_yaml_examples.py -q
```

The scripts declare PyYAML and pytest dependencies without a consumer project configuration.
For a target API, run the contract lint, and use its owning validator and generated consumers instead of
treating the bundled fixture checks as acceptance of that API.

## Completion

Name the source authority, protected invariant, accepted example, rejected example, and commands that ran.
Distinguish schema acceptance, generated-consumer compilation, runtime behavior, and inspection-only findings.
For review, name each admitted invalid state, file location, evidence, confidence, and concrete correction.
Use `unknown` when evidence cannot support a rating axis.
