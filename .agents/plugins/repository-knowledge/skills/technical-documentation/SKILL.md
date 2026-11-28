---
name: technical-documentation
description: "Create or revise repository documents, proposals, specifications, runbooks, source-backed diagrams, or documentation sites. Use for document structure, source coverage, site navigation, rendered or published-site verification, and reader comprehension."
---

# Technical Documentation

Write the smallest document supporting one reader action or decision.
Own document structure, source coverage, and documentation sites.
Use controlled-technical-writing for prose assessment and code-knowledge-base for source-backed OKF bundles.
Use reviewable-artifacts for a standalone HTML review page.

## Workflow

1. Identify the reader, action or decision, artifact, sources, and destination.
   Resolve routine choices from repository conventions. Ask only when missing information changes purpose or authority.
2. Inspect code, schemas, commands, configuration, tests, and existing documents before prose.
   Reuse existing document, navigation, glossary, and generation owners.
   Label claims as current behavior, accepted decisions, proposals, or unresolved gaps.
   Generation and rewrites use controlled-technical-writing to reuse or bootstrap
   the repository glossary before drafting.
3. Preserve structure that supports the reader action. For new or restructured documents, use
   [document-contracts.md](references/document-contracts.md).
   For specifications, state the decision and evidence first.
   For OpenWiki, use code-knowledge-base's backend handoff
   and the external openwiki integration. Its native page queue and Claims
   validation own OKF publication; do not create a parallel store.
4. For a site, identify its configuration, navigation owner, dialect, and generated pages.
   Change pages, navigation, assets, and links as one scoped unit.
   Preserve the current framework unless the user requests a migration.
5. For API or command references, generate from their authoritative registry when one exists.
   Change the generator for generated pages. Derive diagrams from real components, states, calls, or schemas.
6. Connect mechanisms to consumers, invariants, source, and executable evidence.
   For maintained knowledge, reuse its backend and coverage/freshness gates.
   To adopt missing gates within the task's scope, use code-knowledge-base's
   portable adoption procedure. Reject incomplete evidence.
   Examine commands, examples, links, and claims against source.
   Run the documentation build after site or generated-page changes.
7. Apply controlled-technical-writing's source and terminology checks.
   Run the repository's prose checks; use the bundled assessment when requested
   or required by policy, and keep that report. Do not require a new assessment
   toolchain for a small wording edit.
8. For a substantial document, use [reader-testing.md](references/reader-testing.md) to assess comprehension without conversation context.
   Report unresolved reader questions and distinguish a simulated review from human evidence.

## Site References

- For `zensical.toml`, read [zensical.md](references/zensical.md).
- For `mkdocs.yml` or `mkdocs.yaml`, read [mkdocs.md](references/mkdocs.md).
- For new pages or navigation changes, read [page-structures.md](references/page-structures.md).
- For site conventions or agent reference material, read [prose-structure.md](references/prose-structure.md).
- For a changed rendered layout or a requested published-site comparison, read
  [rendered-site-proof.md](references/rendered-site-proof.md). A build, a local
  preview, and the published site establish different facts.

- For `docs.json` or a Mintlify deployment, read [mintlify.md](references/mintlify.md).
  Editing documentation does not authorize publication.

## Completion

The document states its reader action and supports material claims with sources.
Site navigation reaches the changed pages, and generated content keeps its source owner.
Generation and rewrites reuse or establish a source-backed glossary, or report
why terminology coverage remains incomplete. A short prose edit needs no new glossary.
Report commands as passed, failed, skipped, or not run.
Separate a successful build, inspected rendering, deployment identity, prose
measurements, and reader comprehension. A published-match claim needs the
requested remote pages, not only local output. Label examples that did not run
and operational steps without runtime evidence.

Read [provenance.md](references/provenance.md) before an upstream import.
