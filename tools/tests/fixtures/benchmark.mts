// The fields of an execution benchmark that the tests change.
export interface Scenario {
  id: string;
  verifierCommands?: string[];
  requires?: string[];
  absent?: string[];
}

export interface Benchmark {
  scenarios: [Scenario, ...Scenario[]];
  verifiers: { commands: [string, ...string[]]; timeoutSeconds?: Record<string, number> };
}
