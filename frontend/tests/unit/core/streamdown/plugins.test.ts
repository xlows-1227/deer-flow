import rehypeRaw from "rehype-raw";
import { expect, test } from "vitest";

import {
  reasoningPlugins,
  untrustedMarkdownPlugins,
} from "@/core/streamdown/plugins";

test("untrustedMarkdownPlugins does not parse raw HTML", () => {
  const flat = untrustedMarkdownPlugins.rehypePlugins?.flat();
  expect(flat).not.toContain(rehypeRaw);
});

test("reasoningPlugins does not include rehypeRaw", () => {
  const flat = reasoningPlugins.rehypePlugins?.flat();
  expect(flat).not.toContain(rehypeRaw);
});
