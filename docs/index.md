# What can I ask my agent?

Ask the way you'd ask a colleague. Say what you want to know or change, say how you'll judge the result, and say when to stop.

> I want to rename `customer_id` in the export. Who reads it, including installed consumers? Show me the files and lines, and say what you couldn't check. Don't edit yet.

You don't need to know a skill's name. Name one when you want that procedure and no other.
Each skill below is the instruction file that your agent reads, so you can read it too.

## Get started

- [What is Slopsentral for?](../README.md) See the idea, one worked request, and the limits.
- [How do I install it?](cli-install.md) Pick your host, then [check that it worked](cli-install.md#check-that-it-worked).
- [Which plugins do I need?](agent-marketplaces.md) Start with one and add a specialty when a task needs it.
- [How does one definition reach five hosts?](how-it-works.md) See what xchg does and [what your host supports](how-it-works.md#host-support).

## Change code

> This retry can charge a customer twice. Make that impossible to write, and show me the call that no longer compiles.

- [Can the types rule this out?](../source/skills/type-driven-design/SKILL.md) Replace a runtime check with a value that can't be wrong.
- [We already checked this. Why check again?](../source/skills/semantic-ratchet/SKILL.md) Carry the result of a check to the code that needs it.
- [How do I know that the fix works?](../source/skills/tdd/SKILL.md) See the test fail for the right reason first.
- [Why does this bug keep coming back?](../source/skills/structural-prevention/SKILL.md) Make the build reject the whole class.
- [Can two agents work on this at once?](parallel-work.md) Split the work and keep one owner for each file.

## Work in Kotlin and Gradle

> Review this change for impossible states, swallowed failures, and coroutines that nobody owns. Don't edit.

- [Is this Kotlin change sound?](../source/skills/kotlin-review/SKILL.md) Get a review that leaves the code alone.
- [Can someone still make the illegal call?](../source/skills/negative-capability-proof/SKILL.md) Show it compiling, then make the compiler reject it.
- [Why is the Gradle build slow?](../source/skills/gradle-performance-engineering/SKILL.md) Measure it with Build Scan data.
- [How do I test an IntelliJ plugin?](../source/skills/intellij-platform-testing/SKILL.md) Choose the smallest test that uses the platform.

## Deliver a change

> Why did this check fail? Tell me the cause before you change anything.

- [Is this ready to commit?](../source/skills/git-change-flow/SKILL.md) Protect unrelated work and keep the commit focused.
- [Can you take this pull request to green?](../source/skills/pull-request-lifecycle/SKILL.md) Open it, follow its checks, and answer the review.
- [Why did CI fail?](../source/skills/github-ci-operations/SKILL.md) Find the cause, then decide on a repair.

## Build tools and contracts

> Turn this script into one that a colleague can run twice without breaking anything.

- [Will this script run on another machine?](../source/skills/portable-scripts/SKILL.md) Lock its dependencies and make a second run safe.
- [What does this config file accept?](../source/skills/manage-json-schemas/SKILL.md) Write a schema with examples that pass and fail.
- [How do I write a skill?](../source/skills/skill-primitive-authoring/SKILL.md) Decide when it applies and what it needs.

## Write documentation that stays true

> Which statements in this runbook no longer match the code? Show me the source for each one.

- [What does the reader need to do?](../source/skills/technical-documentation/SKILL.md) Write the smallest document that lets them do it.
- [Is this fact still true?](../source/skills/code-knowledge-base/SKILL.md) Pin a sentence to the code that proves it.

The [task catalog](../source/CATALOG.md) lists every skill, and the [installation catalog](../source/INSTALLATION.md) shows the plugin that holds it.

## Manage your installation

- [Which command and options do I need?](cli-reference.md)
- [How do I install, update, or roll back in Pi?](pi-install.md)
- [How do I apply a saved Codex setup?](profile-lifecycle.md)
- [Where does my installed configuration come from?](personal-setup.md)
- [What replaced a plugin or skill that I used?](../source/MIGRATION.md)

## Change Slopsentral

- [Where does each part live?](codebase.md)
- [How do I prepare a checkout and pick the checks?](developers/contribute.md)
- [How do I change a skill, an agent, or an instruction?](developers/procedures.md)
- [How do I put a skill in a plugin?](developers/composition.md)
- [How do I add a hook?](developers/hooks.md)
- [How do I test what a skill changes?](developers/contracts-and-evals.md)
- [How do I build a package for one host?](pkl-projection.md)
- [How does a release go out?](releases.md)
- [How do I change this site?](mintlify.md)
