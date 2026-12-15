import { describe, expect, test } from "vitest";

import nextConfigModule from "../../next.config.js";

const config = nextConfigModule as unknown as {
  proxyClientMaxBodySize?: unknown;
  experimental?: { proxyClientMaxBodySize?: unknown };
};

describe("next.config.js proxy body size limit", () => {
  test("keeps proxyClientMaxBodySize nested under experimental", () => {
    expect(config.proxyClientMaxBodySize).toBeUndefined();
    expect(config.experimental?.proxyClientMaxBodySize).toBe("100mb");
  });

  test("the configured key is still recognized by this Next.js version", async () => {
    // Next only honors the option if this exact key exists in its schema. A
    // major-version rename would otherwise silently restore the 10MB cap.
    const { experimentalSchema } = (await import(
      "next/dist/server/config-schema.js"
    )) as {
      experimentalSchema: Record<
        string,
        { safeParse: (value: unknown) => { success: boolean } } | undefined
      >;
    };

    const schema = experimentalSchema.proxyClientMaxBodySize;
    expect(
      schema,
      "Next.js no longer recognizes experimental.proxyClientMaxBodySize; port the setting to the new key instead of truncating uploads silently.",
    ).toBeDefined();
    expect(
      schema?.safeParse(config.experimental?.proxyClientMaxBodySize).success,
    ).toBe(true);
  });
});
