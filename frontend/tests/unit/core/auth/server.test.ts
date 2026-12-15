import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { STATIC_WEBSITE_USER } from "@/core/auth/static-user";

const cookieState = vi.hoisted(() => ({
  value: null as { name: string; value: string } | null,
}));

vi.mock("next/headers", () => ({
  cookies: vi.fn(async () => ({
    get: (name: string) =>
      cookieState.value?.name === name ? cookieState.value : undefined,
  })),
}));

const ENV_KEYS = [
  "DEER_FLOW_AUTH_DISABLED",
  "DEER_FLOW_INTERNAL_GATEWAY_BASE_URL",
  "NEXT_PUBLIC_STATIC_WEBSITE_ONLY",
] as const;

type EnvSnapshot = Partial<
  Record<(typeof ENV_KEYS)[number], string | undefined>
>;

function snapshotEnv(): EnvSnapshot {
  const snapshot: EnvSnapshot = {};
  for (const key of ENV_KEYS) {
    snapshot[key] = process.env[key];
  }
  return snapshot;
}

function setEnv(key: (typeof ENV_KEYS)[number], value: string | undefined) {
  const env = process.env as Record<string, string | undefined>;
  if (value === undefined) {
    delete env[key];
  } else {
    env[key] = value;
  }
}

function restoreEnv(snapshot: EnvSnapshot) {
  for (const key of ENV_KEYS) {
    setEnv(key, snapshot[key]);
  }
}

async function loadFreshServerAuth() {
  vi.resetModules();
  return await import("@/core/auth/server");
}

const USER_RESPONSE = {
  id: "u1",
  email: "u1@test.local",
  system_role: "admin" as const,
};

