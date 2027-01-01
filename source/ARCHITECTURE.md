# Catalog architecture

Slopsentral separates authored procedures, plugin composition, provider output, installed consumers, and executable evidence.
Each representation has one owner. A downstream representation cannot replace its source authority.

Use the [documentation index](../docs/index.md) to choose a guide.
Use the [source graph guide](../guidance/source-graph.md) for ownership rules.

## Owners

| Owner | Responsibility | Consumer |
| --- | --- | --- |
| `adaptable.marketplace.json` | Canonical primitive identities and paths | Graph resolver and projector |
| `plugins/*/plugin.json` | Composition through references | Provider-specific plugin output |
| `skills/` | Procedures and bundled resources | Task-selected agent context |
| `instructions/` | Shared policies | Context adapters and installed guidance |
| `hooks/` | Event contracts, effects, and adapter behavior | Native host lifecycle |
| `schemas/` | External record shapes | Parsers, validators, and generators |
| `../tools/projection/` | Provider models and no-replace publication | Generated provider trees |
| `../docs/` and `../guidance/` | Operational guides and their ledger claims | Readers and agents |

Software Engineering supplies the default engineering procedures.
Kotlin Engineering adds Kotlin and Gradle. IntelliJ Plugin Development adds the platform specialty.
Developer Tooling supplies CLI, schema, resource, and configuration procedures.
Repository Knowledge supplies claim ledger, document, and prose procedures.
The [installation catalog](INSTALLATION.md) lists their exact composition.

## From an authored primitive to a provider

An author changes the primitive under its canonical root.
The [graph validator](../tools/validate-source-graph.mjs) resolves references and rejects conflicting identities, missing paths, cycles, and duplicate hook selection.
The [catalog generator](../tools/catalog.mjs) reads plugin manifests for the installation catalog.
It reads canonical skill descriptions for the [task catalog](CATALOG.md).

A projector captures source bytes and file modes before it writes provider output.
[The xchg projector](../tools/xchg_project.py) publishes every harness.
It translates the captured graph into an intermediate document, and xchg writes the provider tree.
[The Pkl projector](../tools/project_marketplaces.py) publishes no harness.
Its tests still run its command.
There, Pkl 0.32.0 evaluates the isolated provider models with explicit access limits.
The [Python materializer](../tools/projection/materialize.py) copies resources and hashes projected files. The Pkl projector checks those hashes and the frozen input before publication.
The [directory publisher](../tools/projection/publish_directory.py) rejects an existing destination. It never replaces that destination.

Codex and Copilot output appears on their harness branches and in the corresponding trees on `main`.
Amp publishes to `harness/amp`. Claude Code publishes its native marketplace to `harness/claude`.
Pi projection produces native packages for the catalog plugins.
See the [projection guide](../docs/pkl-projection.md) for commands and provider limits.

A `RESOURCE` identifies one executable or data file.
It cannot identify a directory, symlink, skill entry point, or destination alias.
Its dependency closure contains resources only.
This lets an adapter receive executable bytes without a second discoverable procedure.
The [resource guide](../docs/workflow-resources.md) links the schemas and rejection cases.

## Guidance and runtime effects

Software Engineering ships two session-wide instructions through its context hook: [agent conduct](instructions/agent-conduct.md) and [type-driven design](instructions/type-driven-design.md), which summarizes the design principles every code change follows.
[Type-Driven Design](skills/type-driven-design/SKILL.md) guides everyday design and review across languages.
It covers domain values, legal states, exhaustive decisions, effects, and failure handling.
[Semantic Ratchet](skills/semantic-ratchet/SKILL.md) traces established facts from their source to consumers that require them.
[Structural Prevention](skills/structural-prevention/SKILL.md) makes the build reject a class of defect across a repository.
TDD owns the executable oracle and its evidence limits.
Language and platform skills own their syntax and local mechanisms.

Software Engineering composes its context and generated edit guard hooks.
Repository Knowledge selects no hooks.
Kotlin Engineering selects no hooks. Its four hook primitives remain available for explicit custom composition.
Developer Tooling and IntelliJ Plugin Development add no automatic hooks.
Source-graph, Pkl, API-context, and skill-read hooks also need explicit composition.

The host owns discovery, trust, event delivery, and context consumption.
An adapter result establishes its own output. It does not prove that a host used that output or a model obeyed it.
Each skill carries its procedure and necessary bundled references so it remains useful without context hooks.
See [profile lifecycle](../docs/profile-lifecycle.md).

## Installation and release state

The [Slopsentral command](../tools/slopsentral.py) coordinates explicit host and plugin selections.
Native Codex and Copilot commands own their configurations.
Amp uses managed links to release archives. Pi uses the [native setup owner](../tools/setup-pi.mts).
Edited managed content, foreign paths, and ambiguous state stop replacement.
The [installation guide](../docs/cli-install.md) describes scope and recovery limits.

`package.json` owns the shared product version.
`Validate Source` qualifies provider archives, Pi installation, and setup assets for an exact source revision.
The release publisher promotes those retained bytes after its admission gates pass.
It does not rebuild a release during publication.
Moving harness output and immutable release artifacts have separate publication owners.
The [release guide](../docs/releases.md) explains admission, credentials, and incomplete publication.

## Knowledge and executable evidence

Each guide explains responsibility, flow, failures, and recovery for its owner.
`AGENTS.claims` ledgers pin each guide's material facts to source evidence.
Source code, contracts, and executed behavior remain the authorities for system claims.
The [documentation practice](../docs/documentation.md) defines how to check and confirm those claims.

The [catalog budget test](../tools/tests/catalog-budget.test.mjs) limits distribution size and protects the Kotlin default selection.
Graph and projection tests exercise composition and packaged bytes.
Compiler and schema fixtures exercise accepted inputs and named forbidden cases.
Those results do not measure native model quality or token savings.

The [decision cases](evals/promptfoo/cases.mts) supply independently authored expected choices.
Execution definitions need pinned task fixtures and independent host evidence.
Golden routing fixtures express expected routes. Historical records keep their original identities and evidence.
A retired route needs replay before a replacement outcome can pass.
The [eval guide](../docs/skill-evals.md) defines these distinct evidence surfaces.

The [migration map](MIGRATION.md) records previous owners and replacements.
Git history keeps retired audits as evidence of their original runs, not current qualification.
