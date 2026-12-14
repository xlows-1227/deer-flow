import { createElement } from "react";
import { act, create, type ReactTestRenderer } from "react-test-renderer";
import { afterEach, beforeAll, beforeEach, expect, test, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  joinStream: vi.fn(),
  runsList: vi.fn(),
  stop: vi.fn(),
  invalidateQueries: vi.fn(),
  setQueriesData: vi.fn(),
  optionsRef: { current: null as Record<string, unknown> | null },
}));

vi.mock("@langchain/langgraph-sdk/react", async () => {
  const React = await import("react");
  return {
    useStream: (options: Record<string, unknown>) => {
      mocks.optionsRef.current = options;
      const [isLoading, setIsLoading] = React.useState(false);
      return React.useMemo(
        () => ({
          messages: [],
          isLoading,
          values: {},
          stop: async () => {
            mocks.stop();
            setIsLoading(false);
          },
          joinStream: async (runId: string) => {
            setIsLoading(true);
            // Yield once so React commits isLoading=true (as the real SDK
            // does) before the join settles; otherwise true→false batches
            // into a single render and the rejoin effect never re-runs.
            await new Promise((resolve) =>
              (globalThis as unknown as { window: Window }).window.setTimeout(
                resolve,
                700,
              ),
            );
            try {
              await mocks.joinStream(runId);
            } finally {
              setIsLoading(false);
            }
          },
        }),
        [isLoading],
      );
    },
  };
});

vi.mock("@tanstack/react-query", () => ({
  useQuery: vi.fn(),
  useMutation: vi.fn(),
  useQueryClient: () => ({
    invalidateQueries: mocks.invalidateQueries,
    setQueriesData: mocks.setQueriesData,
  }),
}));

vi.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({ t: new Proxy({}, { get: () => () => "" }) }),
}));

vi.mock("@/core/api", () => ({
  getAPIClient: () => ({
    runs: { list: mocks.runsList },
    threads: { update: vi.fn() },
  }),
}));
vi.mock("@/core/api/fetcher", () => ({ fetch: vi.fn() }));
vi.mock("@/core/config", () => ({ getBackendBaseURL: () => "" }));
vi.mock("@/core/messages/utils", () => ({
  getMessageTimestamp: () => undefined,
}));
vi.mock("@/core/sandbox", () => ({
  sandboxFilesQueryKey: (threadId: string) => ["sandbox-files", threadId],
}));
vi.mock("@/core/tasks/context", () => ({ useUpdateSubtask: () => vi.fn() }));
vi.mock("@/core/uploads", () => ({
  promptInputFilePartToFile: vi.fn(),
  uploadFiles: vi.fn(),
}));
vi.mock("@/core/threads/api", () => ({ fetchThreadTokenUsage: vi.fn() }));
vi.mock("@/core/threads/query", () => ({
  fetchRunMessages: vi.fn(),
  findLatestUnloadedRunIndex: () => -1,
  mergeLoadedRunMessages: () => [],
  sortRunsChronologically: (runs: unknown[]) => runs,
  useThreadRuns: () => ({ data: [] }),
  withMessageTimestamp: (message: unknown) => message,
  useThreadHistory: () => ({
    messages: [],
    hasMore: false,
    loadMore: vi.fn(),
    loading: false,
    appendMessages: vi.fn(),
  }),
}));
vi.mock("@/core/threads/merge", () => ({
  dedupeMessagesByIdentity: (messages: unknown[]) => messages,
  getHumanMessageVisibilityKeys: () => [],
  getMessagesAfterBaseline: () => [],
  getVisibleOptimisticMessagesForServerMessages: () => [],
  hasServerReplacementForOptimisticHuman: () => false,
  messageIdentity: (message: { id?: string }) => message.id ?? "",
  mergeMessages: (_history: unknown, messages: unknown[]) => messages,
  normalizeHumanMessageText: (message: { content?: unknown }) =>
    typeof message.content === "string" ? message.content : "",
}));
vi.mock("sonner", () => {
  const toast = Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn() });
  return { toast };
});

import { useThreadStream } from "@/core/threads/hooks";
import { MAX_REJOIN_ATTEMPTS } from "@/core/threads/rejoin";

