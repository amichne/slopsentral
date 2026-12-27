import { existsSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { prepareRuntime } from "./tools/promptfoo/runtime.mts";
import type { TestCase } from "promptfoo";
import { createConfig, decisionPlans } from "./tools/promptfoo/suite.mts";

const authPath = join(process.env.CODEX_HOME ?? join(homedir(), ".codex"), "auth.json");
const runtime = prepareRuntime(authPath);
process.once("exit", runtime.dispose);

function decisionPlan({ SLOPSENTRAL_DESIGN_BASELINE: baseline, SLOPSENTRAL_DESIGN_FORMAT: format }: NodeJS.ProcessEnv) {
  if (baseline === undefined && format === undefined) return decisionPlans.paired();
  if (!baseline?.trim()) throw new Error("Set SLOPSENTRAL_DESIGN_BASELINE to the extracted pre-change repository root.");
  const previous = {
    layout: existsSync(join(baseline, "source/skills/type-driven-design")) ? "split" : "legacy",
    readBaseline: (path: string) => readFileSync(join(baseline, path), "utf8"),
  } as const;
  switch (format) {
    case undefined:
    case "decisions": return decisionPlans["design-comparison"](previous);
    case "sketches": return decisionPlans["design-sketches"](previous);
    case "kotlin": return decisionPlans["design-kotlin"](previous);
  }
  throw new Error("Set SLOPSENTRAL_DESIGN_FORMAT to decisions, sketches, or kotlin.");
}

export default createConfig<TestCase>(runtime, decisionPlan(process.env));
