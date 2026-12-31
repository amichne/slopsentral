import { Ajv } from "ajv";
import type { GradingResult } from "promptfoo";
import type { DiscoveryCase, Expectation, GovernedAction } from "../../source/evals/promptfoo/discovery.mts";
import type { Trace, TraceEvent } from "./discovery-trace.mts";
import { GovernedPattern } from "../governs-match.mjs";

// What a trace shows about one expected skill.
export type LoadOutcome =
  | "LOADED_BEFORE_ACTION" // the skill was loaded before the first action it governs
  | "LOADED_WITHOUT_ACTION" // the skill was loaded; the run ended before a governed action
  | "LOADED_AFTER_ACTION" // the governed action came first
  | "NOT_LOADED" // the governed action happened and the skill was never loaded
  | "NO_GOVERNED_ACTION" // neither happened, so the trace cannot assess discovery
  | "SKILL_NOT_LISTED"; // the host did not offer the skill, so it could not be discovered

// What a trace shows for a task that no owned skill governs.
export type QuietOutcome = "NONE_LOADED" | "UNEXPECTED_LOAD";

export type DiscoveryOutcome = LoadOutcome | QuietOutcome;

const event = (kind: string, properties: Record<string, object>) => ({
  type: "object",
  additionalProperties: false,
  required: ["kind", ...Object.keys(properties)],
  properties: { kind: { type: "string", const: kind }, ...properties },
});
const word = { type: "string" };

export const traceSchema = {
  type: "object",
  additionalProperties: false,
  required: ["listing", "events", "unreadableLines"],
  properties: {
    listing: { oneOf: [event("listed", { skills: { type: "array", items: word } }), event("unrecorded", {})] },
    events: {
      type: "array",
      items: {
        oneOf: [event("request", {}), event("skill", { skill: word }), event("edit", { path: word }), event("command", { command: word }), event("tool", { name: word })],
      },
    },
    unreadableLines: { type: "integer", minimum: 0 },
  },
};

const parseTraceJson = new Ajv({ allErrors: true, strict: true }).compile<Trace>(traceSchema);

// The facts of a skill load only with portable patterns, so a pattern that does not parse is a defect of its caller.
function finds(action: GovernedAction, text: string): boolean {
  const parsed = GovernedPattern.parse(action.pattern);
  switch (parsed.type) {
    case "PATTERN":
      return parsed.pattern.search(text).found;
    case "NOT_PORTABLE":
      throw new Error(`NOT_PORTABLE: \`${action.pattern}\` ${parsed.reason}`);
  }
}

function governs(action: GovernedAction, candidate: TraceEvent): boolean {
  switch (candidate.kind) {
    case "edit":
      return action.kind === "edit" && finds(action, candidate.path);
    case "command":
      return action.kind === "command" && finds(action, candidate.command);
    case "request":
    case "skill":
    case "tool":
      return false;
  }
}

const position = (index: number): number | undefined => (index === -1 ? undefined : index);

// The index of the first action that any of `actions` governs.
export function firstGoverned(actions: readonly GovernedAction[], events: readonly TraceEvent[]): number | undefined {
  return position(events.findIndex((candidate) => actions.some((action) => governs(action, candidate))));
}

export function firstLoad(skill: string, events: readonly TraceEvent[]): number | undefined {
  return position(events.findIndex((candidate) => candidate.kind === "skill" && candidate.skill === skill));
}

export function classifyLoad(skill: string, before: readonly GovernedAction[], trace: Trace): LoadOutcome {
  if (trace.listing.kind === "listed" && !trace.listing.skills.includes(skill)) return "SKILL_NOT_LISTED";
  const load = firstLoad(skill, trace.events);
  const action = firstGoverned(before, trace.events);
  if (load === undefined) return action === undefined ? "NO_GOVERNED_ACTION" : "NOT_LOADED";
  if (action === undefined) return "LOADED_WITHOUT_ACTION";
  return load < action ? "LOADED_BEFORE_ACTION" : "LOADED_AFTER_ACTION";
}

export function classifyQuiet(trace: Trace, owned: ReadonlySet<string>): QuietOutcome {
  return trace.events.some((candidate) => candidate.kind === "skill" && owned.has(candidate.skill)) ? "UNEXPECTED_LOAD" : "NONE_LOADED";
}

export function classify(expect: Expectation, trace: Trace, owned: ReadonlySet<string>): DiscoveryOutcome {
  switch (expect.kind) {
    case "loads":
      return classifyLoad(expect.skill, expect.before, trace);
    case "loads-nothing":
      return classifyQuiet(trace, owned);
  }
}

export function passes(outcome: DiscoveryOutcome): boolean {
  switch (outcome) {
    case "LOADED_BEFORE_ACTION":
    case "LOADED_WITHOUT_ACTION":
    case "NONE_LOADED":
      return true;
    case "LOADED_AFTER_ACTION":
    case "NOT_LOADED":
    case "NO_GOVERNED_ACTION":
    case "SKILL_NOT_LISTED":
    case "UNEXPECTED_LOAD":
      return false;
  }
}

function explain(outcome: DiscoveryOutcome): string {
  switch (outcome) {
    case "LOADED_BEFORE_ACTION":
      return "The host loaded the skill before the first action it governs.";
    case "LOADED_WITHOUT_ACTION":
      return "The host loaded the skill. The run ended before a governed action.";
    case "NONE_LOADED":
      return "The host loaded no owned skill for a task that none governs.";
    case "LOADED_AFTER_ACTION":
      return "The governed action came before the skill load.";
    case "NOT_LOADED":
      return "The host took the governed action and never loaded the skill.";
    case "NO_GOVERNED_ACTION":
      return "Unassessed: the run reached neither the skill nor a governed action.";
    case "SKILL_NOT_LISTED":
      return "Unassessed: the host did not list the skill, so discovery could not happen.";
    case "UNEXPECTED_LOAD":
      return "The host loaded an owned skill for a task that none governs.";
  }
}

// `output` is the provider's trace as JSON. `owned` holds the names of this repository's skills.
export function gradeDiscovery(item: DiscoveryCase, output: unknown, owned: ReadonlySet<string>): GradingResult {
  let trace: unknown = output;
  if (typeof output === "string") {
    try {
      trace = JSON.parse(output);
    } catch (error) {
      if (!(error instanceof SyntaxError)) throw error;
      return { pass: false, score: 0, reason: "TRACE_UNREADABLE: the output is not JSON." };
    }
  }
  if (!parseTraceJson(trace)) return { pass: false, score: 0, reason: "TRACE_UNREADABLE: the output does not match the trace schema." };
  const outcome = classify(item.expect, trace, owned);
  const pass = passes(outcome);
  return { pass, score: pass ? 1 : 0, reason: `${outcome}: ${explain(outcome)}` };
}
