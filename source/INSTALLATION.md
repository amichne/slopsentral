# Plugin installation catalog

Generated from canonical manifests by `node tools/catalog.mjs --write`.
Use the [task catalog](CATALOG.md) when selecting guidance for an action. Use this view when choosing or changing installed capabilities.

For code work, start with Software Engineering and add only the specialties your task needs.
Keep that selection for the repository. Describe the outcome; the agent selects relevant skills within the installed plugins.
Installing a plugin makes its capabilities available; it does not require every skill to run or authorize publication.

For documentation alone, choose Repository Knowledge. Knowledge generation remains optional.
Profiles provide repeatable setup selections. See [migration](MIGRATION.md) before replacing older installations.

## Start here

### software-engineering

Design proof-preserving boundaries and implement, verify, and deliver software with uv-managed Python automation.

Start here for typed design, parallel agent work, Python automation, testing, refactoring, Git, PRs, and CI.

Outside this plugin: Language and platform syntax beyond the shared baseline; add the relevant specialty.

**Skills:** [`directory-design`](skills/directory-design/SKILL.md), [`git-change-flow`](skills/git-change-flow/SKILL.md), [`github-ci-operations`](skills/github-ci-operations/SKILL.md), [`issue-tracker-operations`](skills/issue-tracker-operations/SKILL.md), [`mise-project-tooling`](skills/mise-project-tooling/SKILL.md), [`parallel-tracks`](skills/parallel-tracks/SKILL.md), [`pull-request-lifecycle`](skills/pull-request-lifecycle/SKILL.md), [`python-tooling`](skills/python-tooling/SKILL.md), [`semantic-ratchet`](skills/semantic-ratchet/SKILL.md), [`structural-prevention`](skills/structural-prevention/SKILL.md), [`tdd`](skills/tdd/SKILL.md), [`type-driven-design`](skills/type-driven-design/SKILL.md).

**Agents:** [`impact-scout`](agents/impact-scout.agent.md), [`proof-reviewer`](agents/proof-reviewer.agent.md), [`slice-owner`](agents/slice-owner.agent.md).

**Hooks:** [`agent-conduct-context`](hooks/agent-conduct-context.hook.json), [`generated-edit-guard`](hooks/generated-edit-guard.hook.json).

**Instructions:** [`agent-conduct`](instructions/agent-conduct.md), [`type-driven-design`](instructions/type-driven-design.md).

## Specialties

### developer-tooling

Author typed Python tools, schemas, Pkl contracts, and agent resources. Install language servers and ast-grep or change requested personal configuration.

Use for a requested tool, contract, agent resource, language server, structural search, or configuration change.

Outside this plugin: Automatic source checks, skill-read policy, or unrequested personal configuration changes.

**Skills:** [`ast-grep`](skills/ast-grep/SKILL.md), [`benchmark-design`](skills/benchmark-design/SKILL.md), [`cli-creator`](skills/cli-creator/SKILL.md), [`lsp-management`](skills/lsp-management/SKILL.md), [`manage-json-schemas`](skills/manage-json-schemas/SKILL.md), [`model-instruction-design`](skills/model-instruction-design/SKILL.md), [`openapi-contract-authoring`](skills/openapi-contract-authoring/SKILL.md), [`personal-setup-management`](skills/personal-setup-management/SKILL.md), [`pkl-engineering`](skills/pkl-engineering/SKILL.md), [`plugin-composition-authoring`](skills/plugin-composition-authoring/SKILL.md), [`promptfoo-eval-construction`](skills/promptfoo-eval-construction/SKILL.md), [`python-tooling`](skills/python-tooling/SKILL.md), [`skill-primitive-authoring`](skills/skill-primitive-authoring/SKILL.md).

**Agents:** [`openapi-contract-rater`](agents/openapi/openapi-contract-rater.agent.md), [`schema-type-enforcer`](agents/schema-type-enforcer.agent.md).

### intellij-plugin-development

Build, test, package, and diagnose IntelliJ Platform plugins.

Choose for IntelliJ plugin lifecycle, PSI, indexing, integrations, tests, and IDE diagnostics; add Kotlin Engineering for Kotlin-specific work.

Outside this plugin: General Kotlin design and everyday Git, PR, or CI workflows.

