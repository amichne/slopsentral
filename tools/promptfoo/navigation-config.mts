import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { resolveExecutable } from "./cli-providers.mts";
import { createNavigationConfig, prepareCommand, prepareSubjects } from "./navigation-suite.mts";

function tool(name: string): string {
  const found = resolveExecutable(name, process.env.PATH ?? "");
  if (found === undefined) throw new Error(`MISSING_TOOL: section navigation needs \`${name}\` on PATH`);
  return found;
}

const kast = process.env.SLOPSENTRAL_NAVIGATION_KAST;
if (kast === undefined || kast === "") throw new Error("MISSING_ENV: set SLOPSENTRAL_NAVIGATION_KAST to a checkout of amichne/kast that holds the pinned revision");

const directory = mkdtempSync(join(tmpdir(), "slopsentral-navigation-"));
process.once("exit", () => { rmSync(directory, { recursive: true, force: true }); });

export default createNavigationConfig({
  claude: tool("claude"),
  bin: prepareCommand(directory, tool("uv")),
  subjects: prepareSubjects(directory, { slopsentral: fileURLToPath(new URL("../../", import.meta.url)), kast }),
  model: "claude-sonnet-5-6",
  effort: "medium",
  limitUsd: 25,
});
