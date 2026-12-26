import buildRules from "./config/eslint.config.mjs";
import pure from "./config/pure.mjs";

export default [...buildRules, pure(["core/**/*.ts"])];