**Skills:** [`intellij-platform-testing`](skills/intellij-platform-testing/SKILL.md), [`intellij-plugin-delivery`](skills/intellij-plugin-delivery/SKILL.md), [`intellij-psi-indexing`](skills/intellij-psi-indexing/SKILL.md).

### kotlin-engineering

Design, verify, review, and optimize Kotlin and Gradle changes.

Choose for Kotlin invariants, API design, libraries, observability, review, Gradle verification, and measured build performance.

Outside this plugin: Everyday Git and hosted delivery, shell integration, and IntelliJ-specific plugin mechanics.

**Skills:** [`directory-design`](skills/directory-design/SKILL.md), [`gradle-performance-engineering`](skills/gradle-performance-engineering/SKILL.md), [`kotlin-application-stack`](skills/kotlin-application-stack/SKILL.md), [`kotlin-design-practices`](skills/kotlin-design-practices/SKILL.md), [`kotlin-gradle-validation`](skills/kotlin-gradle-validation/SKILL.md), [`kotlin-review`](skills/kotlin-review/SKILL.md), [`negative-capability-proof`](skills/negative-capability-proof/SKILL.md).

### repository-knowledge

Write technical documentation with source-backed glossaries and keep repository facts attributed to their evidence with a claim ledger.

Choose for documentation, reviewable HTML artifacts, interactive visualizations, glossary bootstrapping, or AGENTS.md and OKF 0.2 claims pinned to source evidence.

Outside this plugin: Automatic knowledge generation during ordinary code tasks or treating documentation as source authority.

**Skills:** [`code-knowledge-base`](skills/code-knowledge-base/SKILL.md), [`controlled-technical-writing`](skills/controlled-technical-writing/SKILL.md), [`interactive-views`](skills/interactive-views/SKILL.md), [`reviewable-artifacts`](skills/reviewable-artifacts/SKILL.md), [`technical-documentation`](skills/technical-documentation/SKILL.md), [`technical-writing`](skills/technical-writing/SKILL.md).

## Advanced repository policy

No plugin has the `advanced` role.

## Profiles

- [`agent-authoring-default`](profiles/agent-authoring-default.json): software-engineering + developer-tooling. 971 instruction words.

- [`developer-tooling-default`](profiles/developer-tooling-default.json): software-engineering + developer-tooling. 971 instruction words.

- [`documentation-default`](profiles/documentation-default.json): repository-knowledge. 0 instruction words.

- [`intellij-plugin-default`](profiles/intellij-plugin-default.json): software-engineering + kotlin-engineering + intellij-plugin-development. 971 instruction words.

- [`kotlin-repo-default`](profiles/kotlin-repo-default.json): software-engineering + kotlin-engineering. 971 instruction words.

- [`local-development-default`](profiles/local-development-default.json): software-engineering. 971 instruction words.

- [`personal-configuration-default`](profiles/personal-configuration-default.json): software-engineering + developer-tooling. 971 instruction words.

- [`pkl-checked-repository`](profiles/pkl-checked-repository.json): software-engineering + developer-tooling. 971 instruction words.

- [`pkl-workflow-default`](profiles/pkl-workflow-default.json): software-engineering + developer-tooling. 971 instruction words.

## Reused assets

Each asset has one canonical source. Plugins may compose it in several bundles.
Profiles may share skills, agents, and instructions. Select each hook through one plugin to avoid duplicate execution.

| Asset | Composed by |
| --- | --- |
| [`SKILL/directory-design`](skills/directory-design/SKILL.md) | kotlin-engineering, software-engineering |
| [`SKILL/python-tooling`](skills/python-tooling/SKILL.md) | developer-tooling, software-engineering |

## Standalone skills

Advanced alternatives outside the plugin chooser. They require explicit standalone setup; normal plugin selection does not depend on installing individual skills.

Every marketplace skill is composed by a plugin.

## Evidence

Counts describe source instruction text, not actual prompt loading or token use.
The graph gate checks canonical identity, dependencies, profile hook activation, and projection inputs.
Report v3 totals count each instruction once; per-plugin counts describe each bundle separately.
Behavioral scenarios and golden replay are specifications, not observed Astra results.
