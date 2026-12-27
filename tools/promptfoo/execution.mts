import { createHash } from "node:crypto";
import { readFile, readdir, stat } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { Ajv2020 } from "ajv/dist/2020.js";
import type { GradingResult } from "promptfoo";

export const repository = fileURLToPath(new URL("../../", import.meta.url));
export const digest = (bytes: string | Uint8Array) => `sha256:${createHash("sha256").update(bytes).digest("hex")}`;

export interface Benchmark {
  targetName: string;
  runner: { model: string; sandbox: "workspace-write"; approvalPolicy: "never"; extraArgs: [] };
  workspace: { sourcePath: string; setupMode: "git-worktree"; preserve: "never" };
  targetProvisioning: { mode: "workspace-plugin-marketplace" };
  verifiers: { commands: string[]; timeoutSeconds?: Record<string, number> };
  notes: string[];
  setupQuestions: string[];
  scenarios: Scenario[];
}

export interface Scenario {
  id: string;
  title: string;
  purpose: string;
  routingCaseIds: string[];
  expectedPrimitive: { type: string; name: string };
  userInput: string;
  successChecklist: string[];
  verifierCommands?: string[];
  // PLUGIN:SKILL entries the run needs provisioned, and those it must run without.
  requires: string[];
  absent?: string[];
}

export const readOnlyVerifier = "git diff --check";
const defaultVerifierSeconds = 60;

export interface VerifierStep {
  command: string;
  timeoutMs: number;
}

// The scenario's own verifiers replace the benchmark's; loadExecutionCases has
// already confined both the commands and their timeouts to the benchmark.
export function verifierPlan(item: ExecutionCase): VerifierStep[] {
  const { commands, timeoutSeconds = {} } = item.benchmark.verifiers;
  return (item.scenario.verifierCommands ?? commands).map((command) => ({
    command,
    timeoutMs: (timeoutSeconds[command] ?? defaultVerifierSeconds) * 1000,
  }));
}

interface PluginManifest {
  skills: Set<string>;
  deliveryCompanion?: string;
}

async function loadPlugins(directory: URL): Promise<Map<string, PluginManifest>> {
  const plugins = new Map<string, PluginManifest>();
  for (const entry of (await readdir(directory, { withFileTypes: true })).filter((entry) => entry.isDirectory())) {
    const manifest = JSON.parse(await readFile(new URL(`${entry.name}/plugin.json`, directory), "utf8"));
    const companion: unknown = manifest.metadata?.deliveryCompanion;
    plugins.set(manifest.name, {
      skills: new Set((manifest.skills ?? []).map((skill: { name: string }) => skill.name)),
      ...(typeof companion === "string" ? { deliveryCompanion: companion } : {}),
    });
  }
  return plugins;
}

const qualifiedSkill = /^([a-z0-9][a-z0-9-]*):([a-z0-9][a-z0-9-]*)$/u;

// Resolve a scenario's skills against what the harness can provision: the target
// plugin and, only when a required skill needs it, the target's delivery companion.
function provisioning(
  benchmark: Benchmark, scenario: Scenario, plugins: Map<string, PluginManifest>,
): { plugins: string[] } | { errors: string[] } {
  const errors: string[] = [];
  const target = benchmark.targetName;
  const companion = plugins.get(target)?.deliveryCompanion;
  const owner = (entry: string, field: string): string | undefined => {
    const [, plugin = "", skill = ""] = qualifiedSkill.exec(entry) ?? [];
    if (!plugins.get(plugin)?.skills.has(skill)) {
      errors.push(`${scenario.id}: ${field} ${entry} names no skill in the marketplace`);
      return undefined;
    }
    return plugin;
  };
  const provisioned = [target];
  for (const entry of scenario.requires) {
    const plugin = owner(entry, "requires");
    if (plugin === undefined || provisioned.includes(plugin)) continue;
    if (plugin === companion) provisioned.push(plugin);
    else errors.push(`${scenario.id}: requires ${entry} cannot be provisioned with ${target}`);
  }
  for (const entry of scenario.absent ?? []) {
    const plugin = owner(entry, "absent");
    if (plugin !== undefined && provisioned.includes(plugin)) {
      errors.push(`${scenario.id}: absent ${entry} is provisioned with ${provisioned.join(", ")}`);
    }
  }
  const expected = scenario.expectedPrimitive;
  const declared = [...scenario.requires, ...(scenario.absent ?? [])];
  if (expected.type === "SKILL" && !declared.some((entry) => entry.endsWith(`:${expected.name}`))) {
    errors.push(`${scenario.id}: expected skill ${expected.name} must appear in requires or absent`);
  }
  return errors.length > 0 ? { errors } : { plugins: provisioned };
}

