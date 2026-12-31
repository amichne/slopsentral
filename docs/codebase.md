# Where does each part live?

You want to fix a sentence in a skill. You search for it and find several copies, and only one of them is yours to edit.
The others are built from it. Edit the copy under `source/`, then regenerate the rest.
The [contributor guide](developers/contribute.md) explains how to prepare a checkout and choose the checks.

## One source per asset

| Location | Owns |
| --- | --- |
| `source/adaptable.marketplace.json` | Marketplace entries and canonical primitive references |
| `source/plugins/` and `source/profiles/` | Plugin composition and repeatable selections |
| `source/skills/` and `source/agents/` | Task procedures, bundled resources, and agent profiles |
| `source/instructions/` and `source/concepts/` | Shared policy and reusable semantic guidance |
| `source/hooks/` | Event declarations, executable effects, and host adapters |
| `source/schemas/` and `source/evals/` | External contracts and evaluation definitions |
| `source/templates/` | Primitive scaffolds |
| `tools/` | Graph admission, projection, installation, release, and repository automation |
| `docs/` and `guidance/` | Operational guides and source-backed system explanations |

`.agents/plugins`, `.github/plugin`, and `docs/public` are generated, and so is every other file that `.gitattributes` marks.
The [architecture reference](../source/ARCHITECTURE.md) explains the detailed mechanisms.

## From source to a host

A plugin manifest selects canonical references, such as `skills/semantic-ratchet`.
The [graph validator](../tools/validate-source-graph.mjs) admits their identities, paths, and dependencies.
A projector then builds each host's package. [xchg](https://github.com/amichne/xchg) does this for some hosts, and our older Pkl projector does it for the rest.
[Where xchg fits](how-it-works.md#where-does-xchg-fit) lists the projector for each host, and the [projection runbook](pkl-projection.md) has the commands.

See [plugins and profiles](developers/composition.md) and [hooks and resources](developers/hooks.md) for concrete examples.

## Host support

[What each host supports](how-it-works.md#host-support) compares instructions, agents, and hooks.
The [projection runbook](pkl-projection.md) owns exact provider details.

## Delivery and evidence

`package.json` owns the shared product version.
Harness publication updates moving provider branches.
Release publication promotes qualified retained bytes into versioned artifacts.
These operations have separate owners in the [release procedure](releases.md).

Tests and schema gates support specific contract claims.
Decision evaluations examine supplied instructions.
Execution evaluations need pinned repositories and independent host evidence.
See [schemas and evaluations](developers/contracts-and-evals.md) for those limits.

`docs/site.json` maps canonical pages into `docs/public` for Mintlify.
The [documentation procedure](documentation.md) checks claims, links, and freshness against source.
