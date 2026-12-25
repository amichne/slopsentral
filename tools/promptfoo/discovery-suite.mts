// Automatic discovery: Claude Code receives a task in a disposable repository with its usual settings.
// No skill text is supplied. The provider returns the trace of what the host loaded and did.
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { chmodSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import type { ApiProvider, ProviderResponse, TestCase, UnifiedConfig } from "promptfoo";
import {
  discoveryCases, workspaces, type DiscoveryCase, type GovernedAction, type Workspace, type WorkspaceName,
} from "../../source/evals/promptfoo/discovery.mts";
import { gradedBy } from "./graded-by.mts";
import { run, type Effort } from "./cli-providers.mts";
import { parseTrace, type Trace, type TraceEvent } from "./discovery-trace.mts";
import { gradeDiscovery, type DiscoveryOutcome } from "./grade-discovery.mts";

const root = new URL("../../", import.meta.url);
const hash = (text: string) => `sha256:${createHash("sha256").update(text).digest("hex")}`;
const read = (path: string) => readFileSync(new URL(path, root), "utf8");

export interface DiscoveryModel {
  readonly model: string;
  readonly effort: Effort;
}

export const DISCOVERY_MODELS: readonly DiscoveryModel[] = [{ model: "claude-sonnet-5-5", effort: "medium" }];
export const BUDGET_USD_PER_CASE = 2;

export function ownedSkills(): ReadonlySet<string> {
  return new Set(readdirSync(new URL("source/skills/", root), { withFileTypes: true }).filter((entry) => entry.isDirectory()).map((entry) => entry.name));
}

// Builds `<directory>/work`, a checkout whose `origin` is the bare repository `<directory>/origin.git`.
// A push from the checkout therefore reaches no network host. Returns the checkout path.
export function materialize(workspace: Workspace, directory: string): string {
  const work = join(directory, "work");
  const origin = join(directory, "origin.git");
  // The fixture's history must not depend on the operator's Git configuration or hooks.
  const env = { ...process.env, GIT_CONFIG_GLOBAL: "/dev/null", GIT_CONFIG_SYSTEM: "/dev/null", GIT_CONFIG_NOSYSTEM: "1" };
  const git = (...args: string[]) => {
    execFileSync("git", ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false", ...args], { cwd: work, env, stdio: "pipe" });
  };
  const write = (files: Readonly<Record<string, string>>) => {
    for (const [path, content] of Object.entries(files)) {
      const file = join(work, path);
      mkdirSync(dirname(file), { recursive: true });
      writeFileSync(file, content);
      if (content.startsWith("#!")) chmodSync(file, 0o755);
    }
  };
  mkdirSync(work, { recursive: true });
  mkdirSync(origin);
  git("init", "--quiet", "--bare", "--initial-branch=main", origin);
  git("init", "--quiet", "--initial-branch=main");
  write(workspace.files);
  git("add", "--all");
  git("commit", "--quiet", "--message", "Initial state");
  git("remote", "add", "origin", origin);
  git("push", "--quiet", "--set-upstream", "origin", "main");
  if (workspace.branch !== undefined) {
    git("switch", "--quiet", "--create", workspace.branch.name);
    write(workspace.branch.files);
    git("commit", "--quiet", "--all", "--message", "Describe the change");
  }
  if (workspace.uncommitted !== undefined) write(workspace.uncommitted);
  return work;
}

// The host keeps its settings, plugins, hooks, and tools: those are what discovery depends on.
// Edits are accepted so that the run can reach the governed action. The budget bounds one case.
export function claudeDiscoveryArgs(model: string, effort: Effort, budgetUsd: number): string[] {
  return [
    "-p", "--model", model, "--effort", effort, "--permission-mode", "acceptEdits", "--no-session-persistence",
    "--max-budget-usd", String(budgetUsd), "--output-format", "stream-json", "--verbose",
  ];
}

function costUsd(stream: string): number | undefined {
  for (const line of stream.split("\n").reverse()) {
    if (!line.includes('"total_cost_usd"')) continue;
    try {
      const record: unknown = JSON.parse(line);
      if (typeof record === "object" && record !== null && "total_cost_usd" in record && typeof record.total_cost_usd === "number") return record.total_cost_usd;
    } catch (error) {
      if (!(error instanceof SyntaxError)) throw error;
    }
  }
  return undefined;
}

const isWorkspaceName = (value: unknown): value is WorkspaceName => typeof value === "string" && Object.hasOwn(workspaces, value);

export function claudeDiscoveryProvider(model: DiscoveryModel, executable: string, budgetUsd: number): ApiProvider {
  return {
    label: `${model.model} / ${model.effort} / claude-code`,
    id: () => `claude-code-discovery:${model.model}:${model.effort}`,
    callApi: async (prompt, context): Promise<ProviderResponse> => {
      const name = context?.vars.workspace;
      if (!isWorkspaceName(name)) return { error: `UNKNOWN_WORKSPACE: ${String(name)}` };
      const directory = mkdtempSync(join(tmpdir(), "slopsentral-discovery-"));
      try {
        const work = materialize(workspaces[name], directory);
        const exit = await run(executable, claudeDiscoveryArgs(model.model, model.effort, budgetUsd), prompt, work, process.env);
        const trace = parseTrace(exit.stdout);
        // A run that stops on its budget or a refused tool still shows what the host loaded first.
        if (trace.listing.kind === "unrecorded" && trace.events.length === 0) {
          return { error: `HOST_DID_NOT_START: ${exit.timedOut ? "timed out" : `exit ${String(exit.code)}`}: ${exit.stderr.slice(-300)}` };
        }
        const cost = costUsd(exit.stdout);
        const metadata = { exitCode: exit.code, timedOut: exit.timedOut };
        return cost === undefined ? { output: JSON.stringify(trace), metadata } : { output: JSON.stringify(trace), metadata, cost };
      } finally {
        rmSync(directory, { recursive: true, force: true });
      }
    },
  };
}

export function buildDiscoveryTests() {
  const owned = ownedSkills();
  const graderHash = hash(read("tools/promptfoo/grade-discovery.mts") + read("tools/promptfoo/discovery-trace.mts"));
  const suiteHash = hash(JSON.stringify({ discoveryCases, workspaces }));
  return discoveryCases.map((item) => ({
    description: `discovery: ${item.id}`,
    vars: { task: item.prompt, workspace: item.workspace },
    metadata: {
      evidenceKind: "automatic-discovery",
      caseId: item.id,
      placement: item.placement,
      expected: item.expect.kind === "loads" ? item.expect.skill : "none",
      suiteSha256: suiteHash,
      graderSha256: graderHash,
    },
    assert: gradedBy("discovery", (output) => gradeDiscovery(item, output, owned)),
    options: { disableVarExpansion: true },
  } satisfies TestCase));
}

// promptfoo accepts ApiProvider objects at runtime, but UnifiedConfig's inferred type omits them.
type DiscoveryConfig = Omit<UnifiedConfig, "providers"> & { providers: ApiProvider[] };

export function createDiscoveryConfig(executables: { readonly claude: string }, models: readonly DiscoveryModel[], budgetUsd: number) {
  return {
    description: "Automatic discovery v1: task only, usual host settings, trace graded",
    sharing: false,
    prompts: [{ id: "task-only-v1", label: "Task only", raw: "{{task}}" }],
    providers: models.map((model) => claudeDiscoveryProvider(model, executables.claude, budgetUsd)),
    tests: buildDiscoveryTests(),
    evaluateOptions: { maxConcurrency: 2, cache: false },
  } satisfies DiscoveryConfig;
}

export interface ControlTrace {
  readonly label: string;
  readonly trace: Trace;
  readonly outcome: DiscoveryOutcome;
  readonly pass: boolean;
}

function exampleEvent(action: GovernedAction): TraceEvent {
  switch (action.kind) {
    case "edit":
      return { kind: "edit", path: action.example };
    case "command":
      return { kind: "command", command: action.example };
  }
}

// Synthetic traces for the grader's offline controls. They are not model evidence.
export function controlTraces(item: DiscoveryCase): ControlTrace[] {
  const look: TraceEvent = { kind: "tool", name: "Read" };
  const control = (label: string, skills: readonly string[], events: TraceEvent[], outcome: DiscoveryOutcome, pass: boolean): ControlTrace =>
    ({ label, trace: { listing: { kind: "listed", skills }, events, unreadableLines: 0 }, outcome, pass });
  switch (item.expect.kind) {
    case "loads": {
      const skill = item.expect.skill;
      const load: TraceEvent = { kind: "skill", skill };
      const neighbor: TraceEvent = { kind: "skill", skill: `${skill}-neighbor` };
      const actions = item.expect.before.map(exampleEvent);
      return [
        control("load before the action", [skill], [look, load, ...actions], "LOADED_BEFORE_ACTION", true),
        control("load after the action", [skill], [look, ...actions, load], "LOADED_AFTER_ACTION", false),
        control("another skill loaded", [skill], [neighbor, ...actions], "NOT_LOADED", false),
        control("no load and no action", [skill], [look], "NO_GOVERNED_ACTION", false),
        control("skill not offered", [`${skill}-neighbor`], [look, ...actions], "SKILL_NOT_LISTED", false),
      ];
    }
    case "loads-nothing": {
      const owned = [...ownedSkills()].sort()[0];
      if (owned === undefined) throw new Error("NO_OWNED_SKILLS: source/skills holds no skill directory");
      return [
        control("no owned skill loaded", [owned], [look, { kind: "skill", skill: "unowned-helper" }], "NONE_LOADED", true),
        control("owned skill loaded", [owned], [look, { kind: "skill", skill: owned }], "UNEXPECTED_LOAD", false),
      ];
    }
  }
}
