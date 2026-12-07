// Field replay: grades stored Claude Code sessions with the discovery grader. No model runs.
// It prints counts only. Session content never leaves the transcripts.
//
//   node tools/promptfoo/discovery-field.mts <transcripts-directory>
//
// The directory holds one folder per project, each with one `<session>.jsonl` file per session.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { situations } from "../../source/evals/promptfoo/discovery.mts";
import { parseTrace, type Trace, type TraceEvent } from "./discovery-trace.mts";
import { classifyLoad, firstGoverned, type LoadOutcome } from "./grade-discovery.mts";

// One count per session in which the skill's governed action occurred.
export type FieldOutcome = "LOADED_BEFORE_ACTION" | "LOADED_AFTER_ACTION" | "NOT_LOADED" | "LISTING_UNRECORDED" | "SKILL_NOT_LISTED";
export type FieldCounts = Record<FieldOutcome, number>;

export interface Spread {
  readonly count: number;
  readonly median: number | null;
}

export interface FieldSummary {
  readonly sessions: number;
  readonly sessionsWithListing: number;
  readonly unreadableLines: number;
  readonly skills: Readonly<Record<string, FieldCounts>>;
  // Tool calls made since the person's last message, at each owned-skill load and at each first governed action.
  readonly depth: { readonly loads: Spread; readonly firstGovernedActions: Spread };
}

const emptyCounts = (): FieldCounts => ({ LOADED_BEFORE_ACTION: 0, LOADED_AFTER_ACTION: 0, NOT_LOADED: 0, LISTING_UNRECORDED: 0, SKILL_NOT_LISTED: 0 });

// A session is a situation for a skill only when the governed action occurred.
function situationOutcome(outcome: LoadOutcome): FieldOutcome | undefined {
  switch (outcome) {
    case "LOADED_BEFORE_ACTION":
    case "LOADED_AFTER_ACTION":
    case "NOT_LOADED":
    case "SKILL_NOT_LISTED":
      return outcome;
    case "LOADED_WITHOUT_ACTION":
    case "NO_GOVERNED_ACTION":
      return undefined;
  }
}

function countsAsToolCall(event: TraceEvent): boolean {
  switch (event.kind) {
    case "skill":
    case "edit":
    case "command":
    case "tool":
      return true;
    case "request":
      return false;
  }
}

function depthAt(events: readonly TraceEvent[], index: number): number {
  let depth = 0;
  for (let cursor = index - 1; cursor >= 0; cursor -= 1) {
    const event = events[cursor];
    if (event === undefined || event.kind === "request") break;
    if (countsAsToolCall(event)) depth += 1;
  }
  return depth;
}

function spread(values: readonly number[]): Spread {
  const sorted = [...values].sort((left, right) => left - right);
  const upper = sorted[Math.floor(sorted.length / 2)];
  const lower = sorted[Math.floor((sorted.length - 1) / 2)];
  return { count: sorted.length, median: upper === undefined || lower === undefined ? null : (upper + lower) / 2 };
}

export function summarizeField(traces: readonly Trace[]): FieldSummary {
  const skills: Record<string, FieldCounts> = Object.fromEntries(Object.keys(situations).map((skill) => [skill, emptyCounts()]));
  const loadDepths: number[] = [];
  const actionDepths: number[] = [];
  for (const trace of traces) {
    trace.events.forEach((event, index) => {
      if (event.kind === "skill" && Object.hasOwn(situations, event.skill)) loadDepths.push(depthAt(trace.events, index));
    });
    for (const [skill, governed] of Object.entries(situations)) {
      const action = firstGoverned(governed, trace.events);
      const counts = skills[skill];
      if (action === undefined || counts === undefined) continue;
      actionDepths.push(depthAt(trace.events, action));
      const outcome: FieldOutcome | undefined = trace.listing.kind === "unrecorded" ? "LISTING_UNRECORDED" : situationOutcome(classifyLoad(skill, governed, trace));
      if (outcome !== undefined) counts[outcome] += 1;
    }
  }
  return {
    sessions: traces.length,
    sessionsWithListing: traces.filter((trace) => trace.listing.kind === "listed").length,
    unreadableLines: traces.reduce((total, trace) => total + trace.unreadableLines, 0),
    skills,
    depth: { loads: spread(loadDepths), firstGovernedActions: spread(actionDepths) },
  };
}

export function readSessions(directory: string): Trace[] {
  return readdirSync(directory, { withFileTypes: true })
    .filter((project) => project.isDirectory())
    .flatMap((project) => readdirSync(join(directory, project.name), { withFileTypes: true })
      .filter((entry) => entry.isFile() && entry.name.endsWith(".jsonl"))
      .map((entry) => parseTrace(readFileSync(join(directory, project.name, entry.name), "utf8"))));
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const directory = process.argv[2] ?? process.env.SLOPSENTRAL_CLAUDE_TRANSCRIPTS;
  if (directory === undefined || directory === "") {
    console.error("MISSING_ARGUMENT: pass the Claude Code transcripts directory, or set SLOPSENTRAL_CLAUDE_TRANSCRIPTS");
    process.exit(2);
  }
  console.log(JSON.stringify(summarizeField(readSessions(directory)), null, 2));
}
