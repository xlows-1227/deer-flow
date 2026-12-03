import { expect, test } from "vitest";

import {
  findRunToRejoin,
  getErrorStatus,
  isRunFinishedConflictError,
  MAX_REJOIN_ATTEMPTS,
  nextRejoinDelayMs,
  shouldRetryRejoin,
} from "@/core/threads/rejoin";

test("selects the first pending or running run when rejoin is allowed", () => {
  expect(
    findRunToRejoin(
      [
        { run_id: "done", status: "success" },
        { run_id: "active", status: "running" },
        { run_id: "queued", status: "pending" },
      ],
      { suppressRejoin: false },
    ),
  ).toEqual({ run_id: "active", status: "running" });
});

test("returns undefined when the user intentionally stopped", () => {
  expect(
    findRunToRejoin([{ run_id: "active", status: "running" }], {
      suppressRejoin: true,
    }),
  ).toBeUndefined();
});

test("returns undefined when no run is still active", () => {
  expect(
    findRunToRejoin(
      [
        { run_id: "done", status: "success" },
        { run_id: "stopped", status: "interrupted" },
      ],
      { suppressRejoin: false },
    ),
  ).toBeUndefined();
});

test("never rejoins a run that already returned 409", () => {
  expect(
    findRunToRejoin([{ run_id: "orphan", status: "running" }], {
      suppressRejoin: false,
      excludeRunIds: new Set(["orphan"]),
    }),
  ).toBeUndefined();
});

test("detects the backend 409 conflict in both error shapes", () => {
  expect(getErrorStatus({ status: 409 })).toBe(409);
  expect(getErrorStatus({ response: { status: 409 } })).toBe(409);
  expect(isRunFinishedConflictError({ status: 409 })).toBe(true);
  expect(isRunFinishedConflictError({ response: { status: 409 } })).toBe(true);
  expect(isRunFinishedConflictError(new Error("Failed to fetch"))).toBe(false);
});

test("409 is terminal while a network error keeps retrying", () => {
  const networkError = new Error("Failed to fetch");
  expect(shouldRetryRejoin({ status: 409 }, 0)).toBe(false);
  expect(shouldRetryRejoin(networkError, 0)).toBe(true);
  expect(shouldRetryRejoin(networkError, MAX_REJOIN_ATTEMPTS - 1)).toBe(true);
});

test("retries stop at the attempt cap", () => {
  const networkError = new Error("Failed to fetch");
  expect(shouldRetryRejoin(networkError, MAX_REJOIN_ATTEMPTS)).toBe(false);
  expect(shouldRetryRejoin(networkError, MAX_REJOIN_ATTEMPTS + 3)).toBe(false);
});

test("rejoin delay backs off exponentially and is capped", () => {
  expect(nextRejoinDelayMs(1)).toBe(500);
  expect(nextRejoinDelayMs(2)).toBe(1_000);
  expect(nextRejoinDelayMs(3)).toBe(2_000);
  expect(nextRejoinDelayMs(10)).toBe(30_000);
});
