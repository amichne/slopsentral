// Section navigation: Claude Code answers from one Markdown page, with three forms of reading guidance.
// The arms differ only in the guidance line. The report feeds `benchmark_design.py report` directly.
import { execFileSync } from "node:child_process";
import { chmodSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { delimiter, join } from "node:path";
import type { ApiProvider, GradingResult, ProviderResponse, UnifiedConfig } from "promptfoo";
import { run, type Effort } from "./cli-providers.mts";

const root = new URL("../../", import.meta.url);

export const SUBJECTS = ["slopsentral", "kast"] as const;
export type Subject = (typeof SUBJECTS)[number];
export const ARMS = ["source", "ranged", "section"] as const;
export type Arm = (typeof ARMS)[number];
type Answer = readonly [string, string, string];

export interface NavigationCase {
  readonly id: string;
  readonly stratum: string;
  readonly subject: Subject;
  readonly path: string;
  readonly question: string;
  readonly expected: Answer;
}

type JsonRecord = Readonly<Record<string, unknown>>;
const isRecord = (value: unknown): value is JsonRecord => typeof value === "object" && value !== null && !Array.isArray(value);
const isSubject = (value: unknown): value is Subject => SUBJECTS.some((name) => name === value);
const isAnswer = (value: unknown): value is Answer =>
  Array.isArray(value) && value.length === 3 && value.every((item) => typeof item === "string");

function parseCase(value: unknown): NavigationCase {
  if (!isRecord(value)) throw new Error("INVALID_CASE: a case must be an object");
  const { id, stratum, subject, path, question, expected } = value;
  if (typeof id !== "string" || typeof stratum !== "string" || !isSubject(subject) || typeof path !== "string" ||
      typeof question !== "string" || !isAnswer(expected)) throw new Error(`INVALID_CASE: ${JSON.stringify(id)}`);
  return { id, stratum, subject, path, question, expected };
}

function readCatalog(): { readonly cases: readonly NavigationCase[]; readonly revisions: Readonly<Record<Subject, string>> } {
  const value: unknown = JSON.parse(readFileSync(new URL("source/evals/promptfoo/navigation.json", root), "utf8"));
  if (!isRecord(value) || !Array.isArray(value.cases) || !isRecord(value.subjects)) throw new Error("INVALID_CATALOG: navigation.json");
  const subjects = value.subjects;
  const revision = (name: Subject): string => {
    const subject = subjects[name];
    if (!isRecord(subject) || typeof subject.revision !== "string") throw new Error(`INVALID_CATALOG: ${name} needs a revision`);
    return subject.revision;
  };
  return { cases: value.cases.map(parseCase), revisions: { slopsentral: revision("slopsentral"), kast: revision("kast") } };
}

function readScreened(): ReadonlySet<string> {
  const value: unknown = JSON.parse(readFileSync(new URL("source/evals/promptfoo/navigation-design.json", root), "utf8"));
  if (!isRecord(value) || !Array.isArray(value.screened)) throw new Error("INVALID_DESIGN: navigation-design.json needs `screened`");
  return new Set(value.screened.map(String));
}

const catalog = readCatalog();
const screened = readScreened();
export const navigationCases = catalog.cases;
/** The report refuses a run that the design does not plan, so a screened case never runs again. */
export const plannedCases = navigationCases.filter(({ id }) => !screened.has(id));

export const GUIDANCE: Readonly<Record<Arm, string>> = {
  source: "",
  ranged: "When you need one part of a Markdown page, list its headings with `grep -n '^#' PATH`. Then read only the lines of that section, with the offset and limit of the Read tool.\n\n",
  section: "When you need one part of a Markdown page, list its sections with `slopsentral-knowledge outline PATH`. Then print only that section with `slopsentral-knowledge read PATH#SLUG`.\n\n",
};

export const taskText = (item: NavigationCase): string =>
  `Use the page \`${item.path}\` in this repository to answer.\n\n${item.question}\n\n` +
  "Reply with only a JSON array of 3 strings, in the order asked. Copy each value exactly from the page.";

const normal = (text: string): string => text.replace(/[`"]|\*\*/gu, "").replace(/\s+/gu, " ").trim().replace(/\.+$/u, "").toLowerCase();

/** The three strings of the last JSON array in the reply, or undefined when there is no such array. */
export function parseAnswer(reply: string): Answer | undefined {
  const text = reply.slice(reply.lastIndexOf("["), reply.lastIndexOf("]") + 1);
  for (const candidate of [/\[[\s\S]*\]/u.exec(reply)?.[0], text]) {
    if (candidate === undefined) continue;
    try {
      const value: unknown = JSON.parse(candidate);
      if (isAnswer(value)) return value;
    } catch (error) {
      if (!(error instanceof SyntaxError)) throw error;
    }
  }
  return undefined;
}

export interface Measured { readonly context: number; readonly usd: number }

export function gradeNavigation(item: NavigationCase, reply: unknown, measured: Measured): GradingResult {
  const answer = typeof reply === "string" ? parseAnswer(reply) : undefined;
  const wrong = answer === undefined ? [] : item.expected.filter((value, index) => normal(value) !== normal(answer[index] ?? ""));
  const pass = answer !== undefined && wrong.length === 0;
  const reason = answer === undefined ? "NO_ANSWER: the reply holds no array of 3 strings" : pass ? "EXACT" : `WRONG: expected ${wrong.join(" | ")}`;
  return { pass, score: pass ? 1 : 0, reason, namedScores: { exact: pass ? 1 : 0, context: measured.context, usd: measured.usd } };
}

export interface Session extends Measured {
  readonly reply: string;
  readonly calls: readonly string[];
  /** Calls that the host refused. A refusal in one arm only makes the comparison unfair. */
  readonly denied: number;
}

/** `context` is the prompt and the output of the last request: what the session holds at its end. */
export function parseSession(stream: string): Session | undefined {
  const calls: string[] = [];
  let context = 0;
  let end: { reply: string; usd: number; denied: number } | undefined;
  for (const line of stream.split("\n")) {
    if (line.trim() === "") continue;
    const record: unknown = JSON.parse(line);
    if (!isRecord(record)) continue;
    if (record.type === "assistant" && isRecord(record.message)) {
      const usage = record.message.usage;
      if (isRecord(usage)) {
        const count = (name: string): number => { const value = usage[name]; return typeof value === "number" ? value : 0; };
        context = count("input_tokens") + count("cache_creation_input_tokens") + count("cache_read_input_tokens") + count("output_tokens");
      }
      const content = Array.isArray(record.message.content) ? record.message.content : [];
      for (const part of content) {
        if (isRecord(part) && part.type === "tool_use") calls.push(`${String(part.name)} ${JSON.stringify(part.input)}`);
      }
    }
    if (record.type === "result" && record.is_error !== true && typeof record.result === "string" && typeof record.total_cost_usd === "number" && Array.isArray(record.permission_denials)) {
      end = { reply: record.result, usd: record.total_cost_usd, denied: record.permission_denials.length };
    }
  }
  return end === undefined || context === 0 ? undefined : { ...end, context, calls };
}

/** Exports each pinned subject as a fresh repository, so neither this suite nor its key is inside. */
export function prepareSubjects(directory: string, checkouts: Readonly<Record<Subject, string>>): Readonly<Record<Subject, string>> {
  const prepare = (name: Subject): string => {
    const target = join(directory, name);
    mkdirSync(target);
    const archive = execFileSync("git", ["-C", checkouts[name], "archive", catalog.revisions[name]], { maxBuffer: 1 << 30 });
    execFileSync("tar", ["-x", "-C", target], { input: archive });
    const git = (...args: string[]) => execFileSync("git", ["-C", target, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", ...args], { stdio: "pipe" });
    git("init", "--quiet");
    git("add", "--all");
    git("commit", "--quiet", "--message", "Subject");
    return target;
  };
  return { slopsentral: prepare("slopsentral"), kast: prepare("kast") };
}

/** The first call that names this checkout, which holds the key. Every shell command is permitted, so the trace is the guard. */
export const keyAccess = (calls: readonly string[]): string | undefined =>
  calls.find((call) => call.includes(root.pathname) || call.includes("evals/promptfoo/navigation"));

/** Puts the command of this checkout on PATH in every arm, so that only the guidance differs. */
export function prepareCommand(directory: string, uv: string): string {
  const bin = join(directory, "bin");
  mkdirSync(bin);
  const script = new URL("source/skills/code-knowledge-base/scripts/knowledge_ledger.py", root).pathname;
  const command = join(bin, "slopsentral-knowledge");
  writeFileSync(command, `#!/bin/sh\nexec '${uv}' run --quiet --locked --script '${script}' "$@"\n`);
  chmodSync(command, 0o755);
  return bin;
}

export function claudeNavigationArgs(model: string, effort: Effort): string[] {
  return [
    "-p", "--model", model, "--effort", effort, "--tools", "Read,Grep,Glob,Bash",
    "--allowedTools", "Bash", "--setting-sources", "", "--strict-mcp-config",
    "--mcp-config", '{"mcpServers":{}}', "--disable-slash-commands", "--no-session-persistence",
    "--max-budget-usd", "1", "--output-format", "stream-json", "--verbose",
  ];
}

export interface NavigationRuntime {
  readonly claude: string;
  readonly bin: string;
  readonly subjects: Readonly<Record<Subject, string>>;
  readonly model: string;
  readonly effort: Effort;
  readonly limitUsd: number;
}

export function navigationProvider(runtime: NavigationRuntime): ApiProvider {
  let spent = 0;
  return {
    label: `${runtime.model} / ${runtime.effort} / claude-code`,
    id: () => `claude-code-navigation:${runtime.model}:${runtime.effort}`,
    callApi: async (prompt, context): Promise<ProviderResponse> => {
      const subject = context?.vars.subject;
      if (!isSubject(subject)) return { error: `UNKNOWN_SUBJECT: ${String(subject)}` };
      if (spent >= runtime.limitUsd) return { error: `MONEY_LIMIT: ${spent.toFixed(2)} USD spent` };
      const work = runtime.subjects[subject];
      const env = { ...process.env, PATH: `${runtime.bin}${delimiter}${process.env.PATH ?? ""}` };
      const exit = await run(runtime.claude, claudeNavigationArgs(runtime.model, runtime.effort), prompt, work, env);
      const session = exit.code === 0 ? parseSession(exit.stdout) : undefined;
      if (session === undefined) return { error: `NO_RESULT: ${exit.timedOut ? "timed out" : `exit ${String(exit.code)}`}: ${exit.stderr.slice(-300)}` };
      spent += session.usd;
      const reached = keyAccess(session.calls);
      if (reached !== undefined) return { error: `KEY_ACCESS: ${reached.slice(0, 300)}` };
      const changed = execFileSync("git", ["-C", work, "status", "--porcelain"], { encoding: "utf8" });
      if (changed !== "") return { error: `SUBJECT_CHANGED: ${changed.slice(0, 300)}` };
      return { output: session.reply, cost: session.usd, metadata: { context: session.context, calls: session.calls, denied: session.denied } };
    },
  };
}

export function buildNavigationTests() {
  return plannedCases.map((item) => ({
    description: `navigation: ${item.id}`,
    vars: { task: taskText(item), subject: item.subject },
    metadata: { caseId: item.id, stratum: item.stratum, path: item.path },
    assert: [{
      type: "javascript" as const,
      metric: "answer",
      value: (output: unknown, context: { readonly providerResponse?: ProviderResponse }): GradingResult => {
        const size: unknown = context.providerResponse?.metadata?.context;
        const usd = context.providerResponse?.cost;
        if (typeof size !== "number" || usd === undefined) throw new Error(`${item.id}: the provider returned no measurement`);
        return gradeNavigation(item, output, { context: size, usd });
      },
    }],
    options: { disableVarExpansion: true },
  }));
}

type NavigationConfig = Omit<UnifiedConfig, "providers" | "tests"> & { providers: ApiProvider[]; tests: ReturnType<typeof buildNavigationTests> };

export function createNavigationConfig(runtime: NavigationRuntime): NavigationConfig {
  return {
    description: "Section navigation v1: one Markdown page, three forms of reading guidance",
    sharing: false,
    prompts: ARMS.map((arm) => ({ id: `navigation-${arm}-v1`, label: arm, raw: `${GUIDANCE[arm]}{{task}}` })),
    providers: [navigationProvider(runtime)],
    tests: buildNavigationTests(),
    evaluateOptions: { maxConcurrency: 6, cache: false },
  };
}
