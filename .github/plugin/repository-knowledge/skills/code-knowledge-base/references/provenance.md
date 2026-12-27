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
