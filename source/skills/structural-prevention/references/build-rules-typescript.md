# Build rules: TypeScript settings

Use this to close the gaps that the [build rules](build-rules.md) probe finds in a
TypeScript build. Paths start at [the assets](../assets/build-rules/rules.json) directory,
except `scripts/`, which starts at the skill directory.

- Extend `typescript/config/tsconfig.json`.
- Put the ESLint files and their lock in a directory of their own, such as
  `config/build-rules`. That directory has its own TypeScript version, because
  the ESLint parser does not support TypeScript 7. From the root, run
  `npm ci --prefix config/build-rules`, then
  `config/build-rules/node_modules/.bin/eslint --config config/build-rules/eslint.config.mjs src`.