describe("getServerSideUser", () => {
  let saved: EnvSnapshot;

  beforeEach(() => {
    saved = snapshotEnv();
    setEnv("DEER_FLOW_AUTH_DISABLED", undefined);
    setEnv("NEXT_PUBLIC_STATIC_WEBSITE_ONLY", undefined);
    setEnv("DEER_FLOW_INTERNAL_GATEWAY_BASE_URL", "http://gateway.test");
    cookieState.value = null;
    vi.spyOn(console, "error").mockImplementation(() => undefined);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    vi.useRealTimers();
    cookieState.value = null;
    restoreEnv(saved);
  });

  test("bypasses gateway auth in static website mode", async () => {
    setEnv("NEXT_PUBLIC_STATIC_WEBSITE_ONLY", "true");
    const fetchSpy = vi.fn(() => {
      throw new Error("fetch should not be called in static website mode");
    });
    vi.stubGlobal("fetch", fetchSpy);

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "authenticated",
      user: STATIC_WEBSITE_USER,
    });
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  test("retries once before giving up on an unreachable gateway", async () => {
    const fetchSpy = vi
      .fn()
      .mockRejectedValueOnce(new Error("ECONNREFUSED"))
      .mockResolvedValueOnce(Response.json(USER_RESPONSE));
    vi.stubGlobal("fetch", fetchSpy);
    cookieState.value = { name: "access_token", value: "token" };

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "authenticated",
      user: { ...USER_RESPONSE, needs_setup: false },
    });
    expect(fetchSpy).toHaveBeenCalledTimes(2);
  });

  test("aborts a hanging gateway after ~1.5s and retries once", async () => {
    vi.useFakeTimers();
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url: string, init?: RequestInit) =>
          new Promise((_resolve, reject) => {
            init?.signal?.addEventListener("abort", () =>
              reject(new DOMException("The operation was aborted.", "AbortError")),
            );
          }),
      ),
    );
    cookieState.value = { name: "access_token", value: "token" };

    const { getServerSideUser } = await loadFreshServerAuth();

    let result: Awaited<ReturnType<typeof getServerSideUser>> | undefined;
    void getServerSideUser().then((value) => {
      result = value;
    });

    // First attempt is still waiting on the default 5s timeout window.
    await vi.advanceTimersByTimeAsync(1_400);
    expect(result).toBeUndefined();

    // Aborted at ~1.5s, then the retry backoff keeps the promise pending.
    await vi.advanceTimersByTimeAsync(1_100);
    expect(result).toBeUndefined();

    // Second attempt aborted at ~3.15s — well below 2 × 5s.
    await vi.advanceTimersByTimeAsync(1_000);
    expect(result).toEqual({ tag: "gateway_unavailable" });
  });

  test("treats 5xx as unreachable and negative-caches it", async () => {
    const fetchSpy = vi.fn(async () => new Response("boom", { status: 503 }));
    vi.stubGlobal("fetch", fetchSpy);
    cookieState.value = { name: "access_token", value: "token" };

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "gateway_unavailable",
    });
    await expect(getServerSideUser()).resolves.toEqual({
      tag: "gateway_unavailable",
    });
    // One request = one retry (2 fetches); the second request short-circuits.
    expect(fetchSpy).toHaveBeenCalledTimes(2);
  });

  test("does not cache 401/403 responses", async () => {
    const fetchSpy = vi.fn(async () => new Response(null, { status: 401 }));
    vi.stubGlobal("fetch", fetchSpy);
    cookieState.value = { name: "access_token", value: "token" };

    const { getServerSideUser } = await loadFreshServerAuth();

    await expect(getServerSideUser()).resolves.toEqual({
      tag: "unauthenticated",
    });
    await expect(getServerSideUser()).resolves.toEqual({
      tag: "unauthenticated",
    });
    expect(fetchSpy).toHaveBeenCalledTimes(2);

    fetchSpy.mockResolvedValue(new Response(null, { status: 403 }));
    await expect(getServerSideUser()).resolves.toEqual({
      tag: "unauthenticated",
    });
    expect(fetchSpy).toHaveBeenCalledTimes(3);
  });

  test("recovers once the negative-cache TTL elapses", async () => {
    vi.useFakeTimers();
    const fetchSpy = vi
      .fn()
      .mockResolvedValueOnce(new Response("boom", { status: 503 }))
      .mockResolvedValueOnce(new Response("boom", { status: 503 }))
      .mockResolvedValue(Response.json(USER_RESPONSE));
    vi.stubGlobal("fetch", fetchSpy);
    cookieState.value = { name: "access_token", value: "token" };

    const { getServerSideUser } = await loadFreshServerAuth();

    const failing = getServerSideUser();
    await vi.advanceTimersByTimeAsync(200);
    await expect(failing).resolves.toEqual({ tag: "gateway_unavailable" });
    expect(fetchSpy).toHaveBeenCalledTimes(2);

    // Still inside the TTL: fast failure, no extra network call.
    await expect(getServerSideUser()).resolves.toEqual({
      tag: "gateway_unavailable",
    });
    expect(fetchSpy).toHaveBeenCalledTimes(2);

    // One TTL later the gateway is reachable again.
    await vi.advanceTimersByTimeAsync(3_100);
    await expect(getServerSideUser()).resolves.toEqual({
      tag: "authenticated",
      user: { ...USER_RESPONSE, needs_setup: false },
    });
    expect(fetchSpy).toHaveBeenCalledTimes(3);
  });

  test("opens the circuit after three consecutive failures", async () => {
    vi.useFakeTimers();
    const fetchSpy = vi.fn(async () => {
      throw new Error("ECONNREFUSED");
    });
    vi.stubGlobal("fetch", fetchSpy);
    cookieState.value = { name: "access_token", value: "token" };

    const { getServerSideUser } = await loadFreshServerAuth();

    async function failingRequest() {
      const pending = getServerSideUser();
      await vi.advanceTimersByTimeAsync(200); // retry backoff
      return await pending;
    }

    await expect(failingRequest()).resolves.toEqual({
      tag: "gateway_unavailable",
    });
    await vi.advanceTimersByTimeAsync(3_100); // negative cache expires
    await expect(failingRequest()).resolves.toEqual({
      tag: "gateway_unavailable",
    });
    await vi.advanceTimersByTimeAsync(3_100);
    await expect(failingRequest()).resolves.toEqual({
      tag: "gateway_unavailable",
    });
    expect(fetchSpy).toHaveBeenCalledTimes(6);

    // Circuit open: immediate failure without touching the network.
    await expect(getServerSideUser()).resolves.toEqual({
      tag: "gateway_unavailable",
    });
    expect(fetchSpy).toHaveBeenCalledTimes(6);

    // Cooldown elapses, so the next request probes the gateway again.
    await vi.advanceTimersByTimeAsync(5_100);
    await expect(failingRequest()).resolves.toEqual({
      tag: "gateway_unavailable",
    });
    expect(fetchSpy).toHaveBeenCalledTimes(8);
  });
});
