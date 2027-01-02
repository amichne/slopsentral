import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { loadCatalog } from '../catalog.mjs';
import { shipped } from './fixtures/skill-policy.mjs';

const root = path.resolve(import.meta.dirname, '../..');
const composed = loadCatalog(root).plugins
  .flatMap(plugin => (plugin.skills ?? []).map(skill => ({ plugin: plugin.name, skill: skill.name })));

for (const { provider, projection, tree } of [
  { provider: 'Codex', projection: process.env.REUSE_CODEX_PROJECTION, tree: '.agents/plugins' },
  { provider: 'GitHub Copilot', projection: process.env.REUSE_COPILOT_PROJECTION, tree: '.github/plugin' },
]) {
  test(`${provider} projects each composed skill payload from its canonical source`,
    { skip: !projection }, () => {
      assert.ok(projection);
      assert.ok(composed.length > 0);
      for (const { plugin, skill } of composed) {
        const source = path.join(root, 'source/skills', skill);
        const files = fs.readdirSync(source, { recursive: true, encoding: 'utf8' })
          .filter(file => !file.split(path.sep).some(part => ['__pycache__', '.ruff_cache', '.pytest_cache'].includes(part))
            && !file.endsWith('.pyc') && fs.statSync(path.join(source, file)).isFile());
        assert.ok(files.includes('SKILL.md'));
        const projected = path.join(projection, tree, plugin, 'skills', skill);
        for (const file of files) {
          const expected = provider === 'Codex' ? fs.readFileSync(path.join(source, file)) : shipped(source, file);
          assert.deepEqual(fs.readFileSync(path.join(projected, file)), expected,
            `${provider}: ${plugin}/${skill}/${file} must preserve its source`);
        }
      }
    });
}
