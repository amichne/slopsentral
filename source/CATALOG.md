# Catalog

Generated from canonical skill descriptions and identities by `node tools/catalog.mjs --write`.

Choose the procedures that govern the actions you intend to take, and read each one before the decision or operation it governs. A task can need more than one.
Each trigger comes from the owning skill. Follow a procedure's references only when their stated conditions apply.

## Select by action

| When the task involves | Read |
| --- | --- |
| Use for syntax-aware code search, reusable AST lint rules, structural rewrites, or requested ast-grep setup across supported grammars. Use literal search for text and compiler or LSP tools for resolved symbol identity. | [`ast-grep`](skills/ast-grep/SKILL.md) |
| Design or review a benchmark that compares agents, tools, prompts, or skills. Use to separate controls from the hypothesis, choose strata, isolate the effect of one change, raise the difficulty of tasks, set the number of cases, or decide where to invest from results. | [`benchmark-design`](skills/benchmark-design/SKILL.md) |
| Measure where the CI time of a repository goes, and prove that another arrangement of changes, runs, or landings lowers it for the same load. Use for CI cost, merge order, stacked changes, rebase churn, work held back before a merge, or a comparison of landing policies on recorded history. | [`ci-load-experiment`](skills/ci-load-experiment/SKILL.md) |
| Create or extend composable CLIs, personal utilities, and terminal interfaces. Use for command contracts, JSON output, explicit writes, completion, teach mode, terminal behavior, or terminal workflows with Charm's Gum. | [`cli-creator`](skills/cli-creator/SKILL.md) |
| Use for requested AGENTS.md or Open Knowledge Format (OKF 0.2) frontmatter claims pinned to source evidence: declare claims, run the claim ledger check, find claims a change affects, confirm a stale claim after re-reading, or retract one. An ordinary code task does not require new claims. | [`code-knowledge-base`](skills/code-knowledge-base/SKILL.md) |
| Use when writing or revising technical prose, running the shared two-tier Vale prose policy, or creating or extending a glossary of domain terms. | [`controlled-technical-writing`](skills/controlled-technical-writing/SKILL.md) |
| Use when introducing, reorganizing, or reviewing directory boundaries, grouping axes, paths, or names. Compare routes for the reader's actual tasks; an ordinary content edit does not require a new hierarchy. | [`directory-design`](skills/directory-design/SKILL.md) |
| Plan, run, and judge an experiment or an eval. Use before any measured comparison to write the intent, the data procedure, the hypotheses, and the limits for success and failure, and to build a simulated environment in which hours of work cost milliseconds. | [`experiment-procedure`](skills/experiment-procedure/SKILL.md) |
| Use when local Git work needs status inspection, user-work protection, safe branching, worktree setup, repeatable project checks, diff review, staging, commits, or recovery, or when asked to record a repository's marketplace setup. Use pull-request-lifecycle for a requested push, pull request, or hosted delivery. | [`git-change-flow`](skills/git-change-flow/SKILL.md) |
| Design, inspect, diagnose, or change GitHub Actions workflows, PR checks, dispatches, caches, artifacts, secrets, permissions, release pipelines, artifact promotion, and CI performance. Select diagnosis, design, observation, or repair from the request; a design task need not have a failing run. | [`github-ci-operations`](skills/github-ci-operations/SKILL.md) |
| Measure and improve Gradle build performance using Develocity Build Scan APIs. Use for slow builds, performance regressions, configuration or build cache misses, Kotlin compilation, kapt/KSP, dependency resolution, or Gradle latency on GitHub Actions. | [`gradle-performance-engineering`](skills/gradle-performance-engineering/SKILL.md) |
| Use for IntelliJ light/heavy fixtures, project-model tests, Starter/Driver UI automation, and live freezes or CPU regressions through diagnostics MCP and IDE Perf. | [`intellij-platform-testing`](skills/intellij-platform-testing/SKILL.md) |
| Use for IntelliJ plugin descriptors, service lifecycles, run configurations, External System integration, packaging, Plugin Verifier, installation, and authorized publication. | [`intellij-plugin-delivery`](skills/intellij-plugin-delivery/SKILL.md) |
| Use when IntelliJ Platform work involves PSI traversal or resolve, element patterns, VFS identity and refresh, dumb mode, file-based indexes, stubs, gists, cached values, AST loading, or indexing performance. | [`intellij-psi-indexing`](skills/intellij-psi-indexing/SKILL.md) |
| Create compact, self-contained HTML visualizations: charts, diagrams, changeable calculations, dashboards, and quick UI experiments. Use when asked to chart, plot, graph, visualize, diagram, explain a race or where time goes, show a calculation, mock up, prototype, sketch, or compare design directions. Delivers a local HTML file or uses a confirmed HTML-capable renderer; requires no particular agent UI, injected kit, build system, or dev server. Use ordinary Markdown for a few values and reviewable-artifacts for a durable review document. | [`interactive-views`](skills/interactive-views/SKILL.md) |
| Use when asked to read GitHub or Jira issues, inspect direct blockers, select an issue backend, or report exact backend capabilities. | [`issue-tracker-operations`](skills/issue-tracker-operations/SKILL.md) |
| Use for Kotlin adapters with kotlinx.serialization, Ktor, Clikt, GraalVM, or OpenTelemetry, including coroutine ownership, Flow transport, and typed outcomes. | [`kotlin-application-stack`](skills/kotlin-application-stack/SKILL.md) |
| Use for production Kotlin changes and Gradle build authoring: value classes, boundary modules, nullability, sealed errors, APIs, expression flow, coroutines, isolated tests, catalogs, convention plugins, and incremental module graphs. | [`kotlin-design-practices`](skills/kotlin-design-practices/SKILL.md) |
| Explicit-only: use when the user selects this skill by name for focused Kotlin or JVM Gradle diagnosis, native report parsing, coverage, or incremental-build checks. A Gradle or compiler failure alone does not select it; run repository-native Gradle commands directly. | [`kotlin-gradle-validation`](skills/kotlin-gradle-validation/SKILL.md) |
| Use for read-only Kotlin review of invariants, branches, expression flow, coroutine and Flow lifecycles, isolated tests, and typed failures. | [`kotlin-review`](skills/kotlin-review/SKILL.md) |
| Use for requested LSP installation, configuration, activation, or repair, including missing attachment or diagnostics. Use an already useful semantic tool directly for ordinary source work. | [`lsp-management`](skills/lsp-management/SKILL.md) |
| Use when JSON Schema assets need authoring, extraction, validation, lifecycle changes, discriminator policy, examples, or validator-backed contract checks. | [`manage-json-schemas`](skills/manage-json-schemas/SKILL.md) |
| Use when configuring mise tool versions, project environments, task dependencies, or matching local and CI execution without relying on interactive shell activation. | [`mise-project-tooling`](skills/mise-project-tooling/SKILL.md) |
| Design or revise model prompts, AGENTS.md rules, skill instructions, task briefs, and tool descriptions. Use for behavior contracts, scope, and evidence. Excludes ordinary prose edits. | [`model-instruction-design`](skills/model-instruction-design/SKILL.md) |
| Use for a scoped Kotlin API change that must show a currently reachable illegal operation or state and then make that misuse unrepresentable. | [`negative-capability-proof`](skills/negative-capability-proof/SKILL.md) |
| Create, revise, or review OpenAPI contracts, operations, component schemas, and compatibility. Use for constrained variants, typed errors, schema examples, or evidence-backed contract findings. | [`openapi-contract-authoring`](skills/openapi-contract-authoring/SKILL.md) |
| Plan parallel work, dispatch agents with exclusive write ownership and combine their evidence. Use for a requested split, independent investigations or coordinated implementation. | [`parallel-tracks`](skills/parallel-tracks/SKILL.md) |
| Review or change personal shell configuration, dotfiles, command installation, and completion registration. Verify the source for a source-only patch; discover the actual installed owner before changing HOME or activation. Private settings remain outside the public inventory. | [`personal-setup-management`](skills/personal-setup-management/SKILL.md) |
| Implement or repair Apple Pkl configuration behavior, typed contracts, expressions, amendments, evaluation, tests, and packages. Use for requested Pkl changes; a repository containing Pkl files alone does not trigger this workflow. | [`pkl-engineering`](skills/pkl-engineering/SKILL.md) |
| Create or revise referential plugin manifests, hook primitives, runtime adapters, marketplace entries, or scoped repository instructions. Use for composition and source ownership. | [`plugin-composition-authoring`](skills/plugin-composition-authoring/SKILL.md) |
| Create, change, or verify one standalone script, such as an automation, setup, or CI script. Use for dependency locks, strict types, package registries and mirrors, atomic writes, safe reruns, self-checks, or exit codes. A project with packages and a test environment uses its language tooling. | [`portable-scripts`](skills/portable-scripts/SKILL.md) |
| Author or review Promptfoo cases for changes to model decisions, skill scope, or tool-use claims. Choose decision, discovery, or execution evidence from the claim; deterministic parser behavior remains in its native tests. | [`promptfoo-eval-construction`](skills/promptfoo-eval-construction/SKILL.md) |
| Use when asked to push a branch, open or update a pull request, manage stacked PRs, or follow PR checks to completion. Also applies when repository policy requires PR delivery. Use git-change-flow for local edits and github-ci-operations for CI repair. | [`pull-request-lifecycle`](skills/pull-request-lifecycle/SKILL.md) |
| Create, change, or verify a Python project: scaffold, package layout, development environment, strict types, Ruff, pytest, or mutation tests. Use portable-scripts for one standalone script. Explaining existing code alone does not require scaffolding or installation. | [`python-tooling`](skills/python-tooling/SKILL.md) |
| Create skimmable, self-contained HTML documents for people to review: plans, proposals, research, investigations, comparisons, status reports, and explanations. Use when asked for an artifact, standalone HTML page, or document to share; when readers outside the thread need a durable review copy; or when visualizations carry an argument that chat cannot render. Keep ordinary plans and answers inline by default. Works with local files, attachments, and approved static hosts; requires no particular agent or hosting service. | [`reviewable-artifacts`](skills/reviewable-artifacts/SKILL.md) |
| Use when a later operation depends on validation, authorization, normalization, lookup, or a state check. Trace the established fact to its consumer and close any path that bypasses the check or loses the fact. | [`semantic-ratchet`](skills/semantic-ratchet/SKILL.md) |
| Create, revise, consolidate, or assess reusable skills and agent profiles. Use for trigger design, delegated scope, routing evidence, resources, or promotion. Using unchanged skills needs no authoring workflow. | [`skill-primitive-authoring`](skills/skill-primitive-authoring/SKILL.md) |
| Use when a class of defect keeps returning and the build must reject it: JSON or serialized shapes that drift between languages, hand-written copies of one contract, compiler and lint settings that must reject casts, catch-all branches or ignored outcomes, a new lint over code with existing violations, or a baseline that must only shrink. | [`structural-prevention`](skills/structural-prevention/SKILL.md) |
| Use when proving behavior changes, validating an existing live integration, comparing runtime performance, auditing executable proof, planning a validation goal, or delegating independent checks, including empty test selections, runner failures, and RED/GREEN claims. Characterize refactors with existing checks; prose and formatting changes use their normal validators. | [`tdd`](skills/tdd/SKILL.md) |
| Create or revise repository documents, proposals, specifications, runbooks, references, or source-backed diagrams. Use for document structure, source coverage, generated references, and reader comprehension. | [`technical-documentation`](skills/technical-documentation/SKILL.md) |
| Explicit-only: use when the user selects this skill by name to write or review docs, RFCs, readmes, PR descriptions, or commit messages. Layered standard: Diátaxis structure, Google developer style, STE instruction rules, Global English syntax, and a catalog of AI writing patterns. | [`technical-writing`](skills/technical-writing/SKILL.md) |
| Use before designing, writing, fixing, refactoring, or reviewing code in any language, including features and tests. Remove avoidable runtime checks and repeated conditionals with types and exhaustive functions. Skip literal searches, simple explanations, and prose-only edits. | [`type-driven-design`](skills/type-driven-design/SKILL.md) |

