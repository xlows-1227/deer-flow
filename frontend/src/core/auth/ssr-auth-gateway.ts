/**
 * Small resilience layer for SSR auth calls into the gateway.
 *
 * A hung or restarting gateway used to cost every render the full 5s timeout.
 * Requests now abort after ~1.5s, retry once with a tiny backoff, and share a
 * short negative cache plus a minimal circuit breaker.
 *
 * Only "unreachable / 5xx" outcomes are cached. Any real HTTP answer (200,
 * 401, 403, 404, ...) clears the cache, so logging out takes effect on the
 * very next request instead of being masked as "gateway unavailable".
 */

export const SSR_AUTH_TIMEOUT_MS = 1_500;
const SSR_AUTH_RETRY_DELAY_MS = 150;
const NEGATIVE_CACHE_TTL_MS = 3_000;
const CIRCUIT_FAILURE_THRESHOLD = 3;
const CIRCUIT_OPEN_MS = 5_000;

let consecutiveFailures = 0;
let fastFailUntil = 0;

/** True while a recent failure (or an open circuit) should skip the fetch. */
export function isAuthGatewayFastFailing(): boolean {
  return Date.now() < fastFailUntil;
}

function recordReachable(): void {
  consecutiveFailures = 0;
  fastFailUntil = 0;
}

function recordUnreachable(): void {
  consecutiveFailures += 1;
  fastFailUntil = Date.now() + NEGATIVE_CACHE_TTL_MS;
  if (consecutiveFailures >= CIRCUIT_FAILURE_THRESHOLD) {
    consecutiveFailures = 0;
    fastFailUntil = Date.now() + CIRCUIT_OPEN_MS;
  }
}

export type AuthGatewayResult =
  | { kind: "response"; response: Response }
  | { kind: "unreachable"; status?: number; error?: unknown };

/**
 * GET an auth endpoint with a ~1.5s timeout and one retry.
 * 5xx responses are treated as unreachable (they are not a definitive answer
 * about the session); everything below 500 is returned to the caller as-is.
 */
export async function fetchAuthGateway(
  url: string,
  init: RequestInit = {},
): Promise<AuthGatewayResult> {
  let lastStatus: number | undefined;
  let lastError: unknown;

  for (let attempt = 0; attempt < 2; attempt += 1) {
    if (attempt > 0) {
      await new Promise((resolve) =>
        setTimeout(resolve, SSR_AUTH_RETRY_DELAY_MS),
      );
    }

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), SSR_AUTH_TIMEOUT_MS);
    try {
      const response = await fetch(url, {
        ...init,
        cache: "no-store",
        signal: controller.signal,
      });

      if (response.status < 500) {
        recordReachable();
        return { kind: "response", response };
      }

      lastStatus = response.status;
      await response.body?.cancel().catch(() => undefined);
    } catch (error) {
      lastError = error;
    } finally {
      clearTimeout(timer);
    }
  }

  recordUnreachable();
  return { kind: "unreachable", status: lastStatus, error: lastError };
}
