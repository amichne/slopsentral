# Repository Instructions

Slopsentral is the authored source for a plugin marketplace: skills, agents, hooks,
instructions, concepts, profiles, evals, and schemas under `source/`, plus the
tooling under `tools/` that validates and projects them for each host.

## Always

- Edit authored source. Installed caches and every file that `.gitattributes`
  marks `linguist-generated` are generated; change their owner, then regenerate
  and prove them with [the generated-file checker](tools/generated.py).
- Extend the existing owner when it meets the contract. Add an owner only for a
  responsibility no current owner can serve.
- Preserve the user's authorization and unrelated work. Source inspection does
  not establish installation, publication, native loading, or model behavior.
- Agent context is in `AGENTS.md` files and the guides that they route to. Never
  add `CLAUDE.md` or another context file that only one host reads.

## Route by the change

Read only the rows that match the work, before acting. Reconsider when the work
moves to another row.

| When the change affects | Read |
| --- | --- |
| Skills, agents, hooks, plugins, profiles, resources, or the catalogs | [Source graph](guidance/source-graph.md) |
| Provider projection, the xchg pin, or generated provider output | [Projection](docs/projection.md) |
| What a host loads, registers, or runs from a plugin | [Observe an agent host](source/skills/tdd/references/real-interface-proof.md#observe-an-agent-host), then [Hooks and resources](docs/developers/hooks.md) or [Projection](docs/projection.md) |
| Native command installation, updates, removal, or setup receipts | [Command installation](docs/cli-install.md#maintainer-change-contract) |
| Pi bootstrap, packages, native hooks, or recovery | [Pi installation](docs/pi-install.md#maintainer-change-contract) |
| Versions, release admission, or promotion of retained artifacts | [Releases](docs/releases.md) |
| Decision cases, graders, routing fixtures, or execution scenarios | [Evaluations](docs/skill-evals.md) |
| Guide facts, `AGENTS.claims` ledgers, the glossary, or knowledge freshness | [Documentation](docs/documentation.md) |
| The Mintlify site, its route map, or a site deployment | [Site](docs/mintlify.md) |
| Portable concepts under `source/concepts` | [Concept instructions](source/concepts/AGENTS.md) |

To apply one of this repository's procedures to the work itself, such as TDD or
Python tooling, select it in the [task catalog](source/CATALOG.md).

## Before handoff

Run the checks for the changed surface listed in [verification](guidance/verification.md).
Report each as passed, failed, skipped, or not run.
