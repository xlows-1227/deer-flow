import { expect, test } from "vitest";

import {
  applyRenderableLengthCap,
  MAX_RENDERABLE_CONTENT_LENGTH,
} from "@/components/workspace/messages/markdown-length-cap";

test("short content is returned unchanged", () => {
  const text = "hello";
  expect(applyRenderableLengthCap(text)).toBe(text);
});

test("long content is truncated with a notice", () => {
  const text = "x".repeat(MAX_RENDERABLE_CONTENT_LENGTH + 100);
  const capped = applyRenderableLengthCap(text);

  expect(capped.startsWith("x".repeat(MAX_RENDERABLE_CONTENT_LENGTH))).toBe(true);
  expect(capped).toContain("已截断显示");
  expect(capped.length).toBeGreaterThan(MAX_RENDERABLE_CONTENT_LENGTH);
});
