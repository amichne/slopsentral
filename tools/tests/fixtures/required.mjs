import assert from 'node:assert/strict';

/**
 * Return a value that the test needs, or fail with its name.
 * @template T
 * @param {T} value
 * @param {string} name
 * @returns {NonNullable<T>}
 */
export function required(value, name) {
  assert.ok(value !== undefined && value !== null, `Missing ${name}`);
  return value;
}

/**
 * Return the entry with this name, or fail with the name.
 * @template {{ name: string }} Item
 * @param {readonly Item[] | undefined} items
 * @param {string} name
 * @returns {Item}
 */
export function named(items, name) {
  return required(items?.find(item => item.name === name), name);
}