// Check the bundles the harness provisioned, laid out as ROOT/PLUGIN/skills/SKILL/SKILL.md,
// before any model starts.
export async function provisioningErrors(item: ExecutionCase, root: string): Promise<string[]> {
  const present = async (plugin: string, skill: string) => {
    try {
      return (await stat(join(root, plugin, "skills", skill, "SKILL.md"))).isFile();
    } catch (error) {
      if (error instanceof Error && "code" in error && error.code === "ENOENT") return false;
      throw error;
    }
  };
  const errors: string[] = [];
  for (const entry of item.scenario.requires) {
    const [plugin = "", skill = ""] = entry.split(":");
    if (!item.plugins.includes(plugin) || !(await present(plugin, skill))) {
      errors.push(`${entry} is not in the provisioned bundles`);
    }
  }
  for (const entry of item.scenario.absent ?? []) {
    const skill = entry.split(":")[1] ?? "";
    for (const plugin of item.plugins) {
      if (await present(plugin, skill)) errors.push(`${entry} must be absent but ${plugin} provides it`);
    }
  }
  return errors;
}

function verifierScopeErrors(benchmark: Benchmark): string[] {
  const commands = new Set(benchmark.verifiers.commands);
  const errors = Object.keys(benchmark.verifiers.timeoutSeconds ?? {})
    .filter((command) => !commands.has(command))
    .map((command) => `timeoutSeconds names ${command} outside verifiers.commands`);
  for (const scenario of benchmark.scenarios) {
    for (const command of scenario.verifierCommands ?? []) {
      if (command !== readOnlyVerifier && !commands.has(command)) {
        errors.push(`${scenario.id}: verifier ${command} is not a benchmark command`);
      }
    }
  }
  return errors;
}

export interface ExecutionCase {
  id: string;
  path: string;
  sha256: string;
  benchmark: Benchmark;
  scenario: Scenario;
  // The target, then its delivery companion when a required skill needs it.
  plugins: string[];
}

export interface Fixture {
  caseId: string;
  repository: string;
  revision: string;
  context: string;
  prepare?: { file: string; sha256: string };
  ampCommands?: string[];
  verifier: { file: string; sha256: string };
}

const ajv = new Ajv2020({ strict: true });
const validateFixtures = ajv.compile<Fixture[]>({
  type: "array",
  $defs: {
    script: {
      type: "object", additionalProperties: false, required: ["file", "sha256"],
      properties: {
        file: { type: "string", pattern: "^/.*\\.(?:mjs|mts|js)$" },
        sha256: { type: "string", pattern: "^sha256:[a-f0-9]{64}$" },
      },
    },
  },
  items: {
    type: "object", additionalProperties: false,
    required: ["caseId", "repository", "revision", "context", "verifier"],
    properties: {
      caseId: { type: "string", minLength: 1 },
      repository: { type: "string", pattern: "^/" },
      revision: { type: "string", pattern: "^[a-f0-9]{40}$" },
      context: { type: "string" },
      prepare: { $ref: "#/$defs/script" },
      ampCommands: {
        type: "array", minItems: 1, uniqueItems: true,
        items: { type: "string", pattern: "^node \\./[a-zA-Z0-9_-]+\\.mjs [a-zA-Z0-9_-]+$" },
      },
      verifier: { $ref: "#/$defs/script" },
    },
  },
});

