# Prose Policy

## Tiers

Each bundled rule has exactly one tier. The `TIERS` table in
`scripts/assess_text.py` owns the assignment, and each tier has one Vale level.

| Tier | Vale level | Requirement | Consumer |
| --- | --- | --- | --- |
| BLOCKING | `error` | Deterministic, near-zero false positives, and a message that names the exact edit | CI fails on a finding in a changed line |
| ADVISORY | `suggestion` | A useful edit that needs the author's judgment | The author, locally or in an agent's report |

No rule uses `warning`. A finding whose level disagrees with its rule's tier is
`POLICY_DRIFT`. Fix a BLOCKING finding with the edit it names. Apply an
ADVISORY finding only when the edit keeps every fact.

## Rules

| Rule | Tier | Flags | Edit |
| --- | --- | --- | --- |
| `Slopsentral.Diction` | BLOCKING | `utilize`, `in order to`, `prior to`, and other wordy forms with one plain equivalent | Use the named replacement. |
| `Slopsentral.Repetition` | BLOCKING | A word typed twice, such as `the the` | Delete the repeated word. |
| `Slopsentral.GlossaryMarker` | BLOCKING | A `§TERM§` marker outside the glossary | Delete the markers. |
| `Slopsentral.Terminology` | BLOCKING | A glossary `REPLACE` form | Use the canonical term. |
| `Slopsentral.Chatbot` | ADVISORY | Chat residue, such as `I hope this helps` | Delete the phrase and repair its sentence. |
| `Slopsentral.Modals` | ADVISORY | A hedged instruction, such as `you should` | Give the instruction directly or state the condition. |
| `Slopsentral.Vocabulary` | ADVISORY | A stock phrase, such as `seamless` | Replace it with the fact it stands for, or delete it. |
| `Slopsentral.Framing` | ADVISORY | Negative parallelism, such as `not just X, it's Y` | State what the subject does. |
| `Slopsentral.Trailing` | ADVISORY | A trailing clause that asserts significance | End the sentence, or state the effect and its source. |
| `Slopsentral.TerminologyReview` | ADVISORY | A glossary `REVIEW` form | Compare it with the definition before you replace it. |

Code spans, code blocks, URLs, and front matter are not prose.
There is no inline override, because the assessment rejects `vale off` comments.
To mention a flagged phrase, put it in a code span.

## Not Checked

These checks were measured and removed, because their findings did not lead to edits:

- Spelling and term casing: all 20 sampled spelling hits and all 12 sampled
  casing hits named code tokens, product names, and repository slugs.
- Sentence length and readability grades: one of six long-sentence hits was
  worth an edit. The assessment still reports document metrics as information.
- Document-type and commit-message styles: no authored path selected them.

## Add a Term

Spelling has no accept list, so a new technical word needs no registration.
Register a term only when the repository must reject a wrong form of it.

1. Read [glossary authoring](glossary-authoring.md) and add or extend the entry.
2. Add a `REPLACE` form for a wrong form that always has the same correct
   replacement. The generated `Slopsentral.Terminology` rule blocks it.
3. Add a `REVIEW` form for a form whose meaning depends on context. The generated
   `Slopsentral.TerminologyReview` rule reports it as ADVISORY.
4. Validate the glossary and regenerate its reader view through the glossary owner.

## Change a Rule

Promote, demote, add, or remove a rule only with a measurement.

1. Run the pinned Vale with the candidate rule over every authored Markdown file.
   Also run it over a held-out sample that the rule's tokens were not tuned on.
2. Label every hit, or at least 20 drawn across the rule's forms, as
   TRUE-ACTIONABLE (a real problem with a clear edit), TRUE-LOW-VALUE, or FALSE.
3. Choose the tier from the labels:
   - BLOCKING needs no FALSE hit in the sample, a message that names the edit,
     and no repository hit that you would leave unfixed.
   - ADVISORY needs most hits to be TRUE-ACTIONABLE.
   - Otherwise remove the rule.
4. Give the rule a `tests` case that it must flag and a near miss that it must
   not flag. Run `vale test --coverage styles` from `assets/vale`.
5. Update the `TIERS` table, the rule list in the text-assessment schema, and
   the digests in `assets/vale/resources.lock.json`.
6. Record the counts and the sample in [provenance](provenance.md).

Demote or narrow a BLOCKING rule when a reviewer confirms one false positive.
Do not reword correct prose to avoid it.
