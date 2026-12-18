/**
 * Run `build` or `dev` with `SKIP_ENV_VALIDATION` to skip env validation. This is especially useful
 * for Docker builds.
 */
import "./src/env.js";

function getInternalServiceURL(envKey, fallbackURL) {
  const configured = process.env[envKey]?.trim();
  return configured && configured.length > 0
    ? configured.replace(/\/+$/, "")
    : fallbackURL;
}
import nextra from "nextra";

const withNextra = nextra({
  // Shiki's full language bundle makes the first Nextra route compile
  // disproportionately slow in development. Keep production highlighting
  // while letting the dev server compile docs and blog routes quickly.
  codeHighlight: process.env.NODE_ENV !== "development",
});

const isDev = process.env.NODE_ENV === "development";

function envOrigin(envKey) {
  const value = process.env[envKey]?.trim();
  if (!value) return null;
  try {
    return new URL(value).origin;
  } catch {
    return null;
  }
}

/**
 * Defense in depth for rendered markdown. The primary fix is dropping
 * `rehype-raw` (see src/core/streamdown/plugins.ts); CSP additionally blocks
 * plugin/object embedding and keeps scripts limited to same-origin bundles.
 *
 * `script-src` keeps `'unsafe-inline'` because the App Router emits inline
 * bootstrap scripts and this config sets no nonce. Dev additionally needs
 * `'unsafe-eval'` (webpack eval devtool) and the HMR websocket.
 */
function buildContentSecurityPolicy() {
  const scriptSources = ["'self'", "'unsafe-inline'"];
  const connectSources = [
    "'self'",
    "https:",
    "wss:",
    // Backends may be configured on another origin instead of `/api` rewrites.
    envOrigin("NEXT_PUBLIC_BACKEND_BASE_URL"),
    envOrigin("NEXT_PUBLIC_LANGGRAPH_BASE_URL"),
    envOrigin("DEER_FLOW_INTERNAL_GATEWAY_BASE_URL"),
  ].filter(Boolean);
  const imageSources = ["'self'", "data:", "blob:", "https:"];

  if (isDev) {
    scriptSources.push("'unsafe-eval'");
    connectSources.push("ws:", "http:");
    imageSources.push("http:");
  }

  return [
    "default-src 'self'",
    `script-src ${scriptSources.join(" ")}`,
    // Tailwind and Next inject inline <style> tags.
    "style-src 'self' 'unsafe-inline'",
    `img-src ${imageSources.join(" ")}`,
    "font-src 'self' data:",
    "media-src 'self' blob: data:",
    `connect-src ${connectSources.join(" ")}`,
    // HTML previews are srcdoc/blob documents created by the app itself.
    "frame-src 'self' blob: data: about:",
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'self'",
  ].join("; ");
}

/** @type {import("next").NextConfig} */
const config = {
  // Pin the workspace root so Next.js doesn't pick up stray lockfiles
  // outside the repo (e.g. ~/pnpm-lock.yaml), which bloats file tracing.
  outputFileTracingRoot: import.meta.dirname,
  distDir: process.env.NEXT_DIST_DIR ?? ".next",
  // Keep Turbopack (dev:turbo) from watching parent directories on macOS.
  turbopack: {
    root: import.meta.dirname,
  },
  output:
    process.env.NEXT_CONFIG_BUILD_OUTPUT === "standalone"
      ? "standalone"
      : undefined,
  i18n: {
    locales: ["en", "zh"],
    defaultLocale: "en",
  },
  devIndicators: false,
  experimental: {
    // API rewrites proxy multipart uploads to Gateway. Next buffers proxied
    // request bodies and silently truncates anything above this limit (10MB
    // by default), so keep it high enough for real uploads. This key is only
    // honored inside `experimental` — see the assertion below.
    proxyClientMaxBodySize: "100mb",
  },
  webpack: (config, { dev }) => {
    if (dev) {
      // Docker dev compiles routes on demand and can exceed the default
      // webpack chunk load timeout before the first chunk is ready.
      config.output ??= {};
      config.output.chunkLoadTimeout = 600_000;
    }
    return config;
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          {
            key: "Content-Security-Policy",
            value: buildContentSecurityPolicy(),
          },
        ],
      },
    ];
  },
  async rewrites() {
    const rewrites = [];
    const gatewayURL = getInternalServiceURL(
      "DEER_FLOW_INTERNAL_GATEWAY_BASE_URL",
      "http://127.0.0.1:8001",
    );

    if (!process.env.NEXT_PUBLIC_LANGGRAPH_BASE_URL) {
      rewrites.push({
        source: "/api/langgraph",
        destination: `${gatewayURL}/api`,
      });
      rewrites.push({
        source: "/api/langgraph/:path*",
        destination: `${gatewayURL}/api/:path*`,
      });
    }

    if (!process.env.NEXT_PUBLIC_BACKEND_BASE_URL) {
      rewrites.push({
        source: "/api/agents",
        destination: `${gatewayURL}/api/agents`,
      });
      rewrites.push({
        source: "/api/agents/:path*",
        destination: `${gatewayURL}/api/agents/:path*`,
      });
      rewrites.push({
        source: "/api/skills",
        destination: `${gatewayURL}/api/skills`,
      });
      rewrites.push({
        source: "/api/skills/:path*",
        destination: `${gatewayURL}/api/skills/:path*`,
      });

      // Catch-all for remaining gateway API routes (models, threads, memory,
      // mcp, artifacts, uploads, suggestions, runs, etc.) that don't have
      // their own NEXT_PUBLIC_* env var toggle.
      //
      // NOTE: this must come AFTER the /api/langgraph rewrite above so that
      // LangGraph-compatible routes keep their public prefix while Gateway
      // receives its native /api/* paths.
      rewrites.push({
        source: "/api/:path*",
        destination: `${gatewayURL}/api/:path*`,
      });
    }

    return rewrites;
  },
};

// Next silently ignores unknown top-level config keys. Mis-nesting
// `proxyClientMaxBodySize` therefore re-caps every proxied upload at the 10MB
// default and truncates the body instead of returning an error, so fail the
// build when the option drifts. `tests/unit/next-config.test.ts` additionally
// checks that this Next.js version still recognizes the key under
// `experimental` (it is renamed across major releases).
function assertProxyClientBodySize(nextConfig) {
  if (nextConfig.proxyClientMaxBodySize !== undefined) {
    throw new Error(
      "next.config.js: `proxyClientMaxBodySize` must be nested under `experimental`, not at the top level.",
    );
  }

  if (nextConfig.experimental?.proxyClientMaxBodySize === undefined) {
    throw new Error(
      "next.config.js: `experimental.proxyClientMaxBodySize` is missing; proxied uploads would be truncated at the 10MB default.",
    );
  }
}

assertProxyClientBodySize(config);

export default withNextra(config);
