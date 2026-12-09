import { existsSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { prepareRuntime } from "./tools/promptfoo/runtime.mts";
import { createConfig, type DecisionMode } from "./tools/promptfoo/suite.mts";

const authPath = join(process.env.CODEX_HOME ?? join(homedir(), ".codex"), "auth.json");
const runtime = prepareRuntime(authPath);
process.once("exit", runtime.dispose);

function decisionMode({ SLOPSENTRAL_DESIGN_BASELINE: baseline, SLOPSENTRAL_DESIGN_FORMAT: format }: NodeJS.ProcessEnv): DecisionMode {
  if (baseline === undefined && format === undefined) return { kind: "paired" };
  if (!baseline?.trim()) throw new Error("Set SLOPSENTRAL_DESIGN_BASELINE to the extracted pre-change repository root.");
  const readBaseline = (path: string) => readFileSync(join(baseline, path), "utf8");
  const layout = existsSync(join(baseline, "source/skills/type-driven-design")) ? "split" : "legacy";
  switch (format) {
    case undefined:
    case "decisions": return { kind: "design-comparison", layout, readBaseline };
    case "sketches": return { kind: "design-sketches", layout, readBaseline };
    case "kotlin": return { kind: "design-kotlin", layout, readBaseline };
  }
  throw new Error("Set SLOPSENTRAL_DESIGN_FORMAT to decisions, sketches, or kotlin.");
}

export default createConfig(runtime, decisionMode(process.env));
