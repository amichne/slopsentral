# Maintain source-backed documentation

Slopsentral treats documentation as part of software design and maintenance.
A change connects its consumer, invariant, implementation, executable evidence, and explanation.
Use that connection to understand the system before a change and examine its effects afterward.

## Choose the owner

[OpenWiki](../openwiki/quickstart.md) owns the repository's OKF explanations.
Its native lifecycle owns page assignments, Claims, source versions, indexes, and finalization.
The guides in `docs/` own operational commands and recovery procedures.
The [glossary](GLOSSARY.md) supplies provisional definitions from `glossary.json`.
Generated provider trees and installed caches consume these authored sources.
The [Mintlify site](mintlify.md) also consumes the canonical guides and OKF pages through a checked projection.

[OKF](https://github.com/GoogleCloudPlatform/knowledge-catalog/blob/main/okf/SPEC.md) represents concepts as Markdown with YAML frontmatter.
The bundled validator implements its established minimal format contract.
OpenWiki 0.6.1 owns this repository's producer fields and versioned Claims.
This workflow does not claim complete support for every optional field in the evolving upstream specification.

Use the existing store in another repository.
Create a new store only for an authorized documentation task with no existing owner.
An ordinary code task needs focused retrieval and impact review, without an automatic full rewrite.

## Select the requested work

For a bounded question, read the smallest relevant explanation and verify the
needed source claims. Finish with that evidence without opening a rewrite run.

For a source change, inspect the affected explanation. Update it when behavior
or its explanation changes; otherwise record the source review through the
existing procedure without rewriting accurate prose.

For an authorized knowledge rewrite or adoption, use the existing store and its
native lifecycle. A new store needs a requested capability with no suitable owner.

## Use the distributed practice

Code Knowledge Base ships the runtime, dependency lock, configuration schema, adoption procedure, and complete example project.
The [portable procedure](../source/skills/code-knowledge-base/references/portable-documentation.md) supports a different project layout and a standalone OKF store.
It needs no Slopsentral checkout or OpenWiki state for that backend.
An OpenWiki project keeps its native lifecycle.

Slopsentral uses that same authored runtime through `bin/slopsentral-docs`.
Project policy lives in [coverage.json](coverage.json), without a checkout-only implementation.
The [package tests](../tools/tests/documentation-portability.test.mjs) exercise the shipped runtime in independent projects through the Codex, GitHub Copilot, Amp, and Pi projections.
The Claude Code projection depends on a fetched xchg checkout, so these tests do not exercise it.
They prove byte identity and portable command behavior, without host registration or model calls.

When changing the portable runtime or its package, run the existing independent-project check:

```sh
python3 tools/toolchain.py run -- node --test tools/tests/documentation-portability.test.mjs
```

## Connect a change to its explanation

1. Read the owning code, public contract, callers, and focused tests.
2. Read the smallest existing explanation that describes the changed mechanism.
3. Name the consumer, invariant, accepted behavior, rejection case, and evidence limit.
4. Trace one real path across the affected owners.
5. Change the implementation and its faithful executable evidence within the authorized scope.
6. Refresh affected explanations, operational steps, and conceptual links.
7. Complete the native page queue when the affected explanation belongs to OpenWiki.
8. Examine documentation structure, links, freshness, terminology, and prose.
9. Record reviewed inputs after the source review and native finalization.

A useful explanation describes the mechanism and its reason.
It connects entry points, state transitions, failures, recovery, and neighboring concepts where those details matter.
A directory inventory cannot establish that coverage.
Keep current behavior, accepted decisions, examples, historical results, and unknowns distinct.

## Maintain the coverage map

[coverage.json](coverage.json) maps each maintained area to source selections and documents.
Schema version 2 also declares the knowledge backend, source roots, document roots, entrypoints, auxiliary pages, and fingerprint exceptions.
The bundled [schema](../source/skills/code-knowledge-base/references/documentation.schema.json) describes the external shape.
The runtime also rejects invalid path relationships and missing inputs.
A selection names one exact file or a directory prefix with a final slash.
Each area needs nonempty sources and at least one OKF explanation.
Each authored guide needs an area or an explicit historical classification.
Source files under `source/`, `tools/`, and `.github/workflows/` need an area.

The map establishes declared coverage.
It does not establish that the prose explains every branch or caller.
Add conceptual links that support the reader's next decision.
Keep local Markdown links and heading anchors valid after a rename.

Historical audits remain under their existing paths.
Their dates, model identities, results, and limits describe those historical runs.
They do not establish current measurements or current host behavior.
The [documentation index](index.md) separates those records from current guides.

## Examine freshness

The [documentation command](../source/skills/code-knowledge-base/scripts/documentation.py) supplements native Claims with a repository-wide review record.
It reads Git's tracked and unignored file inventory, including local new files.
It compares reviewed source and document fingerprints with `knowledge.lock.json`.
New, changed, renamed, and deleted selected inputs invalidate that record.

```sh
python3 tools/toolchain.py run -- slopsentral-docs check
```

`CURRENT` means that the selected fingerprints match the record.
`STALE` names affected areas and paths.
`REJECTED` reports invalid configuration, absent inputs, missing coverage, broken links, invalid OKF, or incomplete native state.
An active `.run.json` or a checkpoint without `status: complete` rejects admission.
Every wiki concept needs a nonempty native Claim set.

The command reads native sidecars without changing Claim identities or evidence versions.
It does not replace OpenWiki's source resolver or semantic review.
Its local link procedure examines Markdown links, reference links, images, and heading anchors.
External URLs and embedded HTML links need separate examination.
Historical audit links remain historical and receive no live-link guarantee.

This project explicitly excludes product-version fields in canonical plugin manifests and marketplace references through `fingerprintIgnores`.
The portable runtime has no implicit Slopsentral paths or version exceptions.
Every other field still affects the fingerprint.
This exception permits Release Please's existing version-only updates.
Version admission and synchronization remain with the [release owner](releases.md).

After source review, complete OpenWiki's native lifecycle and examine the source diff.
Then record the reviewed inputs:

```sh
python3 tools/toolchain.py run -- slopsentral-docs record
python3 tools/toolchain.py run -- slopsentral-docs check
```

`record` refuses broken structure and unfinished native state.
It also rejects every prepared input as a lock target and preserves foreign existing targets.
Owned receipts carry the `KNOWLEDGE_REVIEW` kind and a valid digest map.
It records a review assertion, without proof that a reviewer understood every statement.
Never use it only to silence a stale result.
Review the resulting lock diff alongside the affected pages.
Record a no-change reason in the PR description or an existing task review receipt.

## Check the claim ledger

The [claim ledger command](../source/skills/code-knowledge-base/scripts/knowledge_ledger.py) runs beside the freshness gate and replaces nothing yet.
Each `AGENTS.claims` file declares claims: one sentence in one host section, with the evidence it pins or requires.
The root [ledger](../AGENTS.claims) seeds three claims about the route table.
`knowledge.lock` holds the attested evidence versions, and only `confirm` writes it.

```sh
python3 tools/toolchain.py run -- slopsentral-knowledge check
python3 tools/toolchain.py run -- slopsentral-knowledge confirm route-source-graph
```

`check` also resolves the links and anchors of every authored Markdown file, including archived audits.
`.gitattributes` excludes generated trees through `linguist-generated` and the OKF example bundles through `-knowledge-links`.
CI runs `check` in the Validate Source workflow.
After you re-read changed evidence, run `confirm` in the same change.

## Complete an OpenWiki rewrite

Use the external `openwiki` integration from the exact Git root.
Start or resume the durable run, submit the page plan, and consume assigned pages sequentially.
Each material Claim cites current repository evidence.
Keep unchanged Claim identities.
Recheck stale Claims before confirmation, revision, or retraction.
Finish only after every page job succeeds.

OpenWiki owns its generated indexes, sidecars, provenance, and checkpoint files.
The standalone OKF utilities support other bundles.
They cannot substitute for native OpenWiki submission and finalization.
See [the native procedure](../openwiki/workflows/documentation.md) and [backend handoff](../source/skills/code-knowledge-base/references/knowledge-backend-handoff.md).

## Examine prose and report evidence

```sh
python3 tools/toolchain.py run -- slopsentral-prose changed
uv run --locked --script source/skills/controlled-technical-writing/scripts/check_glossary.py docs/glossary.json --check-render docs/GLOSSARY.md
python3 tools/toolchain.py run -- slopsentral-docs check
python3 tools/toolchain.py run -- slopsentral-site check
```

The prose command uses the pinned Vale 3.24.0 procedure and repository glossary.
Keep its JSON report and review findings at their reported locations.
GitHub annotates new warnings and all blocking findings. Repeated spelling
warnings share one annotation per word in each file. The report lists every location.
`ASSESSED` describes a completed assessment, without a promise of clean prose.
A readability score cannot establish comprehension.

The [focused tests](../tools/python_checks/test_documentation.py) exercise real temporary repositories and the command interface.
They cover accepted input, source drift, page drift, broken links, missing coverage, invalid OKF, and unfinished native state.
CI and `npm run verify` run the same documentation gate.
A generated documentation PR still needs source review and an updated review record before admission.
No documentation command installs a plugin, publishes a release, or changes a deployed site.
The separate [site procedure](mintlify.md) examines deployable input and current live content before a website publication claim.