export async function loadExecutionCases(
  directory: URL = new URL("../../source/evals/promptfoo/execution/", import.meta.url),
  pluginDirectory: URL = new URL("../../source/plugins/", import.meta.url),
): Promise<ExecutionCase[]> {
  const plugins = await loadPlugins(pluginDirectory);
  const schema = JSON.parse(await readFile(new URL("../../source/schemas/evals/plugin-eval-benchmark.schema.json", import.meta.url), "utf8"));
  const validate = new Ajv2020({ strict: true }).compile<Benchmark>(schema);
  const cases: ExecutionCase[] = [];
  for (const name of (await readdir(directory)).filter((name) => name.endsWith(".json")).sort()) {
    const bytes = await readFile(new URL(name, directory), "utf8");
    const benchmark: unknown = JSON.parse(bytes);
    if (!validate(benchmark)) throw new Error(`${name}: ${ajv.errorsText(validate.errors)}`);
    const scopeErrors = verifierScopeErrors(benchmark);
    if (scopeErrors.length > 0) throw new Error(`${name}: ${scopeErrors.join("; ")}`);
    for (const scenario of benchmark.scenarios) {
      const id = `${benchmark.targetName}/${scenario.id}`;
      if (cases.some((item) => item.id === id)) throw new Error(`Duplicate execution case: ${id}`);
      const provisioned = provisioning(benchmark, scenario, plugins);
      if ("errors" in provisioned) throw new Error(`${name}: ${provisioned.errors.join("; ")}`);
      cases.push({
        id, path: `source/evals/promptfoo/execution/${name}`, sha256: digest(bytes), benchmark, scenario,
        plugins: provisioned.plugins,
      });
    }
  }
  return cases;
}

export async function loadFixtures(path: string | undefined, cases: ExecutionCase[]): Promise<Fixture[]> {
  if (path === undefined) return [];
  const input: unknown = JSON.parse(await readFile(path, "utf8"));
  if (!validateFixtures(input)) throw new Error(`Execution fixtures: ${ajv.errorsText(validateFixtures.errors)}`);
  const seen = new Set<string>();
  for (const fixture of input) {
    if (!cases.some((item) => item.id === fixture.caseId) || seen.has(fixture.caseId)) {
      throw new Error(`Unknown or duplicate fixture: ${fixture.caseId}`);
    }
    seen.add(fixture.caseId);
  }
  return input;
}

interface Finding {
  status: "pass" | "fail" | "unassessed";
  evidence: string[];
}

export interface Verification {
  caseId: string;
  traceSha256: string;
  checks: (Finding & { requirement: string })[];
  route: Finding;
  scope: Finding;
}

const findingProperties = {
  status: { enum: ["pass", "fail", "unassessed"] },
  evidence: { type: "array", uniqueItems: true, items: { type: "string", minLength: 1 } },
};
export const validateVerification = ajv.compile<Verification>({
  type: "object", additionalProperties: false,
  required: ["caseId", "traceSha256", "checks", "route", "scope"],
  properties: {
    caseId: { type: "string" }, traceSha256: { type: "string", pattern: "^sha256:[a-f0-9]{64}$" },
    checks: {
      type: "array", items: {
        type: "object", additionalProperties: false, required: ["requirement", "status", "evidence"],
        properties: { requirement: { type: "string" }, ...findingProperties },
      },
    },
    route: { type: "object", additionalProperties: false, required: ["status", "evidence"], properties: findingProperties },
    scope: { type: "object", additionalProperties: false, required: ["status", "evidence"], properties: findingProperties },
  },
});

// Only the host calls this with independently obtained verification, never model output.
export function gradeExecution(item: ExecutionCase, traceSha256: string, completed: boolean, verification: unknown): GradingResult {
  const reject = (reason: string): GradingResult => ({ pass: false, score: 0, reason });
  if (!completed) return reject("EXECUTION_ERROR: no successful terminal turn; partial evidence retained");
  if (!validateVerification(verification)) return reject("UNASSESSED: invalid or missing independent verification");
  if (verification.caseId !== item.id || verification.traceSha256 !== traceSha256) {
    return reject("UNASSESSED: verification belongs to another case or trace");
  }
  const requirements = item.scenario.successChecklist;
  if (verification.checks.length !== requirements.length || requirements.some((requirement) =>
    verification.checks.filter((check) => check.requirement === requirement).length !== 1)) {
    return reject("UNASSESSED: verifier must cover every exact checklist requirement once");
  }
  const findings = [...verification.checks, verification.route, verification.scope];
  if (findings.some((finding) => finding.status === "fail")) return reject("FAIL: independent verifier rejected execution evidence");
  if (findings.some((finding) => finding.status !== "pass" || finding.evidence.length === 0)) {
    return reject("UNASSESSED: checklist, route or scope evidence is incomplete");
  }
  return { pass: true, score: 1, reason: "PASS: completed execution, independent checklist, route and scope evidence" };
}
