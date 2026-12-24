import ts from "typescript";

/**
 * Reports code that ignores a discriminated union, such as `Limit.parse(1);` or `ready && Limit.parse(1);`.
 * The compiler accepts that code, so an unhandled failure stays invisible.
 * An ignored `Map.set` or `Array.push` result is not a discriminated union, so it stays legal.
 */
const CALLS = new Set(["CallExpression", "NewExpression", "TaggedTemplateExpression"]);

/** The calls whose results are ignored when the value of `expression` is ignored. */
function ignoredCalls(expression) {
  if (CALLS.has(expression.type)) return [expression];
  switch (expression.type) {
    case "UnaryExpression":
    case "AwaitExpression":
      return ignoredCalls(expression.argument);
    case "ChainExpression":
    case "TSNonNullExpression":
    case "TSSatisfiesExpression":
      return ignoredCalls(expression.expression);
    case "LogicalExpression":
      return ignoredCalls(expression.right);
    case "ConditionalExpression":
      return [expression.consequent, expression.alternate].flatMap(ignoredCalls);
    case "SequenceExpression":
      return expression.expressions.slice(-1).flatMap(ignoredCalls);
    default:
      return [];
  }
}

/** Some property has one unit type in each member, such as a string literal or an enum member, and not always the same. */
function isDiscriminated(checker, type, node) {
  if (!type.isUnion()) return false;
  const [first] = type.types;
  return checker.getPropertiesOfType(first).some(({ name }) => {
    const tags = type.types.map((member) => {
      const property = member.getProperty(name);
      return property && checker.getTypeOfSymbolAtLocation(property, node);
    });
    return new Set(tags).size > 1 && tags.every((tag) => tag && (tag.flags & ts.TypeFlags.Unit) !== 0);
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

    function ignore(expression) {
      for (const node of ignoredCalls(expression)) {
        const target = services.esTreeNodeToTSNodeMap.get(node);
        const result = checker.getTypeAtLocation(target);
        const outcome = checker.getNonNullableType(checker.getAwaitedType(result) ?? result);
        if (isDiscriminated(checker, outcome, target)) context.report({ node, messageId: "dropped" });
      }
    }

    /** The caller of a `() => void` callback cannot see what the callback returns. */
    function returnsVoid(arrow) {
      const expected = checker.getContextualType(services.esTreeNodeToTSNodeMap.get(arrow));
      const signatures = expected ? checker.getNonNullableType(expected).getCallSignatures() : [];
      return signatures.some((signature) => (signature.getReturnType().flags & ts.TypeFlags.Void) !== 0);
    }

    return {
      ExpressionStatement: ({ expression }) => ignore(expression),
      SequenceExpression: ({ expressions }) => expressions.slice(0, -1).forEach(ignore),
      ForStatement: ({ init, update }) => [init, update].filter(Boolean).forEach(ignore),
      ArrowFunctionExpression(arrow) {
        if (arrow.body.type !== "BlockStatement" && returnsVoid(arrow)) ignore(arrow.body);
      },
    };
  },
};
