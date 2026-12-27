---
name: technical-documentation
description: "Create or revise repository documents, proposals, specifications, runbooks, references, or source-backed diagrams. Use for document structure, source coverage, generated references, and reader comprehension."
---

# Technical Documentation

Write the smallest document supporting one reader action or decision.
Own document structure and source coverage.
Use controlled-technical-writing for prose assessment and code-knowledge-base for claims pinned to source evidence.
Use reviewable-artifacts for a standalone HTML review page.

## Workflow

1. Identify the reader, action or decision, artifact, sources, and destination.
   Resolve routine choices from repository conventions. Ask only when missing information changes purpose or authority.
2. Inspect code, schemas, commands, configuration, tests, and existing documents before prose.
   Reuse existing document, glossary, and generation owners.
   Label claims as current behavior, accepted decisions, proposals, or unresolved gaps.
   For requested broad coverage, map functional areas to existing explanations or named gaps.
   Trace representative entrypoints through owners, state, dependencies, failures, and recovery;
   page, claim, and package counts do not show that those mechanisms are explained.
   Generation and rewrites use controlled-technical-writing to reuse or bootstrap
   the repository glossary before drafting.
3. Preserve structure that supports the reader action. For new or restructured documents, use
   [document-contracts.md](references/document-contracts.md).
   For specifications, state the decision and evidence first.
4. For API or command references, generate from their authoritative registry when one exists.
   Change the generator for generated pages. Derive diagrams from real components, states, calls, or schemas.
5. Connect mechanisms to consumers, invariants, source, and executable evidence.
   When the repository keeps claims in `AGENTS.claims` ledgers, use code-knowledge-base
   to find and update the claims that a changed document hosts. Reject incomplete evidence.
   Examine commands, examples, links, and claims against source.
   Run the repository's documentation checks after changing generated pages.
6. Apply controlled-technical-writing's source and terminology checks.
   Run the repository's prose checks; use the bundled assessment when requested
   or required by policy, and keep that report. Do not require a new assessment
   toolchain for a small wording edit.
7. For a substantial document, use [reader-testing.md](references/reader-testing.md) to assess comprehension without conversation context.
   Report unresolved reader questions and distinguish a simulated review from human evidence.

## References

- For a new document or a changed document type, read [page-structures.md](references/page-structures.md).
- For house style or agent reference material, read [prose-structure.md](references/prose-structure.md).

## Completion

The document states its reader action and supports material claims with sources.
Links from existing documents reach a new document, and generated content keeps its source owner.
Generation and rewrites reuse or establish a source-backed glossary, or report
why terminology coverage remains incomplete. A short prose edit needs no new glossary.
Report commands as passed, failed, skipped, or not run.
Separate a successful build, prose measurements, and reader comprehension.
Label examples that did not run and operational steps without runtime evidence.
Editing documentation does not authorize publication.

Read [provenance.md](references/provenance.md) before an upstream import.
