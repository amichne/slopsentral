import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import type { TestCase, UnifiedConfig } from "promptfoo";
import { cases, designSketches, type DecisionCase } from "../../source/evals/promptfoo/cases.mts";
import { gradeDecision } from "./grade.mts";
import { gradedBy } from "./graded-by.mts";
import type { EvalRuntime } from "./runtime.mts";

const root = new URL("../../", import.meta.url);
// The prefix distinguishes a content digest from a secret in promptfoo's report sanitizer.
const hash = (text: string) => `sha256:${createHash("sha256").update(text).digest("hex")}`;
const graderHash = hash(readFileSync(new URL("./grade.mts", import.meta.url), "utf8"));
const suiteHash = hash(JSON.stringify(cases));
const noGuidance = "No skill instructions are supplied. Use your usual engineering judgment.";

export function renderTask(item: DecisionCase, skillText: string): string {
  return [
    "Decide how to handle the case. If skill instructions are supplied, apply them. Use only the supplied evidence.",
    "Do not use tools or read other files. Do not claim that commands or edits occurred.",
    "Select every justified choice and no other choice. Choice order has no meaning.",
    'Return only JSON with exactly two fields: "selected" as an array of choice IDs, and "reason" as a short explanation.',
    "The explanation must contain at least 20 characters.",
    "<skill>", skillText, "</skill>",
    "<case>", item.scenario,
    ...Object.entries(item.choices).map(([id, text]) => `${id}: ${text}`),
    "</case>",
  ].join("\n\n");
}

type ReadSource = (path: string) => string;
export type Baseline = {
  readonly layout: "legacy" | "split";
  readonly readBaseline: ReadSource;
};

const currentSource: ReadSource = path => readFileSync(new URL(path, root), "utf8");

function guidance(paths: readonly string[], read: ReadSource) {
  const files = paths.map(path => ({ path, text: read(path) }));
  return {
    text: files.map(file => file.text).join("\n\n"),
    sources: files.map(file => ({ path: file.path, sha256: hash(file.text) })),
  };
}

function designGuidance(item: DecisionCase, baseline: Baseline) {
  const policy = "source/instructions/type-driven-design.md";
  const ratchet = "source/skills/semantic-ratchet";
  const design = "source/skills/type-driven-design";
  const shared = [`${ratchet}/SKILL.md`];
  if (item.designContext) shared.push(`source/skills/${item.designContext}/SKILL.md`);
  const references = item.references ?? [];
  const paths = [policy, `${design}/SKILL.md`, ...shared, ...references.map(ref => `${design}/${ref}`)];
  const current = guidance(paths, currentSource);
  switch (baseline.layout) {
    case "split":
      return { current, previous: guidance(paths, baseline.readBaseline) };
    case "legacy":
      return { current, previous: guidance([
        policy, ...shared,
        ...references.map(ref => `${ratchet}/${ref === "references/total-functions.md" ? "references/proof-discipline.md" : ref}`),
      ], baseline.readBaseline) };
  }
}

function compareDesign(item: DecisionCase, baseline: Baseline) {
  const { current, previous } = designGuidance(item, baseline);
  const task = renderTask(item, current.text);
  const baselineTask = renderTask(item, previous.text);
  return {
    vars: { task, baselineTask },
    metadata: {
      evidenceKind: "design-guidance-comparison",
      candidateSources: current.sources, baselineSources: previous.sources,
      taskSha256: hash(task), baselineTaskSha256: hash(baselineTask),
    },
  };
}

const proposals = {
  "design-sketches": {
    description: "Open design sketches for manual review",
    evidenceKind: "manual-design-sketch",
    instruction: "Propose one concrete design in at most 170 words. Compact signatures or pseudocode are welcome. Use only the supplied information. Do not use tools. Apply any supplied guidance.",
  },
  "design-kotlin": {
    description: "Kotlin proposals for separate compiler checks and review",
    evidenceKind: "kotlin-proposal",
    instruction: "Return only one standalone Kotlin source file that compiles with warnings as errors. Define every type and show a caller that returns or uses the result. Use concise comments for any requested explanation. No Markdown, imports, placeholders, unchecked casts or external dependencies. Use only the supplied information. Do not use tools. Apply any supplied guidance.",
  },
} as const;

