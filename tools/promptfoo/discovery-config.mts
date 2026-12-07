import { resolveExecutable, type Effort } from "./cli-providers.mts";
import { BUDGET_USD_PER_CASE, DISCOVERY_MODELS, createDiscoveryConfig, type DiscoveryModel } from "./discovery-suite.mts";

const claude = resolveExecutable("claude", process.env.PATH ?? "");
if (claude === undefined) throw new Error("MISSING_TOOL: automatic discovery needs the Claude Code CLI (`claude`) on PATH");

const EFFORTS: readonly Effort[] = ["low", "medium", "high"];

// SLOPSENTRAL_DISCOVERY_MODEL=<model>[:<effort>] replaces the default model, to match the one in daily use.
function selectedModels(value: string | undefined): readonly DiscoveryModel[] {
  if (value === undefined || value === "") return DISCOVERY_MODELS;
  const [model, requested = "medium"] = value.split(":");
  const effort = EFFORTS.find((candidate) => candidate === requested);
  if (model === undefined || model === "" || effort === undefined) {
    throw new Error(`INVALID_ENV: SLOPSENTRAL_DISCOVERY_MODEL must be <model>[:${EFFORTS.join("|")}]; got ${value}`);
  }
  return [{ model, effort }];
}

export default createDiscoveryConfig({ claude }, selectedModels(process.env.SLOPSENTRAL_DISCOVERY_MODEL), BUDGET_USD_PER_CASE);
