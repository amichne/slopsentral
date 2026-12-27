# Text Assessment

## Contract

Use `scripts/assess_text.py` as the only measurement entry point. Every
document gets the same rules. The supported input is UTF-8 English prose in
`.md`, `.mdx`, or `.txt` files. For other formats, supply a supported prose artifact.
Do not infer prose from source code. Language is an explicit caller precondition, not an auto-detection
claim. Non-English assessments are unqualified.

The fixed policy reports:

- Located findings. Each finding names its rule and its tier, BLOCKING or
  ADVISORY. The [prose policy](prose-policy.md) lists the rules and the edit each one names.
- Terminology findings from the JSON contract's scoped replacement and review targets.
  Each document reports its terminology scope.
  Existing Markdown contracts keep their alias, casing, and marker rules.
  The glossary owner supplies both formats without implicit migration.
- Informational metrics: `words`, `sentences`, `wordsPerSentence`, and
  `fleschKincaidGrade` (`0.39 * words / sentences + 11.8 * estimatedSyllables / words - 15.59`).
  Counts come from the pinned Vale parser; the wrapper independently checks
  the arithmetic against the reported value, within its two-decimal precision.
  No metric produces a finding or changes the exit status. A document with only
  headings or tables has no sentence to measure, so it omits `metrics` and is still linted.

## Run

Install the exact [Vale 3.24.0 release](https://github.com/vale-cli/vale/releases/tag/v3.24.0)
for the host, verifying the archive against its release checksums. A newer
package-manager version is not an equivalent engine. The skill does not
install binaries or download style packages during assessment.

From the skill directory:

```sh
uv run --locked --script scripts/assess_text.py --glossary /path/to/glossary.json /path/to/README.md /path/to/runbook.md
```

Use `--vale-bin /absolute/path/to/vale` when the pinned executable is not on
PATH. Inputs must be explicit files. The procedure freezes each document and
the glossary once. It disables global Vale configuration and strips `VALE_*` environment overrides.
Its temporary configuration contains only the locked resources and glossary-derived literal rules. It never changes source
files. The assessment rejects Vale controls in HTML and MDX comments outside fenced code.
It neutralizes the comment opener in fenced examples before Vale reads the snapshot. Line and column positions stay the same.
The report hashes the original bytes.

Vale's native format parser determines prose boundaries, not a hand-written
Markdown stripper. In markup, code spans and blocks, URLs, math, and frontmatter
are excluded. Heading and table text can receive diction and terminology
findings, but Vale's summary metric excludes headings and table cells. Lists,
link labels, and blockquotes remain prose; review attributed quotes without
silently rewriting them. Plain text has no markup exclusions. The document path does not select rules.

## Outcomes

The canonical output contract is [text-assessment.schema.json](text-assessment.schema.json).

- `ASSESSED`: measurements and glossary checks ran. This is not a pass label.
- `INCOMPLETE`: measurements ran, but no glossary was provided. Do not claim
  checked terminology; the report retains useful evidence.
- `REJECTED`: a finite failure identifies the stage. Missing/wrong Vale,
  resource drift, invalid input/glossary, inline overrides, failed processes,
  malformed engine output, and a document with no sentence and no finding cannot produce success.

Exit 0 means an assessed artifact has no BLOCKING finding; ADVISORY findings
can remain. Exit 1 means a BLOCKING finding remains. Exit 2 means rejection or
incomplete terminology coverage.
Keep the engine version, policy digest, glossary digest, document digests,
metrics, and located findings. Compare metrics only under the same policy and
glossary. Reports omit time and temporary paths, so repeated runs over the
same inputs can be byte-identical. Paths refer to the supplied artifacts.

Resolve a known alias against its definition before migrating it. An ordinary
word that coincides with a glossary term may need clarification, not forced
uppercase. The glossary's meaning outranks a generic diction suggestion. When
precision requires retaining a flagged sentence or term, record the rule,
location, and reason outside the source; the automated finding remains visible.
Do not add an exemption, switch thresholds, or create a synonym to hide it.

## Readability Validation

The report always says `comprehension.type: NOT_ASSESSED`. Flesch-Kincaid uses
counts and estimated syllables; it does not validate factual accuracy,
information order, grammar, or task completion. Even scrambled sentences can
receive the same score. Separately ask a fresh reader to identify the intended
action, prerequisites, and result from the document alone. Check those answers
against the authoritative source. Record who or what performed the test and
its unresolved questions; simulated reader review is not observed human proof.

## JSON Terminology

Read the [glossary contract](glossary-contract.md) for structured entries and scope rules.
The wrapper parses the JSON source once and uses its immutable glossary for rule generation.
It generates `Terminology.yml` for replacement targets and `TerminologyReview.yml` for context review.
Review targets have no replacement action.
The wrapper never fetches citation URLs.
The generated Markdown view remains a reader artifact, not another editable contract.

The assessment and editor use the locked `assets/vale/.vale.ini`.
The wrapper adds the scoped glossary rules to the bundled rules.

## Resource Maintenance

Every bundled rule is local work under `assets/vale/styles/Slopsentral/`; the
bundle imports no upstream style. Read [provenance](provenance.md) for the
measurements behind the rule set. Do not run `vale sync` or add a `Packages`
setting. Direct Vale/editor integration can preview the bundled `.vale.ini`,
but only the wrapper examines integrity and loads the glossary; editor previews
are not completion evidence.

Change a rule through the [prose policy](prose-policy.md#change-a-rule).
Change the policy, its lock digests, the schema, fixtures, and the CI engine pin
together when upgrading Vale. The lock records the integrity of reviewed source.
It is not a signature. A person can change both the rules and the lock.

```sh
VALE_BIN=/absolute/path/to/vale uv run --locked python -m pytest scripts/tests
```

Each rule carries a case it must flag and a near miss it must not flag; `vale test --coverage styles`
runs them from `assets/vale`. The other fixtures prove hand-counted arithmetic, tier
assignment, filename/context invariance, separate-process repeatability, literal
alias matching, markup boundaries, and fail-closed input/configuration handling.
Repository Node tests also validate real reports and rejected shapes against the canonical schema.
