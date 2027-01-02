# Provenance

Imported 2026-12-24 from pstack in `cursor/plugins` at revision `3f7f415a493a0d5d42c8a178469f0146e8e7f6a1`:

- [technical-writing](https://github.com/cursor/plugins/blob/3f7f415a493a0d5d42c8a178469f0146e8e7f6a1/pstack/skills/technical-writing/SKILL.md) is `SKILL.md`.
- [unslop](https://github.com/cursor/plugins/blob/3f7f415a493a0d5d42c8a178469f0146e8e7f6a1/pstack/skills/unslop/SKILL.md), its only dependency, is `references/unslop.md`.

Local changes:

- `skill.json` states the limit of the upstream `disable-model-invocation` key: only a user can start the skill. Each
  host gets the limit in its own form, and the "Explicit-only" description names it for the reader.
- `unslop` is a bundled reference instead of a separate skill. Its rule numbers are unchanged.
- Snippets follow the repository's indentation. Upstream requires tabs.
- Words that the text tells writers to avoid are in code spans, so the prose policy does not flag them.

## Comparison with controlled-technical-writing

Measured 2026-12-24. Neither comparison supports replacing `controlled-technical-writing`.

The revision eval ran gpt-6.1-sol, gpt-6.1-terra, and claude-sonnet-5-5 at low effort, with two repetitions.
`controlled-technical-writing` passed 45 of 48 revisions, this skill passed 44, and no skill passed 41.
That eval checks facts and unsupported claims, not structure or readability.

In a blind drafting test, claude-sonnet-5-6 wrote four documents twice with each skill.
claude-opus-5-6 judged each pair in both orders. Each skill won 8 of 16 judgments.
This skill won the how-to guide and the pull request description.
`controlled-technical-writing` won the explanation page and the README rewrite.
In both explanation drafts, this skill added an opinion that the supplied facts did not state.
Four tasks and one judge are too few to rank the skills.

## License

```text
MIT License

Copyright (c) 2026 Lauren Tan

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
