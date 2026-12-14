import { describe, expect, it } from "vitest";

import {
  canSendThinkingParams,
  getThinkingHint,
  getThinkingToggleState,
} from "@/components/workspace/settings/model-capabilities";

describe("thinking toggle state", () => {
  it("is always visible and never disabled for every provider/protocol combination", () => {
    const providers = ["gaia", "openai", "anthropic"] as const;
    const protocols = ["none", "qwen"] as const;

    for (const provider of providers) {
      for (const protocol of protocols) {
        expect(getThinkingToggleState(provider, protocol)).toEqual({
          visible: true,
          disabled: false,
          canSendParams: canSendThinkingParams(provider, protocol),
        });
      }
    }
  });

  it("keeps the toggle operable for legacy models saved with thinking off", () => {
    expect(getThinkingToggleState("gaia", "none")).toEqual({
      visible: true,
      disabled: false,
      canSendParams: false,
    });
  });

  it("explains why thinking params will not be sent", () => {
    expect(getThinkingHint("gaia", "none")).toBe("protocol");
    expect(getThinkingHint("anthropic", "qwen")).toBe("provider");
    expect(getThinkingHint("gaia", "qwen")).toBeNull();
  });
});
