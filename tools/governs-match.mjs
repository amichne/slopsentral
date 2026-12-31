// The patterns that a `governs` entry may hold, and the search that decides whether one finds a text. Both answers are
// those of `src/xchg/governs.py` at the commit that `tools/xchg.json` pins.
//
// The search never tries a split of the text again. It keeps the set of all positions that the pattern can have reached,
// and passes once over the positions of the text for each character unit, assertion, and alternative of the pattern. Each
// of them takes at least one character of the pattern, except the outermost alternative, so a search visits at most
// (pattern length + 1) × (text length + 1) positions and does constant work at each.
import fs from 'node:fs';

/**
 * `codes[c]` is 1 when the unit takes the character with code `c`. A unit takes from `low` to `high` characters. Greedy
 * and lazy repeats reach the same positions, so the program does not tell them apart.
 * @typedef {{ type: 'UNIT', codes: Uint8Array, low: number, high: number }} Unit
 * @typedef {{ type: 'START' } | { type: 'END' } | { type: 'WORD_EDGE' }} Assertion
 * @typedef {Unit | Assertion | Group} Node
 */
/**
 * An optional group has an empty alternative as well.
 * @typedef {{ type: 'GROUP', branches: Node[][] }} Group
 */
/** @typedef {{ type: 'NOT_PORTABLE', reason: string }} NotPortable */
/**
 * One token of a pattern, under the names of xchg's `token` expression. `text` is all of it.
 * @typedef {{ type: 'ATOM', text: string, atom: string, repeat: string } | { type: 'OPENING', text: string } | { type: 'CLOSING', text: string, repeat: string } | { type: 'BAR', text: string } | { type: 'ASSERTION', text: string, node: Assertion }} Token
 */

/**
 * The portable subset of xchg at the pin; `tools/governs_grammar.py` writes the file.
 * @type {{ portable: string, token: string, unbounded: string, variable: string, printable: string, limits: Record<string, number>, longest: number }}
 */
const grammar = JSON.parse(fs.readFileSync(new URL('governs-grammar.json', import.meta.url), 'utf8'));

/** @param {string} source */
const whole = source => new RegExp(`^(?:${source})$`, 'u');
const portable = whole(grammar.portable);
const printable = whole(grammar.printable);
const unbounded = whole(grammar.unbounded);
const variable = whole(grammar.variable);
const ignoresCase = '(?i)';

// Codes 0 to 127 are ASCII. One more code stands for every other character: no portable syntax tells those apart.
const other = 128;

/**
 * @param {(code: number) => boolean} holds
 * @returns {Uint8Array}
 */
const codesWhere = holds => Uint8Array.from({ length: other + 1 }, (_, code) => holds(code) ? 1 : 0);
/** @param {string} characters */
const codesOf = characters => codesWhere(code => code < other && characters.includes(String.fromCharCode(code)));
/** @param {Uint8Array} codes */
const complement = codes => codes.map(held => 1 - held);

const digit = codesOf('0123456789');
const word = codesOf('0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz');
const space = codesOf(' \t\n\r\f\v');
// `.` means this outside a class only. In a class it is a literal.
const anyExceptNewline = complement(codesOf('\n'));
/** @type {ReadonlyMap<string, Uint8Array>} */
const shorthands = new Map([
  ['\\d', digit], ['\\D', complement(digit)],
  ['\\w', word], ['\\W', complement(word)],
  ['\\s', space], ['\\S', complement(space)],
]);
/** @type {ReadonlyMap<string, string>} */
const controls = new Map([['\\n', '\n'], ['\\r', '\r'], ['\\t', '\t']]);

/**
 * The code of a literal, which is one character or an escape.
 * @param {string} spelling
 */
const literal = spelling => (controls.get(spelling) ?? spelling.slice(-1)).charCodeAt(0);

/**
 * @param {string} spelling
 * @returns {Assertion}
 */
function assertionOf(spelling) {
  switch (spelling) {
    case '^':
      return { type: 'START' };
    case '$':
      return { type: 'END' };
    case '\\b':
      return { type: 'WORD_EDGE' };
    default:
      throw new Error(`UNKNOWN_ASSERTION: tools/governs-grammar.json allows \`${spelling}\`, which the search cannot decide`);
  }
}

/**
 * The tokens of `source` up to the first construct that no token of the grammar covers.
 * @param {string} source
 * @returns {Token[]}
 */
function tokensOf(source) {
  return [...source.matchAll(new RegExp(grammar.token, 'guy'))].map(([text, atom, repeat = '', opening, closing, closingRepeat = '', bar]) => {
    if (atom !== undefined) return { type: 'ATOM', text, atom, repeat };
    if (opening !== undefined) return { type: 'OPENING', text };
    if (closing !== undefined) return { type: 'CLOSING', text, repeat: closingRepeat };
    if (bar !== undefined) return { type: 'BAR', text };
    return { type: 'ASSERTION', text, node: assertionOf(text) };
  });
}

/**
 * How many of each limited construct the tokens have, under the names that xchg gives them.
 * @param {readonly Token[]} tokens
 * @returns {ReadonlyMap<string, number>}
 */
