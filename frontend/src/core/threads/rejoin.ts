type RunLike = {
  run_id: string;
  status: string;
};

/** The backend answers 409 when a run only exists in the store but has no
 * task on this worker (e.g. a leftover run after a restart). Reconnecting can
 * never succeed, so the run must be treated as finished. */
const RUN_FINISHED_CONFLICT_STATUS = 409;

export const MAX_REJOIN_ATTEMPTS = 5;
const REJOIN_BASE_DELAY_MS = 500;
const REJOIN_MAX_DELAY_MS = 30_000;

export function getErrorStatus(error: unknown): number | undefined {
  if (typeof error !== "object" || error === null) {
    return undefined;
  }
  const direct = Reflect.get(error, "status");
  if (typeof direct === "number") {
    return direct;
  }
  const response = Reflect.get(error, "response");
  if (typeof response === "object" && response !== null) {
    const nested = Reflect.get(response, "status");
    if (typeof nested === "number") {
      return nested;
    }
  }
  return undefined;
}

export function isRunFinishedConflictError(error: unknown): boolean {
  return getErrorStatus(error) === RUN_FINISHED_CONFLICT_STATUS;
}

/** Exponential backoff between rejoin attempts (500ms, 1s, 2s, ... max 30s). */
export function nextRejoinDelayMs(attempt: number): number {
  return Math.min(
    REJOIN_BASE_DELAY_MS * 2 ** Math.max(0, attempt - 1),
    REJOIN_MAX_DELAY_MS,
  );
}

/** 409 is terminal; other errors (network/timeout) may still be retried until
 * the attempt budget is exhausted. */
export function shouldRetryRejoin(error: unknown, attempts: number): boolean {
  if (isRunFinishedConflictError(error)) {
    return false;
  }
  return attempts < MAX_REJOIN_ATTEMPTS;
}

/**
 * Pick an in-flight run to re-attach to after an SSE drop.
 * Returns undefined when the user intentionally stopped, so stop cannot race
 * with the auto-rejoin timer and resume a still-running tool call (e.g. SQL).
 * Runs already marked terminal (e.g. a 409 from joinStream) are excluded so a
 * store-only run is never rejoined again.
 */
export function findRunToRejoin<T extends RunLike>(
  runs: T[],
  options: { suppressRejoin: boolean; excludeRunIds?: ReadonlySet<string> },
): T | undefined {
  if (options.suppressRejoin) {
    return undefined;
  }
  return runs.find(
    (run) =>
      (run.status === "pending" || run.status === "running") &&
      !options.excludeRunIds?.has(run.run_id),
  );
}
