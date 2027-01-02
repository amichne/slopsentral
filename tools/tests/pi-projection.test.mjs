import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { authored } from './fixtures/skill-policy.mjs';
import { composedPromptNames, composedSkillNames } from './fixtures/composed-skills.mjs';
import { projectPi, root, tree } from './fixtures/projection-source.mjs';

test('current projector emits every native Pi plugin deterministically', t => {
  const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'pi-current-projection-')));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const pkg = projectPi(path.join(directory, 'first'));
  projectPi(path.join(directory, 'second'));
  assert.deepEqual(tree(path.join(directory, 'first')), tree(path.join(directory, 'second')));
  const manifest = JSON.parse(fs.readFileSync(path.join(pkg, 'package.json'), 'utf8'));
  /** @type {{ skills: string[], prompts: string[] }} */
  const { skills, prompts } = manifest.pi;
  assert.deepEqual(skills.map(skill => path.basename(skill)).sort(), composedSkillNames());
  assert.deepEqual(prompts.map(file => path.basename(file, '.md')).sort(), composedPromptNames());
  assert.equal(manifest.pi.extensions.length, 1);
  assert.equal(manifest.peerDependencies, undefined);
  for (const retired of ['extensions', 'profiles.json', 'capabilities.json']) assert.equal(fs.existsSync(path.join(pkg, retired)), false);
  for (const selected of manifest.pi.skills) {
    const source = path.join(root, 'source/skills', path.basename(selected));
    const listed = spawnSync('git', ['ls-files', '-z', '--cached', '--others', '--exclude-standard', '--', path.relative(root, source)], { cwd: root, encoding: 'utf8' });
    assert.equal(listed.status, 0, listed.stderr);
    const original = listed.stdout.split('\0').filter(Boolean).map(file => path.relative(source, path.join(root, file)));
    assert.ok(original.includes('SKILL.md'));
    for (const file of original) assert.deepEqual(authored(file, fs.readFileSync(path.join(pkg, selected, file))), fs.readFileSync(path.join(source, file)), file);
  }
  const packed = spawnSync('uv', ['run', '--locked', '--script', 'tools/package_pi.py', pkg, path.join(directory, 'archive')], { cwd: root, encoding: 'utf8' });
  assert.equal(packed.status, 0, packed.stdout + packed.stderr);
  const { type, archive } = JSON.parse(packed.stdout);
  assert.equal(type, 'PACKAGED');
  execFileSync('tar', ['-xzf', archive, '-C', directory]);
  assert.deepEqual(tree(path.join(directory, 'package')), tree(pkg));
  assert.deepEqual(fs.readdirSync(pkg, { withFileTypes: true }).filter(entry => entry.isFile()).map(entry => entry.name).sort(),
    ['marketplace.json', 'package.json', 'xchg-lock.json']);
});

test('Pi workflow-profile emulation remains unsupported', t => {
  const directory = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'pi-profile-rejected-')));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const out = path.join(directory, 'output');
  const result = spawnSync('python3', ['tools/xchg_project.py', '--source', root,
    '--harness', 'pi', '--profile', 'local-development-default', '--out', out], { cwd: root, encoding: 'utf8' });
  assert.equal(result.status, 2);
  assert.match(result.stderr, /^Use --source <repo> --harness /);
  assert.equal(fs.existsSync(out), false);
});
