import { describe, expect, it } from "vitest";

import {
  getResolvedMode,
  isModeDegraded,
} from "@/components/workspace/mode-selection";

describe("getResolvedMode", () => {
  it("preserves an explicit thinking/pro/ultra choice when thinking is unsupported", () => {
    expect(getResolvedMode("thinking", false)).toBe("thinking");
    expect(getResolvedMode("pro", false)).toBe("pro");
    expect(getResolvedMode("ultra", false)).toBe("ultra");
  });

  it("defaults to flash when no mode is chosen and thinking is unsupported", () => {
    expect(getResolvedMode(undefined, false)).toBe("flash");
  });

  it("defaults to thinking when no mode is chosen and thinking is supported", () => {
    expect(getResolvedMode(undefined, true)).toBe("thinking");
  });
});

describe("isModeDegraded", () => {
  it("returns true for thinking modes when params will not be sent", () => {
    expect(isModeDegraded("thinking", false)).toBe(true);
    expect(isModeDegraded("pro", false)).toBe(true);
    expect(isModeDegraded("ultra", false)).toBe(true);
  });

  it("returns false for flash mode", () => {
    expect(isModeDegraded("flash", false)).toBe(false);
  });

  it("returns false when thinking params will be sent", () => {
    expect(isModeDegraded("pro", true)).toBe(false);
  });
});
