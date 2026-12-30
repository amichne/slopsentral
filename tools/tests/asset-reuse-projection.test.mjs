import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';

const root = path.resolve(import.meta.dirname, '../..');
const reused = [
  { name: 'directory-design', plugins: ['software-engineering', 'kotlin-engineering'] },
];

for (const { provider, projection, tree } of [
  { provider: 'Codex', projection: process.env.REUSE_CODEX_PROJECTION, tree: '.agents/plugins' },
  { provider: 'GitHub Copilot', projection: process.env.REUSE_COPILOT_PROJECTION, tree: '.github/plugin' },
]) {
  test(`${provider} projects reused skill payloads from one canonical source`,
    { skip: !projection }, () => {
      assert.ok(projection);
      for (const asset of reused) {
        const source = path.join(root, 'source/skills', asset.name);
        const files = fs.readdirSync(source, { recursive: true, encoding: 'utf8' })
          .filter(file => !file.split(path.sep).some(part => ['__pycache__', '.ruff_cache', '.pytest_cache'].includes(part))
            && !file.endsWith('.pyc') && fs.statSync(path.join(source, file)).isFile());
        assert.ok(files.includes('SKILL.md'));
        for (const plugin of asset.plugins) {
          const projected = path.join(projection, tree, plugin, 'skills', asset.name);
          for (const file of files) {
            assert.deepEqual(fs.readFileSync(path.join(projected, file)), fs.readFileSync(path.join(source, file)),
              `${provider}: ${plugin}/${asset.name}/${file} must preserve its source`);
          }
        }
      }
    });
}