function constructCounts(tokens) {
  const repeats = tokens.flatMap(token => 'repeat' in token ? [token.repeat] : []);
  let outline = tokens.map(({ type }) => type === 'OPENING' ? '(' : type === 'CLOSING' ? ')' : type === 'BAR' ? '|' : '').join('');
  const bars = outline.split('|').length - 1;
  for (let before = ''; before !== outline;) {
    before = outline;
    outline = outline.replace(/\([^()|]*\)/gu, '');
  }
  return new Map([
    ['unbounded repeats', repeats.filter(repeat => unbounded.test(repeat)).length],
    ['other variable quantifiers', repeats.filter(repeat => variable.test(repeat)).length],
    ['groups with alternatives', outline.split('(').length - 1],
    ['alternation bars', bars],
  ]);
}

/**
 * The text of a pattern from the first construct that no token of the grammar covers. A repeat that is not allowed
 * there, or the `?` of a special group, is shown with the token before it.
 * @param {string} source
 * @param {readonly Token[]} tokens
 */
function unsupportedConstruct(source, tokens) {
  const rest = source.slice(tokens.reduce((length, { text }) => length + text.length, 0));
  return /^[*+?{]/u.test(rest) ? `${tokens.at(-1)?.text ?? ''}${rest}` : rest;
}

/**
 * @param {string} repeat
 * @returns {{ low: number, high: number }} `high` is less than `low` in a reversed count
 */
function boundsOf(repeat) {
  switch (repeat.charAt(0)) {
    case '':
      return { low: 1, high: 1 };
    case '*':
      return { low: 0, high: Infinity };
    case '+':
      return { low: 1, high: Infinity };
    case '?':
      return { low: 0, high: 1 };
    case '{': {
      const [low = '', high] = repeat.slice(1, repeat.indexOf('}')).split(',');
      return { low: Number(low), high: high === undefined ? Number(low) : high === '' ? Infinity : Number(high) };
    }
    default:
      throw new Error(`UNKNOWN_REPEAT: tools/governs-grammar.json allows \`${repeat}\`, which the search cannot decide`);
  }
}

/**
 * The characters between the brackets of a class that the grammar accepts, or `undefined` when a range is reversed.
 * @param {string} body
 * @returns {Uint8Array | undefined}
 */
function classCodes(body) {
  const codes = codesOf('');
  for (const [, shorthand, first = '', last = first] of body.matchAll(/(\\[dDwWsS])|(\\?.)(?:-(\\?.))?/gu)) {
    if (shorthand !== undefined) {
      shorthands.get(shorthand)?.forEach((held, code) => { if (held) codes[code] = 1; });
      continue;
    }
    if (literal(last) < literal(first)) return undefined;
    codes.fill(1, literal(first), literal(last) + 1);
  }
  return codes;
}

/**
 * The characters that an atom takes, or `undefined` when it has a reversed range. As in xchg, case folding comes before
 * the negation of a class.
 * @param {string} atom
 * @param {boolean} folded
 * @returns {Uint8Array | undefined}
 */
function atomCodes(atom, folded) {
  const negated = atom.startsWith('[^');
  const stated = atom.startsWith('[') ? classCodes(atom.slice(negated ? 2 : 1, -1))
    : atom === '.' ? anyExceptNewline
    : shorthands.get(atom) ?? codesWhere(code => code === literal(atom));
  if (stated === undefined) return undefined;
  const codes = folded ? foldCase(stated) : stated;
  return negated ? complement(codes) : codes;
}

/** @param {Uint8Array} codes */
function foldCase(codes) {
  return codesWhere(code => {
    const letter = code < other && /^[a-z]$/iu.test(String.fromCharCode(code));
    // The two cases of an ASCII letter differ in this bit.
    return codes[code] === 1 || (letter && codes[code ^ 0x20] === 1);
  });
}

/**
 * The structure of the tokens as one group around all of them, or `undefined` when a group does not close or open, or a
 * range or a count is reversed.
 * @param {readonly Token[]} tokens
 * @param {boolean} folded
 * @returns {Group | undefined}
 */
function groupOf(tokens, folded) {
  /** @type {Node[]} */
  let branch = [];
  /** @type {Group} */
  let group = { type: 'GROUP', branches: [branch] };
  /** @type {{ group: Group, branch: Node[] }[]} */
  const outer = [];
  for (const token of tokens) {
    switch (token.type) {
      case 'ATOM': {
        const codes = atomCodes(token.atom, folded);
        const { low, high } = boundsOf(token.repeat);
        if (codes === undefined || high < low) return undefined;
        branch.push({ type: 'UNIT', codes, low, high });
        break;
      }
      case 'ASSERTION':
        branch.push(token.node);
        break;
      case 'BAR':
        branch = [];
        group.branches.push(branch);
        break;
      case 'OPENING':
        outer.push({ group, branch });
        branch = [];
        group = { type: 'GROUP', branches: [branch] };
        break;
      case 'CLOSING': {
        const around = outer.pop();
        if (around === undefined) return undefined;
        if (token.repeat !== '') group.branches.push([]);
        around.branch.push(group);
        ({ group, branch } = around);
        break;
      }
    }
  }
  return outer.length === 0 ? group : undefined;
}

/**
 * One text and the positions of it. A set of positions holds 1 at `i` when it has the place before character `i`.
 */
class Subject {
  /** How many positions the search visited. */
  visits = 0;
  /** @type {readonly number[]} */
  #codes;

  /** @param {string} text */
  constructor(text) {
    this.#codes = Array.from(text, character => Math.min(character.codePointAt(0) ?? other, other));
  }

  /** @returns {Uint8Array} */
  everywhere() {
    return new Uint8Array(this.#codes.length + 1).fill(1);
  }

  /**
   * Every position where a match of `node` can end if it starts at one of `starts`.
   * @param {Node} node
   * @param {Uint8Array} starts
   * @returns {Uint8Array}
   */
  after(node, starts) {
    switch (node.type) {
      case 'GROUP': {
        const ends = new Uint8Array(starts.length);
        for (const branch of node.branches) {
          const reached = branch.reduce((from, next) => this.after(next, from), starts);
          this.#visit(position => { if (reached[position]) ends[position] = 1; });
        }
        return ends;
      }
      case 'UNIT':
        return this.#afterUnit(node, starts);
      case 'START':
        return this.#keep(starts, position => position === 0);
      case 'END': {
        const end = this.#codes.length;
        const last = this.#codes[end - 1] === literal('\\n') ? end - 1 : end;
        return this.#keep(starts, position => position >= last);
      }
      case 'WORD_EDGE':
        return this.#keep(starts, position => this.#isWord(position - 1) !== this.#isWord(position));
    }
  }

  /**
   * A unit can end at a position when the nearest start that is at least `low` characters back is at most `high` back,
   * and `codes` holds every character between them.
   * @param {Unit} unit
   * @param {Uint8Array} starts
   */
  #afterUnit({ codes, low, high }, starts) {
    const ends = new Uint8Array(starts.length);
    let run = 0;
    let start = -1;
    this.#visit(position => {
      if (position > 0 && !codes[this.#codes[position - 1] ?? other]) run = position;
      if (starts[position - low]) start = position - low;
      if (start >= run && start >= position - high) ends[position] = 1;
    });
    return ends;
  }

  /**
   * @param {Uint8Array} starts
   * @param {(position: number) => boolean} holds
   */
  #keep(starts, holds) {
    const kept = new Uint8Array(starts.length);
    this.#visit(position => { if (starts[position] && holds(position)) kept[position] = 1; });
    return kept;
  }

  /** @param {number} index */
  #isWord(index) {
    return word[this.#codes[index] ?? other] === 1;
  }

  /** @param {(position: number) => void} step */
  #visit(step) {
    for (let position = 0; position <= this.#codes.length; position += 1) {
      this.visits += 1;
      step(position);
    }
  }
}