## Plugin installation

When choosing or changing installed capabilities, use the [installation catalog](INSTALLATION.md). It owns plugin composition, profiles, and shared-asset inventory.
These links preserve the earlier entry points for installation details.

## Start here

[Installation choices](INSTALLATION.md#start-here).

### software-engineering

[Composition and scope](INSTALLATION.md#software-engineering).

## Specialties

[Installation choices](INSTALLATION.md#specialties).

### developer-tooling

[Composition and scope](INSTALLATION.md#developer-tooling).

### intellij-plugin-development

[Composition and scope](INSTALLATION.md#intellij-plugin-development).

### kotlin-engineering

[Composition and scope](INSTALLATION.md#kotlin-engineering).

### repository-knowledge

[Composition and scope](INSTALLATION.md#repository-knowledge).

## Advanced repository policy

[Installation choices](INSTALLATION.md#advanced-repository-policy).

## Profiles

[Profiles](INSTALLATION.md#profiles).

## Reused assets

[Reused assets](INSTALLATION.md#reused-assets).

## Standalone skills

[Standalone skills](INSTALLATION.md#standalone-skills).

## Evidence

This view establishes discoverable source descriptions and links. It does not prove that a host loaded a skill or that a model selected or followed it.
See [installation measurements](INSTALLATION.md#evidence) for source counts and [evaluations](../guidance/skill-evals.md) for the evidence appropriate to the claim.
