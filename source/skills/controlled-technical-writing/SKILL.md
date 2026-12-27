---
name: "controlled-technical-writing"
description: "Use when writing or revising technical prose, running the shared two-tier Vale prose policy, or creating or extending a glossary of domain terms."
---

# Controlled Technical Writing

Write technical prose that uses direct language and stable terminology. Apply
this skill to prose, not code, identifiers, command syntax, or creative and
marketing copy.

## Evidence and Voice

For text the user will publish or send, establish audience, purpose, supplied
facts, and the user's actual position. Never invent a first-person experience,
result, preference, or commitment. Retrieve public facts only when research is
part of the task. Complete supported passages and mark material gaps; ask only
for missing personal information that changes the text.

Preserve the requested shape, including a one-sentence review comment. Leave an
already accurate, clear passage unchanged. Quoted text and attributed prose keep
their original voice. When establishing a claim's support or deciding whether
an edit is justified, read [grounding](references/grounding.md).
For source lineage or an upstream reconciliation, read [provenance](references/provenance.md).

## Prose Policy

The bundled Vale rules have two tiers. Each rule belongs to exactly one.

- **BLOCKING** rules are deterministic, have near-zero false positives, and
  name the exact edit. A BLOCKING finding on a changed line fails CI.
- **ADVISORY** rules need judgment. Their findings go to the author or to an
  agent's report and never fail a run or appear in CI.

The policy has no spelling check, no vocabulary, and no readability threshold.
Read [prose policy](references/prose-policy.md) for the rule table, to add a
glossary term, or to promote, demote, add, or remove a rule; every change needs
the measurement that reference describes.

Use only the standalone Vale CLI and the bundled local rules.
Do not connect to Vale CMS or Vale MCP servers, and do not send project prose to a hosted service.
When the selected check needs Vale setup or configuration, read
[local Vale](references/vale-local.md) for the installer and offline archive input.
Reuse an established glossary term when its meaning matches the source.
Before defining or registering a domain term, read
[glossary authoring](references/glossary-authoring.md).
For a new glossary, use the [JSON Schema](references/glossary.schema.json) and
[entry example](assets/glossary-entry.json).

## Workflow

1. Load the repository's nearby writing rules and source material.
   Identify whether the task is a short edit, durable documentation, or a requested measurement.
2. Find the repository's existing glossary before drafting durable documentation.
   Reuse its owner and load [glossary-contract.md](references/glossary-contract.md).
   For an authorized documentation generation, rewrite, or knowledge migration
   with no glossary, follow [glossary authoring](references/glossary-authoring.md#bootstrap-a-missing-glossary)
   to create a minimal source-backed glossary. A short reply, isolated wording
   edit, assessment-only request, or ordinary code task does not trigger creation.
3. Resolve known synonyms against the glossary. Migrate clear matches to the
   canonical term. Preserve and flag an ambiguous term rather than inventing a
   definition or blocking unrelated edits.
4. Draft or revise only the requested text. Preserve an accurate passage when
   the proposed edit supplies no supported improvement.
5. Check facts, terminology, and the requested shape. For short replies and
   small edits, this review is enough unless repository policy requires
   more. Use the repository's existing prose checks for durable documents.
6. Run the bundled assessment when the user requests measurement or the
   repository selects it. Fix every BLOCKING finding with the edit its message
   names. Apply an ADVISORY finding only when it improves the passage without
   changing facts or quotations. Rerun after edits.

## One Measurement Procedure

Read [text assessment](references/text-assessment.md) before measuring text.
From this skill directory, run:

```sh
uv run --locked --script scripts/assess_text.py --glossary /path/to/glossary.json /path/to/document.md
```

The procedure uses Vale 3.24.0 with bundled rules whose integrity is checked.
It reports located findings with their tier, informational document metrics,
and the glossary scope. It exits 1 only for a BLOCKING finding.
Preserve the JSON report and its input hashes. Missing dependencies, invalid
input, and policy overrides are typed failures, not permission to substitute
another tool.

If no glossary exists after the applicable authoring workflow, omit `--glossary`.
The report retains the findings but is `INCOMPLETE`; terminology consistency
has not been checked. Assessment alone does not authorize glossary creation.
Do not invent definitions to get a successful check.

## Writing Rules

- Use one name for one concept.
- Use names that current domain sources use for the same concept.
- Do not infer synonymy from related roles or similar wording.
- Use common, concrete words.
- Use active voice when the actor is known.
- Use a verb for an action instead of a noun phrase.
- Put one instruction in each sentence.
- Put conditions before the action they control.
- If one condition overrides an outcome in every case, introduce it before
  describing the cases it overrides. Then explain the remaining cases in the
  order the reader can decide them. Preserve every outcome and exception.
- Keep one topic in each paragraph.
- Remove filler, marketing claims, and unsupported adjectives.
- When a draft calls a change important, say what the reader can now do or what
  happened. If the source gives no consequence, omit the claim of importance.
- If a draft says "experts agree," name the source and state what it found.
  If the source is missing, flag the claim for the author or omit it.
- Keep the author's phrasing and rhythm where they carry meaning. Cut a stock
  opening or an ending that repeats the point.
- Remove stock patterns, such as inflated significance, negative parallelism,
  and conversational residue, without adding a fact that the source does not
  supply. Mark a missing fact with `[source needed: ...]` instead of guessing.
- In a style review, quote the passage and explain what a reader can miss.
  Wording alone cannot establish who wrote it.
- Give each condition a clear action. If a sentence carries several conditions,
  put the main point first or break the cases into a list.
- Preserve necessary precision and natural technical vocabulary.

## Final Check

- Each concept has one name.
- Each sentence states one clear action or fact.
- Every claim is supported by the source material.
- Ambiguous domain terms follow the repository glossary when one exists;
  code tokens, standard acronyms, and quoted text are not renamed by guesswork.
- Every known synonym was migrated or returned for clarification.
- No glossary registration shadows an existing term, synonym, or definition.
- Structured glossaries use the JSON source and its generated reader view.
- Existing Markdown glossaries keep their declared casing and marker grammar.
- The output contains no preamble or closing text that the user did not request.

## Completion Criteria

The requested prose preserves the source meaning, terminology, and requested shape.
When assessment is required, keep its report and resolve each BLOCKING finding.
A BLOCKING finding you would not fix is evidence against the rule: report it
with its location under the [prose policy](references/prose-policy.md#change-a-rule)
instead of rewording around it. Never disable a rule to manufacture a clean run.
Report an unavailable required assessment or missing glossary explicitly; do
not imply that unmeasured prose passed. For substantial
documents, assess the reader's intended action separately; a numeric score never
proves comprehension.

## Provenance

This is a local rewrite informed by the controlled-language approach in
[The cure for AI slop](https://github.com/woosal1337/blog/tree/main/videos/ep01-the-cure-for-ai-slop).
It does not claim certification against ASD-STE100.