function sketchTests(design: readonly DecisionCase[], baseline: Baseline, kind: keyof typeof proposals) {
  const { instruction, evidenceKind } = proposals[kind];
  return designSketches.map(({ caseId, question }) => {
    const item = design.find(candidate => candidate.id === caseId);
    if (!item) throw new Error(`Missing type-driven-design decision for sketch ${caseId}`);
    const { current, previous } = designGuidance(item, baseline);
    const render = (text: string) => [
      instruction, "<skill>", text, "</skill>", question,
    ].join("\n\n");
    const vars = { task: render(current.text), baselineTask: render(previous.text), controlTask: render(noGuidance) };
    return {
      description: caseId,
      vars,
      options: { disableVarExpansion: true },
      metadata: {
        caseId, evidenceKind,
        candidateSources: current.sources, baselineSources: previous.sources,
        digests: { task: hash(vars.task), baselineTask: hash(vars.baselineTask), controlTask: hash(vars.controlTask) },
      },
    } satisfies TestCase;
  });
}

function singleSkill(item: DecisionCase) {
  const skillPath = `source/skills/${item.skill}/SKILL.md`;
  const skillText = currentSource(skillPath);
  const references = (item.references ?? []).map((reference) => {
    const path = `source/skills/${item.skill}/${reference}`;
    return { path, text: currentSource(path) };
  });
  const suppliedText = [skillText, ...references.map(({ path, text }) => `${path}\n\n${text}`)].join("\n\n");
  const task = renderTask(item, suppliedText);
  return {
    vars: { task },
    metadata: {
      evidenceKind: "skill-decision-with-control",
      skillPath,
      skillSha256: hash(skillText),
      referenceSources: references.map(({ path, text }) => ({ path, sha256: hash(text) })),
      taskSha256: hash(task),
    },
  };
}

function decisionTests<Vars extends Record<string, string>, Metadata extends Record<string, unknown>>(
  selected: readonly DecisionCase[],
  supply: (item: DecisionCase) => { vars: Vars; metadata: Metadata },
) {
  return selected.map((item) => {
    const supplied = supply(item);
    const controlTask = renderTask(item, noGuidance);
    return {
      description: `${item.skill}: ${item.id}`,
      vars: { ...supplied.vars, controlTask },
      metadata: {
        ...supplied.metadata,
        caseId: item.id,
        skill: item.skill,
        suiteSha256: suiteHash,
        graderSha256: graderHash,
        controlTaskSha256: hash(controlTask),
      },
      assert: gradedBy("decision", (output) => gradeDecision(item, output)),
      options: { disableVarExpansion: true },
    } satisfies TestCase;
  });
}

export function buildTests() {
  return decisionTests(cases, singleSkill);
}

const loaded = { id: "loaded-skill-v1", label: "Loaded skill", raw: "{{task}}" };
const control = { id: "without-skill-v1", label: "Without skill control", raw: "{{controlTask}}" };
const previous = { id: "previous-design-v1", label: "Previous guidance", raw: "{{baselineTask}}" };
const comparison = [loaded, previous, control];
const design = cases.filter(item => item.skill === "type-driven-design");
const description = "Skill decisions v2: core and session regressions, not tool execution or automatic routing";

const sketchPlan = (kind: keyof typeof proposals) => (baseline: Baseline) => ({
  description: proposals[kind].description,
  prompts: comparison,
  tests: sketchTests(design, baseline, kind),
});

// Each plan keeps the exact row type of its tests.
export const decisionPlans = {
  paired: () => ({ description, prompts: [loaded, control], tests: buildTests() }),
  "design-comparison": (baseline: Baseline) => ({
    description,
    prompts: comparison,
    tests: decisionTests(design, item => compareDesign(item, baseline)),
  }),
  "design-sketches": sketchPlan("design-sketches"),
  "design-kotlin": sketchPlan("design-kotlin"),
};

export function createConfig<Row extends TestCase>(
  runtime: Pick<EvalRuntime, "codexHome" | "workspace">,
  { description, prompts, tests }: { readonly description: string; readonly prompts: typeof comparison; readonly tests: Row[] },
) {
  return {
    description,
    sharing: false,
    prompts,
    providers: [{
      id: "openai:codex-sdk",
      label: "gpt-6-sol / low / codex-sdk-0.156.1",
      config: {
        model: "gpt-6-sol",
        model_reasoning_effort: "low",
        sandbox_mode: "read-only",
        approval_policy: "never",
        working_dir: runtime.workspace,
        skip_git_repo_check: true,
        network_access_enabled: false,
        web_search_mode: "disabled",
        persist_threads: false,
        inherit_process_env: false,
        cli_env: { CODEX_HOME: runtime.codexHome },
        maxRetries: 0,
        cli_config: {
          project_doc_max_bytes: 0,
          suppress_unstable_features_warning: true,
          features: { shell_tool: false, apps: false, plugins: false, skip_host_skill_discovery: true },
        },
      },
    }],
    tests,
    evaluateOptions: { maxConcurrency: 2, cache: false },
  } satisfies UnifiedConfig;
}
