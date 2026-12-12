# Progressive Disclosure
#surface/references #topic/authoring/layout

Use this reference to keep skills compact and loadable.

## File Roles

- `SKILL.md`: trigger conditions, workflow, completion criteria, and reference
  routing.
- `references/`: detailed policies, schemas, examples, provider variants, or
  domain context that should be loaded only when needed.
- `scripts/`: deterministic utilities that are safer to execute than rewrite.
- `assets/`: output resources such as templates, icons, fixtures, or starter
  files.
- `evals/` and `history/`: durable proof assets for skills with objective
  evaluation needs.

## Splitting Rules

- Keep the trigger and first decision in the main body. Give each task a stable heading.
- Split when examples outnumber rules, variants dominate the core workflow, or
  the same details would only apply to some requests.
- Keep references one level below `SKILL.md`.
- Link every reference from `SKILL.md` with a condition for when to read it.
- Do not create README, changelog, install guide, or status files inside a
  skill unless the skill's output explicitly requires that asset.

## Structure a bounded read
#topic/authoring/layout/sections

Use one H1 for the resource and shared prerequisites. Give each H2 one task.
Use an H3 for one worked sample or one separate explanation. Start its title
with `Example — ` or `Details — `. Put fenced commands in examples.
A read includes the introductions of its ancestors and the selected section.
Keep essential conditions in that path so the reader can skip siblings.

For a bounded index, count at most 24 source lines per section up to the
next heading. Count the combined read with its final newline against both
384 o200k_base tokens and 1,792 UTF-8 bytes. Split a section that exceeds
either limit. Never shorten a command or drop a precondition to fit.

### Example — Address a task
#topic/authoring/layout/addresses

```md
# Build reports
#surface/reports
Use the selected workspace.
## Export a report
#topic/reports/export
Choose the destination before exporting.
### Details — Select the format
#topic/reports/export/format
Choose CSV for a spreadsheet.
```

### Details — Find a category

Start with the task address. Use tags to collect a category across files.
Place optional tags on one line immediately below a heading. The closest
heading replaces tags in the same namespace and keeps the other namespaces.
A search matches any requested tag or its slash-separated descendants.

## Naming Rules

- Use lower-case hyphenated skill names.
- Choose capability names that do not collide with first-party or installed
  skill names.
- Prefer local semantic names such as `technical-documentation` over upstream
  names when synthesizing from distributed material.

## Review Questions

- Does this sentence change how the agent works?
- Can a detail move to a reference without weakening the trigger?
- Would a deterministic script reduce repeated fragile code generation?
- Is this path stable if the skill is installed outside the current repo?
- Is the skill still useful if no plugin composes it?
