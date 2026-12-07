// Reads a Claude Code record stream into the ordered actions that discovery grading needs.
// Two streams share the record shapes used here: `claude -p --output-format stream-json --verbose`
// and a stored session transcript. Only tool names, skill names, edited paths, and commands are kept.

export type TraceEvent =
  | { readonly kind: "request" } // a person's message; recorded in stored transcripts only
  | { readonly kind: "skill"; readonly skill: string } // a skill load, by bare skill name
  | { readonly kind: "edit"; readonly path: string }
  | { readonly kind: "command"; readonly command: string }
  | { readonly kind: "tool"; readonly name: string }; // any other tool call

// The skills the host offered. A stream without a listing record leaves this unknown.
export type Listing =
  | { readonly kind: "listed"; readonly skills: readonly string[] }
  | { readonly kind: "unrecorded" };

export interface Trace {
  readonly listing: Listing;
  readonly events: readonly TraceEvent[];
  readonly unreadableLines: number;
}

const TRACED_TOOLS = ["Skill", "Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Bash"] as const;
type TracedTool = (typeof TRACED_TOOLS)[number];

const SKILL_FILE = /(?:^|[\s/"'=])skills\/([A-Za-z0-9_.-]+)\/SKILL\.md/gu;
const LISTING_ENTRY = /^- ((?:[A-Za-z0-9_.-]+:)*[A-Za-z0-9_.-]+): /u;

type JsonRecord = Readonly<Record<string, unknown>>;
const isRecord = (value: unknown): value is JsonRecord => typeof value === "object" && value !== null && !Array.isArray(value);
const text = (value: unknown): string => (typeof value === "string" ? value : "");

// A plugin skill is listed and loaded as `plugin:skill`. The same skill can come from two plugins.
export const bareSkillName = (name: string): string => name.slice(name.lastIndexOf(":") + 1);

const skillFiles = (value: string): TraceEvent[] =>
  [...value.matchAll(SKILL_FILE)].flatMap((match) => (match[1] === undefined ? [] : [{ kind: "skill" as const, skill: match[1] }]));

function toolEvents(name: string, input: JsonRecord): TraceEvent[] {
  const tool: TracedTool | undefined = TRACED_TOOLS.find((candidate) => candidate === name);
  if (tool === undefined) return [{ kind: "tool", name }];
  switch (tool) {
    case "Skill":
      return [{ kind: "skill", skill: bareSkillName(text(input.skill)) }];
    case "Read": {
      const loads = skillFiles(text(input.file_path));
      return loads.length > 0 ? loads : [{ kind: "tool", name }];
    }
    case "Edit":
    case "Write":
    case "MultiEdit":
      return [{ kind: "edit", path: text(input.file_path) }];
    case "NotebookEdit":
      return [{ kind: "edit", path: text(input.notebook_path) }];
    case "Bash":
      return [{ kind: "command", command: text(input.command) }, ...skillFiles(text(input.command))];
  }
}

function assistantEvents(content: unknown): TraceEvent[] {
  if (!Array.isArray(content)) return [];
  return content.flatMap((block) =>
    isRecord(block) && block.type === "tool_use" ? toolEvents(text(block.name), isRecord(block.input) ? block.input : {}) : []);
}

// A person's message is plain text, or text blocks without a tool result.
function isRequest(content: unknown): boolean {
  if (typeof content === "string") return content.trim() !== "";
  if (!Array.isArray(content)) return false;
  const kinds = content.map((block) => (isRecord(block) ? text(block.type) : ""));
  return kinds.includes("text") && !kinds.includes("tool_result");
}

// Text that the host adds, such as a loaded skill's body, is not a person's message.
// Stored transcripts mark it `isMeta` or `sourceToolUseID`; stream-json marks it `isSynthetic`.
function isInjected(record: JsonRecord): boolean {
  return record.isMeta === true || record.isSynthetic === true || typeof record.sourceToolUseID === "string";
}

function listedSkills(record: JsonRecord): string[] | undefined {
  if (record.type === "system" && record.subtype === "init" && Array.isArray(record.skills)) {
    return record.skills.filter((skill) => typeof skill === "string");
  }
  if (record.type === "attachment" && isRecord(record.attachment) && record.attachment.type === "skill_listing") {
    return text(record.attachment.content).split("\n").flatMap((entry) => {
      const name = LISTING_ENTRY.exec(entry)?.[1];
      return name === undefined ? [] : [name];
    });
  }
  return undefined;
}

export function parseTrace(stream: string): Trace {
  const events: TraceEvent[] = [];
  const listed = new Set<string>();
  let recorded = false;
  let unreadableLines = 0;
  for (const line of stream.split("\n")) {
    if (line.trim() === "") continue;
    let record: unknown;
    try {
      record = JSON.parse(line);
    } catch (error) {
      if (!(error instanceof SyntaxError)) throw error;
      unreadableLines += 1;
      continue;
    }
    // A subagent's records have their own listing and turn: `isSidechain` in stored transcripts,
    // a non-null `parent_tool_use_id` in stream-json.
    if (!isRecord(record) || record.isSidechain === true || (record.parent_tool_use_id ?? null) !== null) continue;
    const skills = listedSkills(record);
    if (skills !== undefined) {
      recorded = true;
      for (const skill of skills) listed.add(bareSkillName(skill));
    }
    const message = isRecord(record.message) ? record.message : {};
    if (record.type === "assistant") events.push(...assistantEvents(message.content));
    if (record.type === "user" && !isInjected(record) && isRequest(message.content)) events.push({ kind: "request" });
  }
  return { listing: recorded ? { kind: "listed", skills: [...listed].sort() } : { kind: "unrecorded" }, events, unreadableLines };
}
