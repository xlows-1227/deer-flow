import { createElement } from "react";
import { act, create, type ReactTestRenderer } from "react-test-renderer";
import { beforeEach, expect, test, vi } from "vitest";

const { useQueryMock } = vi.hoisted(() => ({
  useQueryMock: vi.fn((_config: Record<string, unknown>) => ({
    data: undefined,
  })),
}));

vi.mock("@tanstack/react-query", () => ({
  useQuery: useQueryMock,
}));

import { useSandboxFiles } from "@/core/sandbox/hooks";

beforeEach(() => {
  useQueryMock.mockClear();
  (
    globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }
  ).IS_REACT_ACT_ENVIRONMENT = true;
});

async function renderSandboxFiles(threadId: string, enabled = true) {
  let renderer!: ReactTestRenderer;

  function Probe() {
    useSandboxFiles(threadId, enabled);
    return null;
  }

  await act(async () => {
    renderer = create(createElement(Probe));
  });

  return renderer;
}

test("useSandboxFiles does not poll the workspace file list", async () => {
  await renderSandboxFiles("thread-1");

  expect(useQueryMock).toHaveBeenCalledWith(
    expect.objectContaining({
      queryKey: ["sandbox-files", "thread-1"],
      enabled: true,
      staleTime: 60_000,
      refetchOnWindowFocus: false,
      retry: false,
    }),
  );
  expect(useQueryMock.mock.calls[0]?.[0]).not.toHaveProperty("refetchInterval");
});

test("useSandboxFiles stays disabled when the panel is closed", async () => {
  await renderSandboxFiles("thread-1", false);

  expect(useQueryMock.mock.calls[0]?.[0]).toEqual(
    expect.objectContaining({ enabled: false }),
  );
});

test("useSandboxFiles follows the page visibility state", async () => {
  const listeners = new Set<() => void>();
  const documentStub = {
    visibilityState: "visible",
    addEventListener: (_type: string, handler: () => void) => {
      listeners.add(handler);
    },
    removeEventListener: (_type: string, handler: () => void) => {
      listeners.delete(handler);
    },
  };
  vi.stubGlobal("document", documentStub);

  function Probe() {
    useSandboxFiles("thread-1");
    return null;
  }

  try {
    let renderer!: ReactTestRenderer;
    await act(async () => {
      renderer = create(createElement(Probe));
    });

    expect(useQueryMock).toHaveBeenLastCalledWith(
      expect.objectContaining({ enabled: true }),
    );

    await act(async () => {
      documentStub.visibilityState = "hidden";
      for (const listener of listeners) listener();
    });
    expect(useQueryMock).toHaveBeenLastCalledWith(
      expect.objectContaining({ enabled: false }),
    );

    await act(async () => {
      documentStub.visibilityState = "visible";
      for (const listener of listeners) listener();
    });
    expect(useQueryMock).toHaveBeenLastCalledWith(
      expect.objectContaining({ enabled: true }),
    );

    await act(async () => {
      renderer.unmount();
    });
    expect(listeners.size).toBe(0);
  } finally {
    vi.unstubAllGlobals();
  }
});
