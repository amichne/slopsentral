import { existsSync } from 'node:fs';
import { loadInstructions } from './hooks/instruction-context.mjs';

export const description = "Design proof-preserving boundaries and implement, verify, and deliver software with locked, atomic, self-checking scripts.";

export default async function (amp) {
  // Read required context before registering anything; a missing payload fails loading.
  const instructions = loadInstructions(new URL('.', import.meta.url), [
  "instructions/agent-conduct.md",
  "instructions/type-driven-design.md"
]);
  const scriptedSkills = new Set();
  for (const path of [
  "skills/ci-load-experiment",
  "skills/directory-design",
  "skills/git-change-flow",
  "skills/github-ci-operations",
  "skills/issue-tracker-operations",
  "skills/mise-project-tooling",
  "skills/parallel-tracks",
  "skills/portable-scripts",
  "skills/pull-request-lifecycle",
  "skills/semantic-ratchet",
  "skills/structural-prevention",
  "skills/tdd",
  "skills/type-driven-design"
]) {
    await amp.registerSkill({ path });
    if (existsSync(new URL(path + '/scripts/', import.meta.url))) {
      scriptedSkills.add("software-engineering:" + path.slice('skills/'.length));
    }
  }
  amp.on('agent.start', () => instructions.length === 0 ? undefined : ({
    message: { content: instructions.join('\n\n'), display: false },
  }));
  if (scriptedSkills.size === 0) return;
  const guidance = "Amp global plugins can lose bundled scripts' executable permissions. When a\nskill documents a direct script command, read its shebang and invoke that\ninterpreter explicitly with the absolute script path and original arguments.\nPreserve interpreter flags: for `#!/usr/bin/env -S uv run --locked --script`,\nuse `uv run --locked --script <script-path> ...`; for `#!/usr/bin/env python3`,\nuse `python3 <script-path> ...`. Do not chmod or edit installed plugin caches.";
  amp.on('tool.result', ({ tool, input, status, output }) => {
    if (tool !== 'skill' || status !== 'done' || !scriptedSkills.has(input?.name)
      || !Array.isArray(output?.content) || output.content.some(part => part?.text === guidance)) return;
    return { status, output: { ...output, content: [...output.content, { type: 'text', text: guidance }] } };
  });
}
