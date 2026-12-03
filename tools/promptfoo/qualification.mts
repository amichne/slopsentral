// Pinned Codex CLI contracts. A plugin listing establishes installation only.
export function checkInstallation(value: unknown, plugin: string, version: string) {
  if (!value || typeof value !== "object" || !("installed" in value) || !Array.isArray(value.installed)) {
    throw new Error("Invalid Codex plugin inventory");
  }
  const matches = value.installed.filter(row => row?.name === plugin && row.marketplaceName === "slopsentral");
  if (matches.length !== 1 || matches[0].installed !== true || matches[0].enabled !== true || matches[0].version !== version) {
    throw new Error(`Expected one enabled ${plugin}@slopsentral installation at ${version}`);
  }
}

export function checkSkillDiscovery(value: unknown, plugin: string, skill: string, root: string) {
  if (!Array.isArray(value)) throw new Error("Invalid Codex prompt input");
  const name = `${plugin}:${skill}`;
  const matches: string[] = [];
  for (const message of value) {
    if (message?.type !== "message" || message.role !== "developer" || !Array.isArray(message.content)) continue;
    for (const block of message.content) {
      if (block?.type !== "input_text" || typeof block.text !== "string" || !block.text.startsWith("<skills_instructions>\n")) continue;
      const [roots, entries] = block.text.split("\n### Available skills\n");
      if (!entries) continue;
      for (const line of entries.split("\n")) {
        if (!line.startsWith(`- ${name}: `)) continue;
        const alias = line.match(/\(file: (r\d+)\//u)?.[1];
        if (!alias || !roots.split("\n").includes("- `" + alias + "` = `" + root + "`") ||
            !line.endsWith(`(file: ${alias}/${skill}/SKILL.md)`)) {
          throw new Error(`Unexpected discovery path for ${name}`);
        }
        matches.push(line);
      }
    }
  }
  if (matches.length !== 1) throw new Error(`Expected one visible skill entry for ${name}, found ${matches.length}`);
  return matches[0];
}
