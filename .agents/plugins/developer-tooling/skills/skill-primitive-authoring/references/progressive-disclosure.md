# Progressive Disclosure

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

Use one H1 for the resource and shared prerequisites. Give each H2 one task.
Use an H3 for one worked sample or one separate explanation. Start its title
with `Example — ` or `Details — `. Put fenced commands in examples.
A section read gives the introductions of the parent headings and the selected
section. Keep essential conditions in that path so the reader can skip siblings.

Keep such a read below about 1,792 bytes. Split a larger section into tasks.
Never shorten a command or drop a precondition to fit.

### Example — Address a task

```md
# Build reports
Use the selected workspace.
## Export a report
Choose the destination before exporting.
### Details — Select the format
Choose CSV for a spreadsheet.
```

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
