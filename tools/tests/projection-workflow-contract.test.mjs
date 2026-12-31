import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
/** @param {string} relativePath */
function read(relativePath) {
  return fs.readFileSync(path.join(repoRoot, relativePath), "utf8");
}

const validateWorkflow = read(".github/workflows/validate-source.yml");
const validationTools = read(".github/actions/validation-tools/action.yml");
const publicationWorkflow = read(".github/workflows/publish-harnesses.yml");

test("source validation projects both harnesses through their pinned projectors", () => {
  assert.match(validateWorkflow, /uv run --locked tools\/verify_marketplaces.py/);
  assert.match(validationTools, /uv run --locked tools\/ci.py native/);
  const jobs = validateWorkflow.slice(validateWorkflow.indexOf('\njobs:')).split(/\n {2}(?=[\w-]+:\n)/).slice(1);
  const checking = jobs.filter(job => /tools\/(?:ci|generated|verify_marketplaces)\.py/.test(job));
  assert.equal(checking.length, 5);
  for (const job of checking)
    assert.ok(job.indexOf('uses: ./.github/actions/validation-tools') < job.search(/tools\/(?:ci|generated|verify_marketplaces)\.py/), job);
  const verifier = read("tools/verify_marketplaces.py");
  assert.match(verifier, /"codex", "tools\/project_marketplaces\.py"/);
  assert.match(verifier, /"github-copilot", "tools\/xchg_project\.py"/);
  assert.match(read("tools/ci.py"), /"tools\/toolchain\.py", "fetch", "--profile", "ci"/);
});

test("publication projects a harness matrix through the pinned local projectors", () => {
  assert.match(publicationWorkflow, /projector=tools\/project_marketplaces\.py/);
  assert.match(publicationWorkflow, /python3 "\$projector" --source \./);
  assert.match(publicationWorkflow, /--harness '\$\{\{ matrix\.harness \}\}'/);
  assert.match(publicationWorkflow, /uses: \.\/\.github\/actions\/toolchain/);
  assert.deepEqual(publicationWorkflow.match(/run: npm ci[^\n]*/g), Array(2).fill("run: npm ci --omit=dev --ignore-scripts"));
  assert.doesNotMatch(publicationWorkflow, /amichne\/projeKtor|intelligence project/);
});

test("publication maps each projection to its dedicated harness branch", () => {
  assert.match(publicationWorkflow, /harness: codex\s+branch: harness\/codex/);
  assert.match(publicationWorkflow, /harness: github-copilot\s+branch: harness\/github-copilot/);
  assert.match(publicationWorkflow, /harness: claude\s+branch: harness\/claude/);
  assert.match(publicationWorkflow, /tools\/publish.py harness/);
  assert.doesNotMatch(publicationWorkflow, /git push origin "HEAD:\$\{GITHUB_REF_NAME\}"/);
});

test("main publication joins both projections without triggering itself", () => {
  assert.match(publicationWorkflow, /publish-main:[\s\S]*needs: publish/);
  assert.match(publicationWorkflow, /tar -cf/);
  assert.match(publicationWorkflow, /tar -xf/);
  assert.match(publicationWorkflow, /merge-multiple: true/);
  assert.match(publicationWorkflow, /tools\/publish.py main/);
  assert.match(publicationWorkflow, /paths-ignore:\s+- '\.agents\/plugins\/\*\*'\s+- '\.github\/plugin\/\*\*'/);
});

test("retired broker and garden surfaces are absent", () => {
  for (const relativePath of [
    "broker",
    "garden",
    ".github/workflows/release-broker.yml",
    "source/skills/primitive-quality-audit",
    "source/skills/runtime-linking",
    "source/skills/source-graph-consolidation",
    "source/schemas/audits/primitive-audits.schema.json",
    "source/schemas/runtime/runtime-links.schema.json",
  ]) {
    assert.equal(fs.existsSync(path.join(repoRoot, relativePath)), false, relativePath);
  }
});

test("every workflow provisions tools from the manifest, never a version manager", () => {
  for (const name of fs.readdirSync(path.join(repoRoot, ".github/workflows"))) {
    const workflow = read(`.github/workflows/${name}`);
    assert.doesNotMatch(workflow, /jdx\/mise-action|mise exec|install-projection-pkl/, name);
    if (/\buv run\b|PKL_BIN|slopsentral-/.test(workflow)) {
      assert.match(workflow, /uses: \.\/\.github\/actions\/toolchain/, name);
    }
  }
  assert.match(read(".github/actions/toolchain/action.yml"), /python3 tools\/toolchain\.py fetch/);
});
