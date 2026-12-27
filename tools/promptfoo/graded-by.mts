import type { GradingResult } from "promptfoo";

type Grader = (output: unknown) => GradingResult;

/** One deterministic check that keeps its own type, so a test can call the grader of a row. */
export function gradedBy(metric: string, value: Grader): [{ type: "javascript"; metric: string; value: Grader }] {
  return [{ type: "javascript", metric, value }];
}
