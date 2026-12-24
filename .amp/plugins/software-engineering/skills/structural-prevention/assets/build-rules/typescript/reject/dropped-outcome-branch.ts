import { Limit } from "./limits.js";

export function drop(ready: boolean): void {
  ready && Limit.parse(1);
}
