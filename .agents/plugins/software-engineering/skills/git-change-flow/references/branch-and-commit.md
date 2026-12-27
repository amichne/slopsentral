# Branch And Commit Flow

Use this reference when a task asks for a branch, staging, or a commit.
`pull-request-lifecycle` owns pushes and pull requests.

## Branching

- Inspect `git status --short --branch` before branching.
- If on `main`, `master`, `trunk`, or another protected branch, create a topic
  branch before commit-worthy edits unless the user requested otherwise.
- Use the branch prefix the user or repository documents. Without one, use no
  prefix.
- Keep the branch name short, lowercase, and tied to the actual change.

## Staging

- Use `git diff --name-only` and `git diff --stat` to confirm scope.
- Use path-specific staging when unrelated files are dirty.
- Include generated manifests, lockfiles, snapshots, or docs outputs only when
  they are expected consequences of the change.
- Run `git diff --cached --check` after staging.

## Commit Message

- Follow the repository's commit convention. Inspect recent `git log` subjects
  when no convention is documented, and match them.
- Keep the subject about the user-facing or repository-facing change, not the
  implementation mechanics.

## Publication Handoff

For a push or pull request, use `pull-request-lifecycle`. A local handoff
reports the branch, commit, and validation results.
