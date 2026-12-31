# How does one definition reach five hosts?

A host is the app that runs your agent: Claude Code, Codex, GitHub Copilot, Amp, or Pi.
Each one expects plugins in its own layout, with its own manifest and its own idea of a hook.

The [`tdd` skill](../source/skills/tdd/SKILL.md) works in all five, and this repository holds one authored copy of it.
How does it get there?

## Follow one skill

```mermaid
flowchart LR
  source["One authored copy"] --> plugin["Plugin manifest"]
  plugin --> xchg["xchg"]
  plugin --> pkl["Our older projector"]
  xchg --> claude["Claude Code"]
  xchg --> copilot["GitHub Copilot"]
  pkl --> codex["Codex"]
  pkl --> amp["Amp"]
  pkl --> pi["Pi"]
```

1. **We write it once.** `source/skills/tdd/` holds the skill and its files.
2. **A plugin points to it.** The [Software Engineering manifest](../source/plugins/software-engineering/plugin.json) lists `skills/tdd` by path. A check rejects a missing file, a duplicate name, or a cycle.
3. **A projector builds the plugin for each host.** It copies the skill and writes the manifest and layout that the host expects.
4. **You install the result.** The [`slopsentral` command](cli-install.md) uses your host's own plugin commands where it has them.

## Where does xchg fit?

[xchg](https://github.com/amichne/xchg) does step 3. It reads one host-neutral description of a marketplace, writes the native form for a host, and reports each value that the host can't hold.
Each host that moves to xchg is one set of layout rules that we stop maintaining here.

We're partway through the move to xchg:

| Host | Who builds the published plugins | What CI does with xchg |
| --- | --- | --- |
| Claude Code | xchg | Checks the published form |
| GitHub Copilot | xchg | Checks the published form |
| Codex | Our older projector | Builds it with xchg too, compares, and checks the published form |
| Amp | Our older projector | Builds it with xchg too, compares, and checks the published form |
| Pi | Our older projector | Builds it with xchg too, compares, and checks the published form |

xchg publishes the Claude Code and GitHub Copilot plugins.
The older projector still publishes the Codex, Amp, and Pi plugins.
CI fails when the two projectors differ in a way that we haven't reviewed.
`xchg check` accepts the published form of all five hosts with no findings.

The split of work is simple. This repository owns what the skills say, which plugin holds them, and what we want on each host. xchg owns how a marketplace becomes native to a host.
Its [own documentation](https://github.com/amichne/xchg#readme) covers how that works and how to use it for your marketplace.

## Is it really the same skill?

Yes. We built the packages for all five hosts from version 4.0.79 and compared them with the source.
Each package held all 40 skills, and all 703 of their files were identical to ours.

You can compare the published copies yourself. Four hosts have a branch that you can read without installing anything:

```sh
git clone https://github.com/amichne/slopsentral.git
cd slopsentral
for tree in claude:plugins codex:.agents/plugins github-copilot:.github/plugin amp:.amp/plugins; do
  git rev-parse "origin/harness/${tree%%:*}:${tree#*:}/software-engineering/skills/tdd/SKILL.md"
done
```

Git names a file by its content, so four identical IDs mean four identical files.
Pi has no branch. Its plugins come in the [release archive](pi-install.md).

If an ID differs, a publication can be in progress. Compare the `Source-Commit` line in the last commit of each branch.

## Host support

The skills are the same everywhere. The parts around them depend on the host:

| Host | Shared instructions | Agents | Guard against edits to generated files |
| --- | --- | --- | --- |
| Claude Code | Hook at session start | Installed as plugin agents | On |
| Codex | Hook at session start | Files included; [some clients need a manual step](parallel-work.md#named-codex-roles) | [You turn it on](developers/hooks.md#turn-optional-hooks-on-or-off-in-codex) |
| GitHub Copilot | Hook at session start | Listed in the plugin | Registered in the plugin |
| Amp | Added on every turn | Reference files only | Reference files only |
| Pi | Loaded inside Pi | Role prompts, and [child sessions with an extension](pi-install.md#parallel-work) | Reference files only |

[Workflow profiles](profile-lifecycle.md) configure Codex.

## What does this prove?

It proves what is in each package. The checks compare files, and they run without a host or a model.

They leave two questions open: does your host load the skill, and does the model follow it?
Your own session answers those. [Ask a question that you can check](cli-install.md#check-that-it-worked) after you install.

## Next

- [What can I ask my agent?](index.md)
- [Where does each part live?](codebase.md)
- [How do I build a package for one host?](pkl-projection.md)
