---
type: Architecture
title: Source ownership and plugin composition
description: Canonical primitives compose into plugins and profiles while generated provider packages remain consumers.
tags: [ownership, composition, marketplace, resources]
sources:
  - id: openwiki-source-2bf8a58918c9cbf16d14dae1
    resource: repo://docs/coverage.json
  - id: openwiki-source-7b9274b65c9eaeeaedaee564
    resource: repo://guidance/source-graph.md
  - id: openwiki-source-817f5a68830289f58734f532
    resource: repo://source/plugins/repository-knowledge/plugin.json
  - id: openwiki-source-6893059146c9aa6f8d50a7fd
    resource: repo://source/skills/interactive-views/SKILL.md
  - id: openwiki-source-653b011fa069623af05655ef
    resource: repo://source/skills/reviewable-artifacts/SKILL.md
  - id: openwiki-source-f261246d6145c6810b1500c8
    resource: repo://tools/catalog.mjs
  - id: openwiki-source-24c2e5fb15011b196a066fdc
    resource: repo://tools/projection/Project.pkl
  - id: openwiki-source-2402abcd09d5c9c6105c476c
    resource: repo://tools/tests/documentation-portability.test.mjs
  - id: openwiki-source-189732a09916d203a41803e6
    resource: repo://tools/validate-source-graph.mjs
  - id: openwiki-source-8d35bc2efdbac049f0da8a23
    resource: repo://tools/xchg_project.py
generated: { by: "codex", at: "2026-12-02T19:13:22.521Z" }
verified:
  - by: openwiki/0.9.0
    at: 2026-12-02T19:13:22.521Z
---

# Source ownership and plugin composition

Each invariant and procedure has one authored owner.
A plugin selects that owner by reference. It does not own another copy of the procedure.

## From primitive to consumer

`source/adaptable.marketplace.json` declares the marketplace identities.
`source/plugins/*/plugin.json` composes skills, agents, hooks, instructions, and resources.
Profiles select those compositions for a task without implicit installation.
The [catalog](../../source/CATALOG.md) exposes the resolved identities and references.

The [source graph gate](../../tools/validate-source-graph.mjs) examines the declared paths and schemas before projection.
It rejects conflicting identities, missing paths, dependency cycles, and duplicate hook selection within a profile.
A profile can share skills and instructions across plugins. Its dependency closure selects each hook through one plugin.
That packaging rule does not prove one invocation in a live host.

The [projector](../architecture/projection.md) consumes the accepted graph and freezes its authored bytes.
Pkl defines provider shapes for Codex, Copilot, Amp, and Pi; xchg projects Claude Code. Generated trees and installed caches remain consumers.
A repair belongs in the primitive or projector that owns the behavior, followed by regeneration.

## Select the procedure owner

| Plugin | Responsibility |
| --- | --- |
| Software Engineering | Shared invariants, proof, Python automation, Git, PRs, and CI |
| Kotlin Engineering | Kotlin implementation, review, compiler proof, application libraries, and Gradle |
| IntelliJ Plugin Development | Plugin delivery, PSI, indexing, platform tests, and live diagnostics |
| Developer Tooling | CLIs, agent resources, schemas, OpenAPI, Pkl, and personal configuration |
| Repository Knowledge | Source-backed explanations, navigation, prose assessment, and HTML artifacts |

Software Engineering remains the default.
Knowledge maintenance forms part of its engineering baseline, while Repository Knowledge supplies the specialized procedures.
Repository Knowledge composes documentation, navigation, prose assessment, and visual artifact skills.
Use `interactive-views` for a standalone HTML visualization or UI experiment.
Use `reviewable-artifacts` for an HTML proposal or report that needs review or revision.
An ordinary code task gives no authority for automatic knowledge generation.
Read [evidence and freshness](evidence.md) before a claim that a page is current.

## Reuse one executable without its workflow

A `RESOURCE` names one regular executable or data file.
It excludes directories, symlinks, destination aliases, and `SKILL.md` entry points.
Its dependencies can select only resources.

This variant lets a hook consume a runtime helper without installing the helper's entire authoring procedure.
The source identity, bytes, mode, and digest remain part of the graph.
Use the [resource guide](../../docs/workflow-resources.md) for declaration examples and focused checks.

## Distribute the practice that this repository uses

Code Knowledge Base owns the portable documentation runtime and its dependency lock.
Its package also includes a configuration schema, adoption procedure, and complete independent-project template.
Slopsentral's `bin/slopsentral-docs` points to that same runtime.
Project roots, backend selection, and fingerprint exceptions stay in `docs/coverage.json`.

The [portable procedure](../../source/skills/code-knowledge-base/references/portable-documentation.md) supports another project without a Slopsentral checkout.
The [package proof](../testing/validation.md) exercises unchanged shipped bytes through the Codex, Copilot, Amp, and Pi projections.
A copied runtime remains a pinned consumer with explicit upstream provenance.
Do not fork project-specific policy into another runtime implementation.

## Change an owner safely

Find the primitive and its direct consumers before a change.
Keep task-specific detail in the skill's local references.
Change its composition only when the consumer needs another capability.
Then examine the graph, catalog, fresh projections, and affected knowledge together.
The [authoring workflow](../workflows/authoring.md) selects the necessary gates.
