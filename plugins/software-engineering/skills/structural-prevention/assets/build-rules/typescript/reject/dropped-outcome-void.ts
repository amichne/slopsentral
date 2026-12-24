import { Limit } from "./limits.js";

export function discarded(): void {
  void Limit.parse(1);
}
