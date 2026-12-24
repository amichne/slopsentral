/**
 * Reports a statement that ignores a discriminated union, such as `Limit.parse(1);`, also after `void`.
 * The compiler accepts that statement, so an unhandled failure stays invisible.
 * An ignored `Map.set` or `Array.push` result is not a discriminated union, so it stays legal.
 */
const CALLS = new Set(["CallExpression", "NewExpression", "TaggedTemplateExpression"]);
const TRANSPARENT = new Set(["AwaitExpression", "ChainExpression", "TSNonNullExpression"]);

/** The call whose result the statement ignores, or `undefined` when the statement uses it. */
function ignoredCall(expression) {
  if (CALLS.has(expression.type)) return expression;
  const discards = expression.type === "UnaryExpression" && expression.operator === "void";
  if (!discards && !TRANSPARENT.has(expression.type)) return undefined;
  return ignoredCall(expression.argument ?? expression.expression);
}

function isDiscriminated(checker, type, node) {
  if (!type.isUnion()) return false;
  const [first, ...rest] = type.types;
  return checker.getPropertiesOfType(first).some(({ name }) => {
    const tags = [first, ...rest].map((member) => {
      const property = member.getProperty(name);
      return property && checker.typeToString(checker.getTypeOfSymbolAtLocation(property, node));
    });
    return new Set(tags).size === tags.length && tags.every((tag) => /^(".*"|-?\d+|true|false)$/.test(tag ?? ""));
  });
}

export default {
  meta: {
    type: "problem",
    schema: [],
    messages: { dropped: "This call drops an outcome. Handle each case of its result." },
  },
  create(context) {
    const services = context.sourceCode.parserServices;
    if (!services?.program) throw new Error("no-dropped-outcome needs types: set parserOptions.projectService");
    const checker = services.program.getTypeChecker();
    return {
      ExpressionStatement(node) {
        const ignored = ignoredCall(node.expression);
        if (!ignored) return;
        const target = services.esTreeNodeToTSNodeMap.get(ignored);
        const result = checker.getTypeAtLocation(target);
        if (isDiscriminated(checker, checker.getAwaitedType(result) ?? result, target)) {
          context.report({ node, messageId: "dropped" });
        }
      },
    };
  },
};
