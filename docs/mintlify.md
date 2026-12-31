# Maintain the Mintlify site

Mintlify publishes `docs/public` from `main` of `amichne/slopsentral` to the [public site](https://slopsentral.michne.com).
`docs/public` is generated: [site.json](site.json) maps canonical pages to routes and holds the Mintlify configuration, navigation, and redirects.
The logo and favicon live in `docs/site`.
Edit those sources or the mapped page, never `docs/public`.

## Change the site

1. Change the mapped canonical page.
2. To publish a new page, add its source, route, and description to `site.json`, and add the route to the navigation exactly once. When the title is a question, add a short `sidebarTitle`.
3. When a route goes away, add a redirect to its replacement.
4. Regenerate the projection:

```sh
python3 tools/toolchain.py run -- uv run --locked tools/generated.py --write docs-site
```

The projector refuses to write when a mapped source is missing (`MISSING_SOURCE`), a link or anchor is missing (`LINK`), or the claim ledger has input errors (`LEDGER`).

## Cite claims on the site

A claim reference, such as `[text](AGENTS.claims#ID)`, becomes a link to a citation at the end of the page.
The citation holds the claim statement and links to its evidence on `main`.
It comes from the claim ledger's `project` function, so a page never repeats evidence paths.
The projector refuses a page that hosts or cites a claim that is not `VALID` (`CLAIM_NOT_VALID`), or whose citing passage needs review (`CITATION_STALE`).
Repair the claim through the [documentation procedure](documentation.md), then regenerate.

## Checks

The Validate Source workflow runs these on every pull request and push to `main`:

```sh
python3 tools/toolchain.py run -- uv run --locked tools/generated.py docs-site
python3 tools/toolchain.py run -- slopsentral-setup
npm run check:site
```

The first proves that `docs/public` is current.
Setup installs the `mint` that the `docs/tooling` lockfile pins.
`check:site` runs `mint validate`, with its strict build, and `mint broken-links --check-anchors --check-redirects` in `docs/public`.
CI runs `check:site` in a network namespace with no outside access, so a check that needs the network fails there.

External links and the published site depend on the network, so they are not main-workflow checks.
The [Documentation site workflow](../.github/workflows/documentation-site.yml) runs `mint broken-links --check-external` and the live comparison weekly and on request:

```sh
gh workflow run documentation-site.yml --repo amichne/slopsentral
python3 tools/toolchain.py run -- slopsentral-site live
```

`live` compares the content of each published page with the projection.
It establishes returned content, not browser layout or the deployed commit.