/** A pattern of the portable subset. Only `parse` makes one, so no search can take an unchecked text as its pattern. */
export class GovernedPattern {
  /** @type {Group} */
  #program;

  /**
   * @private
   * @param {Group} program
   */
  constructor(program) {
    this.#program = program;
  }

  /**
   * @param {string} source
   * @returns {{ type: 'PATTERN', pattern: GovernedPattern } | NotPortable}
   */
  static parse(source) {
    /** @type {(reason: string) => NotPortable} */
    const rejected = reason => ({ type: 'NOT_PORTABLE', reason });
    if (source.length > grammar.longest) return rejected(`is longer than ${grammar.longest} characters`);
    const folded = source.startsWith(ignoresCase);
    const body = folded ? source.slice(ignoresCase.length) : source;
    const tokens = tokensOf(body);
    if (!portable.test(source)) return rejected(`leaves the portable subset of xchg at \`${unsupportedConstruct(body, tokens)}\``);
    const counts = constructCounts(tokens);
    for (const [construct, limit] of Object.entries(grammar.limits)) {
      const count = counts.get(construct);
      if (count === undefined) throw new Error(`tools/governs-grammar.json limits ${construct}, which the validator cannot count`);
      if (count > limit) return rejected(`has ${count} ${construct}; the portable subset of xchg allows ${limit}`);
    }
    const program = groupOf(tokens, folded);
    return program === undefined ? rejected('is not a regular expression')
      : { type: 'PATTERN', pattern: new GovernedPattern(program) };
  }

  /**
   * Searches anywhere in `text`. `visits` counts the positions that the search visited; the head of this file has its bound.
   * @param {string} text
   * @returns {{ found: boolean, visits: number }}
   */
  search(text) {
    const subject = new Subject(text);
    const found = subject.after(this.#program, subject.everywhere()).includes(1);
    return { found, visits: subject.visits };
  }
}

/**
 * Why xchg refuses the text of an example, or `undefined` when its pattern decides.
 * @param {string} example
 * @returns {string | undefined}
 */
export function exampleTextProblem(example) {
  if (example.length > grammar.longest) return `is longer than ${grammar.longest} characters`;
  return printable.test(example) ? undefined : 'is not one line of printable ASCII';
}
