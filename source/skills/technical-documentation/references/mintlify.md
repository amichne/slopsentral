# Mintlify Sites

Use this reference when a repository owns docs through a Mintlify `docs.json`.
Commands follow the current Mintlify CLI documentation, reviewed 2026-11-28.

## Discovery

- Read `docs.json` before editing pages. It owns the theme, navigation, redirects,
  and the OpenAPI specifications that the site loads.
- Find the content root and any generator that writes into it. When a generator
  or projection produces the MDX pages, change its source and rerun it instead
  of editing the generated copy.
- Identify the deployment's source repository, branch, and directory before you
  claim what the published site serves.
- Prefer the repository's pinned CLI wrapper or toolchain when one exists.

## Authoring Pattern

- Add a page and its single navigation entry in the same change.
- When a public path changes, add a redirect from the old path in `docs.json`.
- Use frontmatter only for fields the page needs, such as `title` and
  `description`.
- Reuse the components the site already uses. `mint validate` fails on an
  unknown component, an undefined variable, or a missing snippet file.

## Checks

```bash
mint validate
mint broken-links --check-anchors --check-redirects
mint dev --no-open
```

- `mint validate` runs the strict build, including OpenAPI validation of the
  specifications named in `docs.json`. Its warnings do not fail the build.
- `mint broken-links` checks internal links. `--check-anchors` adds heading
  anchors, and `--check-redirects` follows redirects. It does not link-check the
  specification files themselves.
- `mint dev` serves a live-reloading preview at `http://localhost:3000` and
  applies redirects locally. Search and the assistant need `mint login` in a
  local preview.

## Publication

A local build or preview proves neither deployment nor the served content.
Mintlify deploys from its configured Git source; a merge or a dashboard publish
is a publication action that needs its own authorization. To claim a published
match, read the requested remote pages, as described in
[rendered-site-proof.md](rendered-site-proof.md).
