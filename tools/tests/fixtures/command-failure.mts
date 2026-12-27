/** The error that a promisified `execFile` with text output rejects with. */
export interface CommandFailure extends Error {
  code?: number | string;
  stdout: string;
  stderr: string;
}
