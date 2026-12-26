/**
 * The rules for source that must have no effects.
 *
 * `tsconfig.pure.json` does most of the work: without the DOM and Node types, the compiler does not
 * know `fetch`, `process`, timers or `node:fs`. The language itself still gives a clock, random
 * values and code from text, so these rules reject them.
 *
 * @param {string[]} files the globs of the source without effects
 */
export default function pure(files) {
  const time = "effects-at-edges: take the time as a parameter.";
  return {
    files,
    rules: {
      "no-restricted-globals": [
        "error",
        { name: "Date", message: time },
        { name: "eval", message: "effects-at-edges: name the code." },
        { name: "Function", message: "effects-at-edges: name the code." },
        { name: "globalThis", message: "effects-at-edges: name the value." },
      ],
      "no-restricted-properties": [
        "error",
        { object: "Math", property: "random", message: "effects-at-edges: take the random value as a parameter." },
      ],
      "no-restricted-syntax": [
        "error",
        { selector: "ImportExpression", message: "effects-at-edges: use a static import." },
        { selector: "CatchClause[param=null]", message: "closed-expression: this catch drops its reason." },
      ],
    },
  };
}
