// The rule for the skills that an agent preloads. `admit_preloads` in `xchg_ir.py` applies it to each plugin that it emits.
import path from 'node:path';
import { pluginClosure } from './catalog.mjs';
import { delimitFrontmatter, readAgentFrontmatter } from './frontmatter.mjs';
import { loadSkillFacts } from './skill-facts.mjs';

/** @import { Catalog, SkillInvocation } from './source-types.mts' */
/** What the skills of one plugin declare. The source validator reports each skill whose facts are `UNREADABLE`. */
/** @typedef {ReadonlyMap<string, SkillInvocation | 'UNREADABLE'>} ComposedSkills */

/**
 * xchg resolves a preloaded name in the plugin of the agent. Claude Code cannot preload a skill that blocks the model.
 * @param {string} agent
 * @param {readonly string[]} skills the names that the agent preloads
 * @param {string} plugin
 * @param {ComposedSkills} composed
 * @returns {string[]}
 */
export function preloadIssues(agent, skills, plugin, composed) {
  return skills.flatMap((skill, index) => {
    if (skills.indexOf(skill) !== index) return [`PRELOAD_REPEATED: agent ${agent} of plugin ${plugin} preloads ${skill} more than once`];
    const invocation = composed.get(skill);
    switch (invocation) {
      case undefined:
        return [`PRELOAD_NOT_COMPOSED: agent ${agent} preloads ${skill}, which is no skill of plugin ${plugin}`];
      case 'EXPLICIT_ONLY':
        return [`PRELOAD_EXPLICIT_ONLY: agent ${agent} of plugin ${plugin} preloads ${skill}, whose skill.json declares EXPLICIT_ONLY`];
      case 'IMPLICIT':
      case 'UNREADABLE':
        return [];
    }
  });
}

/**
 * Applies the rule to each agent in each plugin that composes it, directly or through a dependency.
 * @param {Catalog} catalog
 * @param {string} sourceRoot
 * @returns {string[]}
 */
export function auditAgentPreloads(catalog, sourceRoot) {
  return catalog.plugins.flatMap(plugin => {
    const refs = [...pluginClosure(catalog, plugin).refs];
    /** @type {ComposedSkills} */
    const composed = new Map(refs.filter(([, ref]) => ref.type === 'SKILL').map(([, ref]) => {
      const facts = loadSkillFacts(path.join(sourceRoot, ref.path));
      return [ref.name, facts.type === 'SKILL_FACTS_LOADED' ? facts.facts.invocation : 'UNREADABLE'];
    }));
    return refs.filter(([, ref]) => ref.type === 'AGENT').flatMap(([id, ref]) => {
      const frontmatter = delimitFrontmatter(catalog.contents.get(id) ?? '');
      switch (frontmatter.type) {
        case 'FRONTMATTER_UNREADABLE':
          return []; // The source validator reports the file.
        case 'FRONTMATTER':
          return preloadIssues(ref.name, readAgentFrontmatter(frontmatter.text).skills, plugin.name, composed)
            .map(issue => `source/plugins/${plugin.directoryName}/plugin.json: ${issue}`);
      }
    });
  });
}
