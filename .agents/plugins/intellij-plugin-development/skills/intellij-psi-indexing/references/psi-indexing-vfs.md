# PSI, Patterns, VFS, and Indexing

## PSI and Performance

PSI getters can traverse trees and allocate. Store repeated results locally;
prefer `textMatches()` or `textLength` when full text/range is unnecessary.
Avoid retaining ASTs or documents for unopened files. Use stubs, indexes, or a
gist when the query shape permits it. Cache expensive resolve/type/control-flow
work only with dependencies that invalidate on every fact the result uses.
When cached data depends on indexes, include dumb-mode changes where required.

Use `AstLoadingFilter` or test assertions to prove a code path does not load
unexpected ASTs. Measure a concrete action before and after; do not infer a
speedup from fewer lines of code.

## Element Patterns

Compose high-level `PlatformPatterns`, `PsiElementPattern`, and language-owned
patterns. Test the expected parent/leaf/file shape plus close false positives.
When debugging, inspect PSI first, then condition the `ElementPattern.accepts`
breakpoint to the identifiable pattern rather than stopping on every match.

## Virtual Files

A `VirtualFile` is VFS identity, not necessarily a local disk file. Check
validity, use platform lookup APIs, and refresh only when an external write must
be observed. Traverse with `VfsUtilCore.iterateChildrenRecursively` to avoid
symlink cycles. Do not assume a PSI file always has a `VirtualFile`.

## Quick Fixes Without an Editor

To get the text that a `LocalQuickFix` makes and keep the source unchanged, run
`generatePreview` on a copy from `IntentionPreviewUtils.obtainCopyForPreview(file)`,
with `ProblemDescriptor.getDescriptorForPreview(copy)`. A plain `PsiFile.copy()`
has no preview mark, so an older fix asks to prepare the file for writing and
fails outside the event dispatch thread. The text of the copy is the result only
when the answer is `IntentionPreviewInfo.DIFF` or `DIFF_NO_TRIM`. Report any other
answer as a fix without a known edit.

A problem of `KotlinCleanupInspection` has an `IntentionWrapper`, which answers
`EMPTY`. Take `action.getFileModifierForPreview(copy)`, and call `invoke` on it
with the copy, inside `IntentionPreviewUtils.previewSession`. Without the
session, the fix starts a write action.

## Inspections Without an Editor

`InspectionEngine.inspectEx` runs only a `LocalInspectionToolWrapper` that is
fair. A profile also enables tools that need another entry point, and a run that
leaves them out looks clean. Choose the entry point by the kind of the tool:

| Kind | Entry point for one file |
| --- | --- |
| `GlobalSimpleInspectionTool`, such as `Annotator` | `InspectionEngine.runInspectionOnFile` with a `GlobalInspectionContextBase` that has the profile |
| An unfair tool that is an `ExternalAnnotatorBatchInspection`, such as `KDocUnresolvedReference` | The `ExternalAnnotator` whose `pairedBatchInspectionShortName` is the short name |
| `GlobalInspectionTool` without a graph, such as `RunBlocking` | `runInspection` with an `AnalysisScope` of the project, outside a read action |

- `Annotator` fails unless the current indicator is a `DaemonProgressIndicator`.
  `jobToIndicator(job, DaemonProgressIndicator(), action)` keeps the
  cancellation of the coroutine.
- These entry points return suppressed problems too. Filter them with
  `isSuppressedFor`.
- `RedundantSuppression` runs each suppressed tool with `runInspectionOnFile`.
  That call finds nothing for a tool that reads the whole project, so a needed
  `@Suppress("RunBlocking")` looks redundant. Do not remove a suppression on
  this evidence.
- `KotlinDeprecation` lists only a problem that a registered fix can edit. A
  trimmed IDE without `intellij.kotlin.codeInsight.fixes` runs it, finds nothing
  and logs no error. A test on the full IDE passes, so test for a known finding
  on the distribution that you ship.

## Symbol Identity and Shared Source Folders

A Gradle build can compile one source folder in several projects, for example
with `kotlin.srcDir("../core/src/main/kotlin")`. IntelliJ then has several
owner modules for the folder, but resolves each name in it for one of them.

- Do not compare compiler symbols of one declaration by object equality or with
  a check that uses it, such as `isDirectSubClassOf`. A session of another
  module, or one from before the platform dropped its PSI caches, has another
  symbol. Compare the file and the text offset of the source declaration.
- A default use scope and `getModuleForFile` start from one owner. Add the
  other owners and their dependents before you call a search complete.
- A name in the folder can be another declaration for another owner, for
  example when the owners compile against two versions of a library. Report
  such an answer as incomplete, or resolve it for each owner.
- To find such names, compare name, receiver, and parameter types in the scopes
  of the owners. Ignore `.kotlin_metadata` files, which the JVM compiler does
  not read, and declarations in packages that the file neither names nor
  imports by default, such as `kotlin.collections`. Without these limits,
  nearly each standard library name counts as different.
- Repeat a search in the test and call `PsiManager.dropPsiCaches()` before each
  repeat. A wrong identity check can pass while the caches are warm.
- Give the test source no import that names the declaration under test when an
  operator or an extension must be found without it. The import is a use, and
  it can select another declaration.

## File-Based Indexes

- Register a `FileBasedIndexExtension` under `com.intellij.fileBasedIndex`.
- Derive the map only from supplied `FileContent`; external dependencies cause
  stale entries.
- Use a unique fully qualified index ID, deterministic descriptors and
  externalizers, correct value equality, a narrow input filter, and an index
  version that changes with incompatible storage semantics.
- Prefer standard indexes and `PsiSearchHelper` where they already model the
  query. Use a scalar/single-entry index when that is the actual value shape.
- Collect from one index before consulting another; do not build logic around
  nested access that can deadlock or remain unsupported.

## First-Party Sources

Synthesized from JetBrains SDK documentation audited at
`JetBrains/intellij-sdk-docs@14ecf08ee392d9f42c0f4aadc5aafa911f156e22`:
[file-based indexes](https://plugins.jetbrains.com/docs/intellij/file-based-indexes.html),
[element patterns](https://plugins.jetbrains.com/docs/intellij/element-patterns.html),
[PSI performance](https://plugins.jetbrains.com/docs/intellij/psi-performance.html),
and [virtual files](https://plugins.jetbrains.com/docs/intellij/virtual-file.html).
