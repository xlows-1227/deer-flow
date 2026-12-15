import { cookies } from "next/headers";

import { isStaticWebsiteOnly } from "../static-mode";

import { getGatewayConfig } from "./gateway-config";
import {
  fetchAuthGateway,
  isAuthGatewayFastFailing,
} from "./ssr-auth-gateway";
import { STATIC_WEBSITE_USER } from "./static-user";
import { type AuthResult, userSchema } from "./types";

/**
 * Fetch the authenticated user from the gateway using the request's cookies.
 * Returns a tagged AuthResult — callers use exhaustive switch, no try/catch.
 */
export async function getServerSideUser(): Promise<AuthResult> {
  if (isStaticWebsiteOnly()) {
    return {
      tag: "authenticated",
      user: STATIC_WEBSITE_USER,
    };
  }

  if (process.env.DEER_FLOW_AUTH_DISABLED === "1") {
    return {
      tag: "authenticated",
      user: {
        id: "e2e-user",
        email: "e2e@test.local",
        system_role: "admin",
        needs_setup: false,
      },
    };
  }

  const cookieStore = await cookies();
  const sessionCookie = cookieStore.get("access_token");

  let internalGatewayUrl: string;
  try {
    internalGatewayUrl = getGatewayConfig().internalGatewayUrl;
  } catch (err) {
    return { tag: "config_error", message: String(err) };
  }

  if (!sessionCookie) {
    // No session — check whether the system has been initialised yet.
    // Without a session a fast-failing gateway is indistinguishable from a
    // fresh install, so keep the existing unauthenticated fallback.
    if (isAuthGatewayFastFailing()) {
      return { tag: "unauthenticated" };
    }
    const setup = await fetchAuthGateway(
      `${internalGatewayUrl}/api/v1/auth/setup-status`,
    );
    if (setup.kind === "response" && setup.response.ok) {
      const setupData = (await setup.response.json().catch(() => null)) as {
        needs_setup?: boolean;
      } | null;
      if (setupData?.needs_setup) {
        return { tag: "system_setup_required" };
      }
    }
    return { tag: "unauthenticated" };
  }

  // Short-circuit while the gateway is known to be down instead of paying the
  // timeout on every render of a force-dynamic page.
  if (isAuthGatewayFastFailing()) {
    return { tag: "gateway_unavailable" };
  }

  const gateway = await fetchAuthGateway(
    `${internalGatewayUrl}/api/v1/auth/me`,
    {
      headers: { Cookie: `access_token=${sessionCookie.value}` },
    },
  );

  if (gateway.kind === "unreachable") {
    if (gateway.status !== undefined) {
      console.error(`[SSR auth] /api/v1/auth/me responded ${gateway.status}`);
    } else {
      console.error("[SSR auth] Failed to reach gateway:", gateway.error);
    }
    return { tag: "gateway_unavailable" };
  }

  const res = gateway.response;

  if (res.ok) {
    const parsed = userSchema.safeParse(await res.json());
    if (!parsed.success) {
      console.error("[SSR auth] Malformed /auth/me response:", parsed.error);
      return { tag: "gateway_unavailable" };
    }
    if (parsed.data.needs_setup) {
      return { tag: "needs_setup", user: parsed.data };
    }
    return { tag: "authenticated", user: parsed.data };
  }
  if (res.status === 401 || res.status === 403) {
    // Never cached: a logout must be visible on the next request.
    return { tag: "unauthenticated" };
  }
  console.error(`[SSR auth] /api/v1/auth/me responded ${res.status}`);
  return { tag: "gateway_unavailable" };
}
