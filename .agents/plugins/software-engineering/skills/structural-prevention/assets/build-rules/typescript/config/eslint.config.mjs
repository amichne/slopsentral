import tseslint from "typescript-eslint";
import noDroppedOutcome from "./no-dropped-outcome.mjs";

/**
 * The rules read types, so `parserOptions.projectService` must find the tsconfig of each file.
 * `noInlineConfig` makes ESLint ignore `eslint-disable` comments, so source cannot turn a rule off.
 */
export default tseslint.config({
  files: ["**/*.ts", "**/*.tsx", "**/*.mts", "**/*.cts"],
  linterOptions: { noInlineConfig: true },
  languageOptions: {
    parser: tseslint.parser,
    parserOptions: { projectService: true, tsconfigRootDir: process.cwd() },
  },
  plugins: {
    "@typescript-eslint": tseslint.plugin,
    "build-rules": { rules: { "no-dropped-outcome": noDroppedOutcome } },
  },
  rules: {
    "@typescript-eslint/switch-exhaustiveness-check": [
      "error",
      {
        allowDefaultCaseForExhaustiveSwitch: false,
        considerDefaultExhaustiveForUnions: false,
        requireDefaultForNonUnion: false,
      },
    ],
    "@typescript-eslint/no-floating-promises": "error",
    "build-rules/no-dropped-outcome": "error",
    "@typescript-eslint/ban-ts-comment": [
      "error",
      { "ts-check": false, "ts-expect-error": true, "ts-ignore": true, "ts-nocheck": true },
    ],
    "@typescript-eslint/consistent-type-assertions": ["error", { assertionStyle: "never" }],
    "@typescript-eslint/no-explicit-any": "error",
    "@typescript-eslint/no-non-null-assertion": "error",
    "@typescript-eslint/no-unsafe-argument": "error",
    "@typescript-eslint/no-unsafe-assignment": "error",
    "@typescript-eslint/no-unsafe-call": "error",
    "@typescript-eslint/no-unsafe-member-access": "error",
    "@typescript-eslint/no-unsafe-return": "error",
    "@typescript-eslint/no-unused-vars": ["error", { args: "none", caughtErrors: "all" }],
    "no-restricted-syntax": [
      "error",
      { selector: "CatchClause[param=null]", message: "closed-expression: this catch drops its reason." },
    ],
    "no-unsafe-finally": "error",
  },
});
