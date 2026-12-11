# Provenance

This is a local adaptation informed by Chris Banes's `grounded-writing` skill at
[chrisbanes/skills, 84c2c53a26614236e644b3ea9eaf891c44704417](https://github.com/chrisbanes/skills/tree/84c2c53a26614236e644b3ea9eaf891c44704417/skills/grounded-writing), reviewed 2026-09-05.
The upstream distribution uses Apache-2.0; a copy is in [Apache-2.0.txt](Apache-2.0.txt).

Local changes: narrower routing, explicit completion evidence, repository-version
checks, and no assumed provider-specific agent. Examples and wording are locally
authored; upstream scripts and templates are not imported. For writing, keep
the user's voice and terminology rather than the upstream author's style profile.

## Editorial guidance

Factory's examples informed the rules on vague attribution and claims of importance.
[Factory human-writing 2.1.0](https://github.com/factory-ai/factory-plugins/blob/e63e519a736140c86f37be95a529a0c44dc9a96e/plugins/droid-evolved/skills/human-writing/SKILL.md).
Its pattern catalogue, reviewed 2026-11-27, also informed the pattern rules below.
The repository at that revision has no license file, so no upstream text or examples are copied.
Factory's own revisions add facts in 13 of its 23 pairs. Its voice section asks for invented opinions and first person.
This skill rejects both under the [grounding rules](grounding.md).

A locally written reference of before-and-after examples was evaluated on 2026-11-27 and then removed.
The revision eval ran gpt-6.1-sol, gpt-6.1-terra, and claude-sonnet-5-5 at low effort, with two repetitions.
The skill with the examples passed 47 of 48 revisions, the skill without them passed 46, and no skill passed 40.
The examples added 5,764 bytes to each load and raised the mean claude-sonnet-5-5 cost per call from $0.0091 to $0.0130.
The one-revision difference is within the noise of two repetitions, so the cost was not justified.

The pattern rules `Vocabulary`, `Chatbot`, `Framing`, and `Trailing` are local work, along with the `Repetition` rule for a repeated word.
Two corpora set their tokens. The first was 150 package README files sampled from this repository's `node_modules` with seed 20261127 (132,547 words).
The second was the 23 "before" passages in Factory's skill.
The pinned policy before this change flagged a pattern in 2 of the 23 passages. The policy after it flags 12 and none of the 23 revisions.
Tokens that the README sample showed in ordinary use were left out. Examples are "feel free to", ", ensuring", and "serves as".
In the same sample, these changes removed measured false positives:

- `indicate` to `show` changed the meaning in each of its 5 hits, so the swap was removed.
- "The simplest way", "the best way", and "the best match" were 8 of 19 claim hits and are now excluded.
- `Vale.Repetition` split dotted names such as `3.x.x` in 7 of 16 hits. `Slopsentral.Repetition` replaces it.
- The glossary-marker rule matched section citations such as "RFC 4291 §2.7". A marker must now start with a letter.

Eve's editorial checklist informed the rules on voice and passage-level review.
[Eve human-writing evaluation](https://github.com/vercel/eve/blob/cbe71057bf2de70af08378e51900e35740f780b9/.agents/skills/human-writing/eval.md).

## Two-tier policy measurement

Measured 2026-12-11 with Vale 3.24.0 over the 258 authored Markdown files
(18,096 lines; files that `.gitattributes` marks `linguist-generated` excluded).
The earlier policy reported 741 findings, 40.9 per 1,000 lines:

| Rule | Level | Hits | Sampled | Actionable |
| --- | --- | --- | --- | --- |
| `Vale.Spelling` | warning | 674 | 20 | 0 |
| `Vale.Terms` | error | 46 | 46 | 0 |
| `Slopsentral.Diction` | warning | 13 | 13 | 0 |
| `Slopsentral.LongSentence` | warning | 6 | 6 | 1 |
| `Slopsentral.Repetition` | warning | 1 | 1 | 0 |
| `Slopsentral.Claims` | warning | 1 | 1 | 0 |

Every sampled spelling hit was a code token, product name, or term of art.
Of 271 distinct flagged words, at most one (`Plugout`) might be a misspelling. Every `Vale.Terms` hit
was `pkl`, `gradle`, or `worktrunk` in a repository slug. Spelling, the vocabulary,
and term casing were removed. The 13 diction hits were `obtain`, `demonstrate`, and `proceed`,
which are correct technical words, so the swaps that can change meaning were cut.
`Use USE` (the USE method) and `the simplest clear call shape` were false positives.
Long sentences, document-type styles, and commit-message styles were removed:
no authored path selected a document type, and no workflow linted commit messages.

The current policy reports 0 findings in the same files. Two held-out corpora
measured the kept rules. The first held 226 pull request bodies, the 247
non-empty bodies of the last 300 commits, and 20,783 Markdown lines that history removed (47,001 lines). The second held the
760 package README files under `node_modules` (138,282 lines), which the
pattern rules' token lists were partly tuned on.

- `Slopsentral.Repetition` flagged `opt-in in` three times in the first corpus,
  so a hyphen now ends a match. In the READMEs, 22 of 24 hits were typed-twice
  words and 2 were deliberate (`please please`, `much much`).
- `Slopsentral.Diction`: 25 of 25 sampled README hits took the named edit
  unchanged. Its one hit in the first corpus quoted the word `utilize`; a code span avoids it.
- `Slopsentral.Chatbot` had no hit in either corpus. It is ADVISORY, because deleting
  a phrase such as `let me know if` leaves a sentence to rewrite.
  `Slopsentral.GlossaryMarker` had no hit outside code; its edit is exact, so it stays BLOCKING.
- `Slopsentral.Framing` had one hit, worth no edit, and `Slopsentral.Trailing` had none.
  Both stay ADVISORY on the evidence of the Factory passages above.
- `Slopsentral.Modals`: 8 of 10 sampled README hits were actionable.

The removed-line corpus loses code fences. Its six other BLOCKING hits fell on
lines that were code in their original files, so they were not counted.

## Local Vale distribution

The local installer pins [Vale 3.24.0](https://github.com/vale-cli/vale/releases/tag/v3.24.0), examined on 2026-10-13.
The official release metadata supplies the archive digests in the script.
The installed archive supplies Vale's MIT license.
The [standalone quickstart](https://vale.sh/AGENTS.md) informs configuration and explicit CLI commands.
The skill excludes its hosted lookup advice and all CMS and MCP integration.
Rule fixtures use the [`vale test`](https://docs.vale.sh/topics/testing) cases of the pinned engine.

Slopsentral owns the installer, configuration, and every rule under `styles/Slopsentral/`.
The bundle imports no upstream style, so it carries no upstream license or notice.
Earlier revisions bundled rules from `vale-cli/readability`, `vale-cli/Std`,
`vale-cli/Google`, Commits v0.2.0, and Diataxis v0.1.0; Git history keeps them.
We calibrated word choice against [Pierre’s Diffs documentation](https://diffs.com/docs).
The edit-state guide uses `retain` for data kept in memory. The beta notice uses `may` for a possible change.
The local rules accept both uses.
Glossary-specific literal rules are generated for each run from the glossary, not fetched from a style package.
`assets/vale/resources.lock.json` records the local file digests.

## Complexity Research Boundary

The assessment reports the Flesch-Kincaid estimate as an informational metric.
[Ladderpath complexity](https://arxiv.org/html/2606.11531v1) and
[morphological complexity](https://www.lingref.com/cpp/wccfl/26/paper1657.pdf)
address different properties from a technical reader's task comprehension.
The [T.E.R.A. comparison](https://dergipark.org.tr/en/download/article-file/375100)
does not establish a universal cutoff for our documents, so no metric produces a finding.

## Glossary protocol

The glossary protocol and template are local work based on the user's naming requirements.
They need current domain usage, standalone definitions, and evidence of equivalence before synonym registration.
They do not treat conceptual similarity as equivalence.
The [authoring reference](glossary-authoring.md#prior-work) cites the terminology sources examined on 2026-10-13.
It uses Microsoft's domain-language guidance, Google's audience guidance, and W3C SKOS's distinctions between labels and concepts.
The ISO 704:2022 overview supplies scope information only, not a claim of full access or compliance.
The glossary's domain sources support the chosen names. Repository contracts determine Slopsentral's local meaning.
Vale's pinned source and local behavior support lexical tooling only.
No upstream protocol, remote server, or terminology service is imported.

## Structured glossary contract

The JSON Schema, immutable parser, traversal, and reader-view generator are local work.
The same skill owns the structured contract and the existing Markdown parser.
External usage URLs remain inert citations.
The [jsonschema documentation](https://python-jsonschema.readthedocs.io/en/stable/validate/) supplies the local schema-validation API.
The contract uses the [W3C SKOS distinctions](https://www.w3.org/TR/skos-primer/) between concept identity, labels, relationships, and scope notes.
It does not implement SKOS or claim that a lexical match proves semantic equivalence.
The repository glossary entries remain provisional and contain no invented replacement targets.
