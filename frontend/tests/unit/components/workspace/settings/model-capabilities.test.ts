import { describe, expect, it } from "vitest";

import {
  MODEL_FORM_DEFAULTS,
  modelFormFromModel,
  PROVIDER_SUPPORTS_THINKING,
} from "@/components/workspace/settings/model-capabilities";
import type { CustomModel } from "@/core/models/config-api";

function customModel(overrides: Partial<CustomModel> = {}): CustomModel {
  return {
    id: "model-1",
    user_id: "user-1",
    name: "yumcode-pro",
    display_name: null,
    provider: "gaia",
    model: "yumcode-pro",
    base_url: null,
    enabled: true,
    supports_thinking: false,
    supports_reasoning_effort: false,
    supports_vision: false,
    thinking_protocol: "none",
    has_api_key: false,
    api_key_last_four: null,
    created_at: null,
    updated_at: null,
    ...overrides,
  };
}

describe("model capability defaults", () => {
  it("starts a new model with the capability of the default provider", () => {
    // The default provider (gaia) can carry a thinking switch; the vision
    // capability mirrors the persistence default and stays off.
    expect(MODEL_FORM_DEFAULTS.supportsThinking).toBe(PROVIDER_SUPPORTS_THINKING.gaia);
    expect(MODEL_FORM_DEFAULTS.supportsVision).toBe(false);
  });

  it("maps a stored model onto the form", () => {
    const form = modelFormFromModel(customModel({ supports_thinking: true, supports_vision: true }));

    expect(form.supportsThinking).toBe(true);
    expect(form.supportsVision).toBe(true);
  });

  it("treats a missing capability flag as unsupported", () => {
    const model = customModel();
    const withoutFlags = { ...model, supports_thinking: undefined, supports_vision: undefined } as unknown as CustomModel;

    const form = modelFormFromModel(withoutFlags);

    expect(form.supportsThinking).toBe(false);
    expect(form.supportsVision).toBe(false);
  });

  it("derives the thinking capability from the provider", () => {
    expect(PROVIDER_SUPPORTS_THINKING.anthropic).toBe(false);
    expect(PROVIDER_SUPPORTS_THINKING.openai).toBe(true);
  });
});
