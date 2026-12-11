# Provenance

Code Knowledge Base owns the claim ledger workflow, its grammar, and the
[ledger command](../scripts/knowledge_ledger.py) with its adjacent lock.
This repository wrote the command. It bundles no upstream files, examples, or templates.

## Line relocation

The `lines` anchor ports the `repo-lines-v1` relocation semantics from OpenWiki 0.9.0.
A version records hashes of the range, its first and last lines, and up to three context lines on each side.
A range relocates only to a unique span with the same content and context.
The Python code reimplements that behavior.
Keep these semantics when you change relocation.

## Retired material

Earlier releases bundled an OKF page format with its validator, visualizer, example bundles,
a knowledge overlay, a drift hook, and an area-digest documentation runtime.
The OKF assets came from `https://github.com/sniperunder123/okf-knowledge` (path `okf`) and
`https://github.com/duyet/codex-claude-plugins` (path `okf/skills/okf-refactor`).
Those sources supplied no license declaration.
Git history keeps the removed files. Preserve upstream notices before any future import.
