import ts from "typescript";

/** @typedef {import("@typescript-eslint/utils").TSESTree.Node} Node */

/**
 * Reports code that ignores a discriminated union, such as `Limit.parse(1);` or `ready && Limit.parse(1);`.
 * The compiler accepts that code, so an unhandled failure stays invisible.
 * An ignored `Map.set` or `Array.push` result is not a discriminated union, so it stays legal.
 */
/** @type {ReadonlySet<string>} */
const CALLS = new Set(["CallExpression", "NewExpression", "TaggedTemplateExpression"]);

/** @type {ReadonlySet<string>} */
const CALLBACKS = new Set(["ArrowFunctionExpression", "FunctionExpression"]);
/** @type {ReadonlySet<string>} */
const FUNCTIONS = new Set([...CALLBACKS, "FunctionDeclaration"]);

/**
 * A `return` is legal only in a function, so the search ends.
 * @param {Node | undefined} node
 * @returns {Node}
 */
function enclosingFunction(node) {
  if (!node) throw new Error("no-dropped-outcome found a return outside a function");
  return FUNCTIONS.has(node.type) ? node : enclosingFunction(node.parent);
}

/**
 * The calls whose results are ignored when the value of `expression` is ignored.
 * @param {Node} expression
 * @returns {Node[]}
 */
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

/**
 * Some property has one unit type in each member, such as a string literal or an enum member, and not always the same.
 * @param {ts.TypeChecker} checker
 * @param {ts.Type} type
 * @param {ts.Node} node
 */
function isDiscriminated(checker, type, node) {
  if (!type.isUnion()) return false;
  const [first] = type.types;
  return first !== undefined && checker.getPropertiesOfType(first).some(({ name }) => {
    const tags = type.types.map((member) => {
      const property = member.getProperty(name);
      return property && checker.getTypeOfSymbolAtLocation(property, node);
    });
    return new Set(tags).size > 1 && tags.every((tag) => tag && (tag.flags & ts.TypeFlags.Unit) !== 0);
  });
}

/** @type {import("@typescript-eslint/utils").TSESLint.RuleModule<"dropped">} */
export default {
  meta: {
    type: "problem",
    schema: [],
    messages: { dropped: "This call drops an outcome. Handle each case of its result." },
  },
  create(context) {
    const { program, esTreeNodeToTSNodeMap } = context.sourceCode.parserServices ?? {};
    if (!program || !esTreeNodeToTSNodeMap) throw new Error("no-dropped-outcome needs types: set parserOptions.projectService");
    const nodes = esTreeNodeToTSNodeMap;
    const checker = program.getTypeChecker();

    /** @param {Node} expression */
    function ignore(expression) {
      for (const node of ignoredCalls(expression)) {
        const target = nodes.get(node);
        const result = checker.getTypeAtLocation(target);
        const outcome = checker.getNonNullableType(checker.getAwaitedType(result) ?? result);
        if (isDiscriminated(checker, outcome, target)) context.report({ node, messageId: "dropped" });
      }
    }

    /**
     * The type that the context of a callback, or of a method in an object literal, declares for it.
     * @param {ts.Node} target
     */
    function expectedType(target) {
      if (ts.isExpression(target)) return checker.getContextualType(target);
      if (!ts.isMethodDeclaration(target) || !ts.isObjectLiteralExpression(target.parent)) return undefined;
      const owner = checker.getContextualType(target.parent);
      const method = owner && checker.getNonNullableType(owner).getProperty(target.name.getText());
      return method && checker.getTypeOfSymbolAtLocation(method, target);
    }

    /**
     * The caller of a `() => void` callback cannot see what the callback returns.
     * @param {Node} callback
     */
    function isVoidCallback(callback) {
      if (!CALLBACKS.has(callback.type)) return false;
      const target = nodes.get(callback);
      const expected = expectedType(target);
      const signatures = expected ? checker.getNonNullableType(expected).getCallSignatures() : [];
      return signatures.some((signature) => (signature.getReturnType().flags & ts.TypeFlags.Void) !== 0);
    }

    return {
      ExpressionStatement: ({ expression }) => ignore(expression),
      SequenceExpression: ({ expressions }) => expressions.slice(0, -1).forEach(ignore),
      ForStatement: ({ init, update }) => [init, update].forEach((part) => part && ignore(part)),
      ArrowFunctionExpression(arrow) {
        if (arrow.body.type !== "BlockStatement" && isVoidCallback(arrow)) ignore(arrow.body);
      },
      ReturnStatement(node) {
        if (node.argument && isVoidCallback(enclosingFunction(node))) ignore(node.argument);
      },
    };
  },
};
