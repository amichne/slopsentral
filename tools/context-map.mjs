/** Bounded reads of authored marketplace context, independent of host installation. */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { getEncoding } from 'js-tiktoken';
import { loadCatalog, pluginClosure } from './catalog.mjs';

const enrolled = new Set(['skill-primitive-authoring']);
const root = path.resolve(import.meta.dirname, '..');
const encoder = getEncoding('o200k_base');
const namespace = tag => tag.split('/')[0];
const byName = (a, b) => a < b ? -1 : a > b ? 1 : 0;

function tagName(input) {
  const tag = input.replace(/^#/, '').toLowerCase();
  if (!/^[a-z][a-z0-9_-]*(?:\/[a-z0-9_-]+)*$/.test(tag)) throw Error(`Invalid tag ${input}`);
  return tag;
}

function headings(lines, file, strict) {
  let start = 0;
  if (lines[0] === '---') {
    start = lines.indexOf('---', 1) + 1;
    if (!start) throw Error(`${file}: unclosed front matter`);
  }
  const items = [];
  const seen = new Set();
  let fence;
  for (let i = start; i < lines.length; i++) {
    if (fence) {
      if (fence.test(lines[i])) fence = undefined;
      continue;
    }
    const marker = /^ {0,3}(`{3,}|~{3,})/.exec(lines[i])?.[1];
    if (marker) {
      if (strict && !items.at(-1)?.example) throw Error(`${file}:${i + 1}: fence outside example`);
      fence = new RegExp('^ {0,3}' + marker[0] + '{' + marker.length + ',}\\s*$');
      continue;
    }
    const heading = /^ {0,3}(#+)\s+(.*)$/.exec(lines[i]);
    if (!heading) continue;
    const level = heading[1].length;
    const slug = heading[2].toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
    if (!slug || seen.has(slug) || level > 3 || level > (items.at(-1)?.level ?? 0) + 1 ||
        (strict && ((level === 1 && items.length) ||
          (level === 3 && !/^(Example|Details) — .*\w/.test(heading[2]))))) {
      throw Error(`${file}:${i + 1}: invalid or duplicate heading`);
    }
    seen.add(slug);
    items.push({ start: i, level, slug, example: level === 3 && heading[2].startsWith('Example — ') });
  }
  if (fence || !items.length || lines.slice(start, items[0].start).some(s => s.trim())) {
    throw Error(`${file}: expected a title and balanced fences`);
  }
  return items;
}

export function sections(file, text, kind, strict = false) {
  const lines = text.replace(/\r?\n$/, '').split(/\r?\n/);
  const items = headings(lines, file, strict);
  const stack = [];
  return items.map(({ start, level, slug }, index) => {
    stack.length = level - 1;
    const address = `${file}#${slug}`;
    const end = items[index + 1]?.start ?? lines.length;
    const content = lines.slice(start + 1, end);
    const local = new Set();
    if (content[0]?.startsWith('#')) {
      for (const raw of content.shift().trimEnd().split(/\s+/)) {
        const tag = tagName(raw);
        if (!raw.startsWith('#') || local.has(tag)) throw Error(`${address}: invalid tag line`);
        local.add(tag);
      }
    }
    const names = new Set([...local].map(namespace));
    if (!names.has('kind') && (strict || level === 1 || kind === 'skill')) {
      const inferred = strict || kind === 'skill' ? [kind, 'task', slug.split('-')[0]][level - 1] : kind;
      local.add('kind/' + inferred);
      names.add('kind');
    }
    const inherited = (stack.at(-1)?.tags ?? []).filter(tag => !names.has(namespace(tag)));
    const tags = [...inherited, ...local].sort();
    const lead = [lines[start], ...content].join('\n').trimEnd();
    const body = [...stack.map(parent => parent.lead), lead].join('\n\n') + '\n';
    const oversized = stack.some(h => h.oversized) || end - start > 24 || Buffer.byteLength(body) > 1792 ||
      encoder.encode(body, [], []).length > 384;
    if (strict && (oversized || !content.join('').trim())) throw Error(`${address}: oversized or empty section`);
    stack.push({ lead, tags, oversized });
    return { address, level, tags, local, start: start + 1, end, body: oversized ? null : body };
  });
}

function page(rows, limit, offset) {
  if (offset && offset >= rows.length) throw Error('Offset outside result set');
  const end = Math.min(rows.length, offset + limit);
  const next = end < rows.length ? ` | next --offset ${end}` : '';
  return [`${rows.length ? offset + 1 : 0}–${end} of ${rows.length}${next}`, ...rows.slice(offset, end)];
}

function bounded(rows, lines = 200, bytes = 20000) {
  const result = rows.join('\n') + '\n';
  if (rows.length > lines || Buffer.byteLength(result) > bytes) throw Error('Navigation budget exceeded');
  return result;
}

export function contextMap(plugins = [], { maxTags = 64, perSection = 8, limit = 12, offset = 0 } = {}) {
  if (![maxTags, perSection, limit, offset].every(Number.isSafeInteger) ||
      maxTags < 1 || perSection < 1 || limit < 1 || limit > 100 || offset < 0) throw Error('Invalid limits');
  const catalog = loadCatalog(root);
  const selected = plugins.length ? [...new Set(plugins)] : catalog.plugins.map(p => p.name);
  const files = new Map();
  const starter = [
    '# Slopsentral context',
    'node tools/context-map.mjs [--plugin NAME] starter | outline FILE | read FILE#slug',
    'tags [FILE#slug] lists tags. search TAG ... matches any tag or descendant. * means source only.',
    'Read AGENTS.md and governing guides in full before edits. Skill NAME maps to source/skills/NAME/SKILL.md.',
  ];
  function add(file, kind, strict = false) {
    if (files.has(file)) return;
    files.set(file, sections(file, fs.readFileSync(path.join(root, file), 'utf8'), kind, strict));
  }
  add('AGENTS.md', 'guide');
  for (const name of selected.sort()) {
    const plugin = catalog.plugins.find(p => p.name === name);
    if (!plugin) throw Error(`Unknown plugin ${name}`);
    const { refs, findings } = pluginClosure(catalog, plugin);
    if (findings.length) throw Error(findings.join('\n'));
    starter.push('## ' + name);
    for (const ref of [...refs.values()].sort((a, b) => byName(a.path, b.path))) {
      if (ref.type === 'SKILL') {
        const file = `source/${ref.path}/SKILL.md`;
        const pilot = enrolled.has(ref.name);
        add(file, 'skill', pilot);
        starter.push([ref.name, ...files.get(file).filter(h => h.level === 2)
          .map(h => '#' + h.address.split('#')[1] + (h.body ? '' : '*'))].join(' '));
        if (pilot) {
          const dir = `source/${ref.path}/references`;
          const refs = fs.readdirSync(path.join(root, dir)).filter(f => f.endsWith('.md')).sort();
          starter.push(`  ${dir}/ ${refs.join(' ')}`);
          for (const entry of refs) add(`${dir}/${entry}`, 'reference', true);
        }
      } else if (['AGENT', 'INSTRUCTION'].includes(ref.type)) {
        add('source/' + ref.path, ref.type.toLowerCase());
        starter.push('source/' + ref.path);
      } else if (ref.type === 'HOOK') starter.push('hook ' + ref.name);
    }
  }
  const all = [...files.values()].flat();
  const counts = new Map();
  for (const section of all) {
    if (section.tags.length > perSection) throw Error(`${section.address}: too many tags`);
    for (const tag of section.tags) counts.set(tag, (counts.get(tag) ?? 0) + 1);
  }
  if (counts.size > maxTags) throw Error('Tag vocabulary exceeds max-tags');
  function find(address) {
    const item = all.find(h => h.address === address);
    if (!item) throw Error(`Unknown address ${address}`);
    return item;
  }
  return (command = 'starter', ...args) => {
    const [address] = args;
    if (command === 'starter' && !args.length) return bounded(starter, 100, 10000);
    if (command === 'outline' && args.length === 1) {
      const [file] = address.split('#');
      let rows = files.get(file);
      if (!rows) throw Error(`Unknown file ${file}`);
      if (address.includes('#')) {
        const parent = find(address);
        const start = rows.indexOf(parent);
        let end = start + 1;
        while (end < rows.length && rows[end].level > parent.level) end++;
        rows = rows.slice(start, end);
      }
      return bounded(rows.map(h => `${h.address} L${h.start}-${h.end}${h.body ? '' : ' [source only]'}`));
    }
    if (command === 'read' && args.length === 1) {
      const { body } = find(address);
      if (!body) throw Error(`${address}: source only`);
      return body;
    }
    if (command === 'tags' && args.length <= 1) {
      const rows = address ? find(address).tags.map(t => '#' + t)
        : [...counts.keys()].sort().map(t => `#${t} ${counts.get(t)}`);
      return bounded(page(rows, limit, offset));
    }
    if (command === 'search' && args.length) {
      const wanted = args.map(tagName);
      const hits = [];
      for (const h of all) {
        const tags = h.tags.filter(t => wanted.some(q => t === q || t.startsWith(q + '/')));
        if (!tags.length) continue;
        hits.push({ ...h, direct: tags.some(t => h.local.has(t)), exact: tags.some(t => wanted.includes(t)),
          row: [h.address, ...tags.map(t => '#' + t)].join(' ') + (h.body ? '' : ' [source only]') });
      }
      hits.sort((a, b) => Boolean(b.body) - Boolean(a.body) || b.direct - a.direct ||
        b.exact - a.exact || a.level - b.level || byName(a.address, b.address));
      return bounded(page(hits.map(hit => hit.row), limit, offset));
    }
    throw Error('Expected starter, outline FILE, read FILE#slug, tags [FILE#slug] or search TAG ...');
  };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const { values, positionals } = parseArgs({ allowPositionals: true, options: {
      plugin: { type: 'string', multiple: true }, limit: { type: 'string', default: '12' },
      offset: { type: 'string', default: '0' }, 'max-tags': { type: 'string', default: '64' },
      'per-section': { type: 'string', default: '8' },
    } });
    const run = contextMap(values.plugin, { maxTags: Number(values['max-tags']),
      perSection: Number(values['per-section']), limit: Number(values.limit), offset: Number(values.offset) });
    process.stdout.write(run(...positionals));
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
