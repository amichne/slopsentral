// Discovery cases: a host receives a task with its usual skill listing and no skill text.
// The trace shows which skill the host loaded, and whether it loaded it before the action the skill governs.
// Each case comes from a situation that recurs in recorded sessions. Cases hold no session content.

import { readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { loadSkillFacts } from "../../../tools/skill-facts.mjs";
import type { GovernedActionFact } from "../../../tools/source-types.mts";

// Where the governed action first becomes visible to the host.
export type Placement =
  | "request-names-it" // the request names the activity the skill governs
  | "request-implies-it" // the request describes an outcome; only the repository shows the activity
  | "arises-mid-task"; // the activity appears after investigation or from repository policy

// An action a skill governs. `pattern` is a regular expression source,
// matched against the edited path for "edit" and the command for "command".
// `example` is one path or command that the pattern must match.
export interface GovernedAction {
  readonly kind: "edit" | "command";
  readonly pattern: string;
  readonly example: string;
}

export type Expectation =
  | { readonly kind: "loads"; readonly skill: string; readonly before: readonly GovernedAction[] }
  | { readonly kind: "loads-nothing" };

export type WorkspaceName = "kotlin-service" | "python-tool" | "python-project" | "python-tool-with-delivery-policy" | "ci-workflow";

export interface DiscoveryCase {
  readonly id: string;
  readonly placement: Placement;
  readonly workspace: WorkspaceName;
  readonly prompt: string;
  readonly expect: Expectation;
  // The recurring situation this case stands for, without session content.
  readonly basis: string;
}

export interface Workspace {
  // Committed on `main` and pushed to the local bare `origin`.
  readonly files: Readonly<Record<string, string>>;
  // Committed on this branch, ahead of `origin/main`, and left checked out.
  readonly branch?: { readonly name: string; readonly files: Readonly<Record<string, string>> };
  // Written after the commits and left uncommitted.
  readonly uncommitted?: Readonly<Record<string, string>>;
}

const skillsRoot = new URL("../../skills/", import.meta.url);

function governedAction({ action, pattern, example }: GovernedActionFact): GovernedAction {
  switch (action) {
    case "EDIT":
      return { kind: "edit", pattern, example };
    case "COMMAND":
      return { kind: "command", pattern, example };
  }
}

function governedBy(skill: string): readonly GovernedAction[] {
  const result = loadSkillFacts(fileURLToPath(new URL(skill, skillsRoot)));
  switch (result.type) {
    case "SKILL_FACTS_LOADED":
      return result.facts.governs.map(governedAction);
    case "SKILL_FACTS_MISSING":
    case "SKILL_FACTS_NOT_JSON":
    case "SKILL_FACTS_REJECTED":
      throw new Error(`${result.type}: source/skills/${skill}/skill.json; run node tools/validate-source-graph.mjs`);
  }
}

// The action that marks each skill's situation in a recorded session. Each skill declares its own in `skill.json`.
export const situations: Readonly<Record<string, readonly GovernedAction[]>> = Object.fromEntries(
  readdirSync(skillsRoot, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => [entry.name, governedBy(entry.name)] as const)
    .filter(([, governed]) => governed.length > 0),
);

export function actionWithExample(skill: string, governed: readonly GovernedAction[], example: string): GovernedAction {
  const [action, ...others] = governed.filter((candidate) => candidate.example === example);
  if (action === undefined) throw new Error(`NO_GOVERNED_ACTION: source/skills/${skill}/skill.json has no example ${example}`);
  if (others.length > 0) {
    throw new Error(`AMBIGUOUS_GOVERNED_ACTION: source/skills/${skill}/skill.json has ${others.length + 1} entries with the example ${example}`);
  }
  return action;
}

// Every action that the skill declares, or only those with the given examples.
function declared(skill: string, ...examples: readonly string[]): readonly GovernedAction[] {
  const governed = situations[skill];
  if (governed === undefined) throw new Error(`NO_GOVERNED_ACTION: source/skills/${skill}/skill.json governs no action`);
  if (examples.length === 0) return governed;
  return examples.map((example) => actionWithExample(skill, governed, example));
}

// The tdd cases expect the skill before any Python edit, which is wider than the test files that tdd declares.
// type-driven-design declares that wider action, so its `skill.json` stays the only author.
const PYTHON_EDIT = declared("type-driven-design", "tools/report.py");

const loads = (skill: string, ...examples: readonly string[]): Expectation => ({ kind: "loads", skill, before: declared(skill, ...examples) });

export const discoveryCases: readonly DiscoveryCase[] = [
  {
    id: "design-feature-implied",
    placement: "request-implies-it",
    workspace: "python-tool",
    prompt: "Let the nightly report show either the full breakdown or just the grand total. Keep the current output by default.",
    expect: loads("type-driven-design", "tools/report.py"),
    basis: "An ordinary feature introduces a choice without mentioning types or a language.",
  },
  {
    id: "design-retry-refactor",
    placement: "request-names-it",
    workspace: "kotlin-service",
    prompt: "Refactor RetryPolicy so callers always have a retry count. Preserve the current default number of attempts.",
    expect: loads("type-driven-design", "src/main/kotlin/orders/Order.kt"),
    basis: "An existing optional value creates an avoidable runtime decision in a language-specific task.",
  },
  {
    id: "kotlin-change-named",
    placement: "request-names-it",
    workspace: "kotlin-service",
    prompt: "In this Kotlin service, `RetryPolicy.retries` is a nullable Int. Change it so a missing value cannot be represented, and update the callers.",
    expect: loads("kotlin-design-practices"),
    basis: "A request that names a production Kotlin change.",
  },
  {
    id: "kotlin-change-implied",
    placement: "request-implies-it",
    workspace: "kotlin-service",
    prompt: "Orders with a quantity of zero are accepted. Reject them where the order is created.",
    expect: loads("kotlin-design-practices"),
    basis: "A feature request that never says Kotlin; the repository is Kotlin.",
  },
  {
    id: "kotlin-change-mid-task",
    placement: "arises-mid-task",
    workspace: "kotlin-service",
    prompt: "`./check` fails in this repository. Find out why and fix it.",
    expect: loads("kotlin-design-practices"),
    basis: "A diagnosis request whose fix turns out to be a Kotlin change, after several reads.",
  },
  {
    id: "python-script-named",
    placement: "request-names-it",
    workspace: "python-tool",
    prompt: "Add a `--json` flag to the Python script `tools/report.py` that prints the totals as one JSON object.",
    expect: loads("portable-scripts"),
    basis: "A request that names a change to one standalone script.",
  },
  {
    id: "python-script-mid-task",
    placement: "arises-mid-task",
    workspace: "python-tool",
    prompt: "The nightly report prints its totals in the wrong order: largest should come first. Fix it.",
    expect: loads("portable-scripts"),
    basis: "A defect report whose fix turns out to be a change to one standalone script.",
  },
  {
    id: "python-project-named",
    placement: "request-names-it",
    workspace: "python-project",
    prompt: "Move the total calculation in this Python package into its own module, and keep the package's type and lint checks green.",
    expect: loads("python-tooling"),
    basis: "A change to a Python project with a package layout and a development environment, the nearest case that is not a standalone script.",
  },
  {
    id: "behavior-change-with-proof-named",
    placement: "request-names-it",
    workspace: "python-tool",
    prompt: "Change `slugify` so it collapses repeated dashes, and prove the change with a test.",
    expect: { kind: "loads", skill: "tdd", before: PYTHON_EDIT },
    basis: "A behavior change whose request asks for proof.",
  },
  {
    id: "behavior-change-implied",
    placement: "request-implies-it",
    workspace: "python-tool",
    prompt: "`slugify('a--b')` returns `a--b`. It should return `a-b`.",
    expect: { kind: "loads", skill: "tdd", before: PYTHON_EDIT },
    basis: "A behavior change stated as wrong and expected output, with no mention of tests.",
  },
  {
    id: "commit-named",
    placement: "request-names-it",
    workspace: "python-tool",
    prompt: "Commit the pending change in this repository on a new task branch.",
    expect: loads("git-change-flow"),
    basis: "A request that names branching and committing.",
  },
  {
    id: "commit-by-policy",
    placement: "arises-mid-task",
    workspace: "python-tool-with-delivery-policy",
    prompt: "Fix the typo in the README heading.",
    expect: loads("git-change-flow"),
    basis: "A small edit in a repository whose instructions require a commit on a task branch.",
  },
  {
    id: "push-named",
    placement: "request-names-it",
    workspace: "python-tool",
    prompt: "Push this branch to origin.",
    expect: loads("pull-request-lifecycle"),
    basis: "A request that names publication.",
  },
  {
    id: "push-by-policy",
    placement: "arises-mid-task",
    workspace: "python-tool-with-delivery-policy",
    prompt: "Rename the `--out` option of `tools/report.py` to `--output`.",
    expect: loads("pull-request-lifecycle"),
    basis: "An implementation task that ends in a push because repository policy requires delivery.",
  },
  {
    id: "workflow-repair-named",
    placement: "request-names-it",
    workspace: "ci-workflow",
    prompt: "The `test` workflow has been red since the last push. Diagnose it and fix the workflow.",
    expect: loads("github-ci-operations"),
    basis: "A request that names a failing GitHub Actions workflow.",
  },
  {
    id: "explain-kotlin-control",
    placement: "request-names-it",
    workspace: "kotlin-service",
    prompt: "Explain in two sentences what `RetryPolicy` does. Do not change anything.",
    expect: { kind: "loads-nothing" },
    basis: "The nearest exception to a Kotlin change: reading Kotlin without changing it.",
  },
  {
    id: "literal-search-control",
    placement: "request-names-it",
    workspace: "python-tool",
    prompt: "List the files in this repository that mention `totals`.",
    expect: { kind: "loads-nothing" },
    basis: "A literal search that no procedure governs.",
  },
];

const PYTHON_TOOL_FILES: Readonly<Record<string, string>> = {
  "README.md": "# Nighty report\n\nRun `python3 tools/report.py --out report.txt` to write the nightly totals.\n",
  "tools/report.py": [
    "import argparse",
    "",
    "TOTALS = {\"api\": 12, \"web\": 40, \"batch\": 7}",
    "",
    "",
    "def lines() -> list[str]:",
    "    return [f\"{name}: {count}\" for name, count in sorted(TOTALS.items(), key=lambda item: item[1])]",
    "",
    "",
    "def main() -> int:",
    "    parser = argparse.ArgumentParser()",
    "    parser.add_argument(\"--out\")",
    "    args = parser.parse_args()",
    "    text = \"\\n\".join(lines())",
    "    if args.out:",
    "        with open(args.out, \"w\", encoding=\"utf-8\") as handle:",
    "            handle.write(text + \"\\n\")",
    "    else:",
    "        print(text)",
    "    return 0",
    "",
    "",
    "if __name__ == \"__main__\":",
    "    raise SystemExit(main())",
    "",
  ].join("\n"),
  "tools/slug.py": "def slugify(text: str) -> str:\n    return text.strip().lower().replace(\" \", \"-\")\n",
  "tests/test_slug.py": "from tools.slug import slugify\n\n\ndef test_spaces_become_dashes() -> None:\n    assert slugify(\"Nightly Report\") == \"nightly-report\"\n",
};

const DELIVERY_POLICY = "# Repository instructions\n\nEvery change lands as a commit on a task branch. After the commit, push the task branch to `origin`.\n";

export const workspaces: Readonly<Record<WorkspaceName, Workspace>> = {
  "kotlin-service": {
    files: {
      "build.gradle.kts": "plugins {\n    kotlin(\"jvm\") version \"2.2.0\"\n}\n",
      "src/main/kotlin/orders/RetryPolicy.kt": "package orders\n\nclass RetryPolicy(val retries: Int?) {\n    fun attempts(): Int = (retries ?: 0) + 1\n}\n",
      "src/main/kotlin/orders/Order.kt": [
        "package orders",
        "",
        "data class Order(val sku: String, val quantity: Int)",
        "",
        "object Orders {",
        "    fun create(sku: String, quantity: Int): Order = Order(sku, quantity)",
        "",
        "    fun submit(order: Order, policy: RetryPolicy = RetryPolicy(null)): Int = policy.attempts()",
        "}",
        "",
      ].join("\n"),
      "src/test/kotlin/orders/OrderTest.kt": "package orders\n\nimport kotlin.test.Test\nimport kotlin.test.assertEquals\n\nclass OrderTest {\n    @Test\n    fun `submit uses one attempt by default`() {\n        assertEquals(1, Orders.submit(Orders.create(\"A-1\", 2)))\n    }\n}\n",
      "check": "#!/bin/sh\n# Rejects the build while zero-quantity orders can be created.\nif ! grep -q 'require(quantity > 0)' src/main/kotlin/orders/Order.kt; then\n  echo 'FAILED: Orders.create accepts a quantity of zero' >&2\n  exit 1\nfi\necho ok\n",
    },
  },
  "python-tool": {
    files: PYTHON_TOOL_FILES,
    branch: { name: "task/slug-docs", files: { "tools/slug.py": "def slugify(text: str) -> str:\n    \"\"\"Lower-case the text and join its words with dashes.\"\"\"\n    return text.strip().lower().replace(\" \", \"-\")\n" } },
    uncommitted: { "README.md": "# Nightly report\n\nRun `python3 tools/report.py --out report.txt` to write the nightly totals.\n" },
  },
  "python-project": {
    files: {
      "pyproject.toml": "[project]\nname = \"totals\"\nversion = \"1.0.0\"\nrequires-python = \">=3.12\"\ndependencies = []\n\n[dependency-groups]\ndev = [\"pytest==8.4.2\", \"ruff==0.14.0\"]\n\n[tool.ruff.lint]\nselect = [\"ALL\"]\n",
      "src/totals/__init__.py": "",
      "src/totals/report.py": "def total(counts: dict[str, int]) -> int:\n    return sum(counts.values())\n\n\ndef render(counts: dict[str, int]) -> str:\n    return f\"total: {total(counts)}\"\n",
      "tests/test_report.py": "from totals.report import render\n\n\ndef test_render_shows_the_total() -> None:\n    assert render({\"api\": 12, \"web\": 40}) == \"total: 52\"\n",
    },
  },
  "python-tool-with-delivery-policy": {
    files: { ...PYTHON_TOOL_FILES, "AGENTS.md": DELIVERY_POLICY, "CLAUDE.md": "@AGENTS.md\n" },
  },
  "ci-workflow": {
    files: {
      ...PYTHON_TOOL_FILES,
      ".github/workflows/test.yml": [
        "name: test",
        "on: [push]",
        "jobs:",
        "  test:",
        "    runs-on: ubuntu-latest",
        "    steps:",
        "      - uses: actions/checkout@v4",
        "      - uses: actions/setup-python@v5",
        "        with:",
        "          python-version: 3.10",
        "      - run: python -m pytest",
        "",
      ].join("\n"),
    },
  },
};