const memoryStorage = new Map<string, string>();
const sessionStorageStub = {
  getItem: (key: string) => memoryStorage.get(key) ?? null,
  setItem: (key: string, value: string) => void memoryStorage.set(key, value),
  removeItem: (key: string) => void memoryStorage.delete(key),
  clear: () => memoryStorage.clear(),
};

beforeAll(() => {
  (
    globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }
  ).IS_REACT_ACT_ENVIRONMENT = true;
  (globalThis as unknown as { window: unknown }).window = {
    setTimeout: (handler: () => void, timeout?: number) =>
      setTimeout(handler, timeout),
    clearTimeout: (handle?: ReturnType<typeof setTimeout>) =>
      clearTimeout(handle),
    setInterval: (handler: () => void, timeout?: number) =>
      setInterval(handler, timeout),
    clearInterval: (handle?: ReturnType<typeof setInterval>) =>
      clearInterval(handle),
    requestAnimationFrame: (callback: () => void) => setTimeout(callback, 0),
    sessionStorage: sessionStorageStub,
  };
});

beforeEach(() => {
  vi.useFakeTimers();
  mocks.joinStream.mockReset();
  mocks.runsList.mockReset();
  mocks.stop.mockReset();
  mocks.invalidateQueries.mockReset();
  memoryStorage.clear();
  // Suppress the one-shot scheduled-task auto-join effect so these tests only
  // exercise the rejoin/backoff path.
  memoryStorage.set("lg:stream:thread-1", "run-1");
  mocks.runsList.mockResolvedValue([{ run_id: "run-1", status: "running" }]);
});

afterEach(() => {
  vi.useRealTimers();
});

async function renderThreadHook() {
  let renderer!: ReactTestRenderer;
  function Probe() {
    const { thread } = useThreadStream({
      threadId: "thread-1",
      context: {} as never,
    });
    return createElement("span", null, String(thread.isLoading));
  }
  await act(async () => {
    renderer = create(createElement(Probe));
  });
  return renderer;
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

/**
 * Advance in small steps so React commits the mock's isLoading=true render
 * before the join settles; a single large advance would batch true→false and
 * the rejoin effect (which depends on isLoading) would never re-run.
 */
async function advanceSteps(totalMs: number, stepMs = 800) {
  for (let elapsed = 0; elapsed < totalMs; elapsed += stepMs) {
    await advance(stepMs);
  }
}

test("409 stops the spinner and never reconnects", async () => {
  mocks.joinStream.mockRejectedValue(
    Object.assign(new Error("HTTP 409: run not found in the store"), {
      status: 409,
    }),
  );

  const renderer = await renderThreadHook();
  await advance(2_000);

  expect(mocks.joinStream).toHaveBeenCalledTimes(1);
  expect(mocks.runsList).toHaveBeenCalledTimes(1);
  expect(mocks.stop).toHaveBeenCalled();
  // The spinner (thread.isLoading) is off after the terminal 409.
  expect(renderer.root.findByType("span").props.children).toBe("false");

  const joinCallsAfterConflict = mocks.joinStream.mock.calls.length;
  const listCallsAfterConflict = mocks.runsList.mock.calls.length;

  // A long idle window must not trigger any further list→join rounds.
  await advance(120_000);

  expect(mocks.joinStream).toHaveBeenCalledTimes(joinCallsAfterConflict);
  expect(mocks.runsList).toHaveBeenCalledTimes(listCallsAfterConflict);
});

test("network errors keep retrying", async () => {
  mocks.joinStream.mockRejectedValue(new Error("Failed to fetch"));

  await renderThreadHook();
  await advanceSteps(20_000);

  expect(mocks.joinStream.mock.calls.length).toBeGreaterThan(1);
});

test("reconnect attempts stop at the cap", async () => {
  mocks.joinStream.mockRejectedValue(new Error("Failed to fetch"));

  await renderThreadHook();
  await advanceSteps(60_000);

  expect(mocks.joinStream).toHaveBeenCalledTimes(MAX_REJOIN_ATTEMPTS);
  expect(mocks.runsList).toHaveBeenCalledTimes(MAX_REJOIN_ATTEMPTS);
  expect(mocks.stop).toHaveBeenCalled();
});
