import { admit, type Admission } from "../core/quota.js";
import type { WindowRecord } from "./generated/window-record.js";

/** Only this directory can read the clock. The writer in Python owns the shape of `record`. */
export function admitNow(record: WindowRecord): Admission {
  return admit({ startedAt: record.started_at, length: record.length }, Date.now());
}
