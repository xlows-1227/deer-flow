import { MASKED_API_KEY, type CustomModel, type ModelProvider } from "@/core/models/config-api";

/**
 * Capability defaults of the model settings form.
 *
 * The persistence layer defaults both capability flags to `false`, so a stored
 * model without the flags must not claim them in the UI either.  A *new*
 * model starts from the capability its provider supports, which is why the
 * thinking switch follows the provider table.
 */

export const GAIA_DEFAULTS = {
  name: "yumcode-pro",
  model: "yumcode-pro",
  baseUrl: "http://api.llm.prd.yumc.local/v1",
} as const;

export const DEFAULT_BASE_URLS: Record<ModelProvider, string> = {
  gaia: GAIA_DEFAULTS.baseUrl,
  openai: "https://api.openai.com/v1",
  anthropic: "https://api.anthropic.com",
};

/**
 * Mirrors the backend: only the ChatOpenAI-compatible providers can carry a
 * thinking switch, so switching the provider re-derives the flag instead of
 * keeping a value the provider cannot honour.
 */
export const PROVIDER_SUPPORTS_THINKING: Record<ModelProvider, boolean> = {
  gaia: true,
  openai: true,
  anthropic: false,
};

export type ModelForm = {
  id: string | null;
  name: string;
  provider: ModelProvider;
  model: string;
  baseUrl: string;
  apiKey: string;
  hasStoredKey: boolean;
  enabled: boolean;
  supportsThinking: boolean;
  supportsVision: boolean;
};

export const MODEL_FORM_DEFAULTS: ModelForm = {
  id: null,
  name: GAIA_DEFAULTS.name,
  provider: "gaia",
  model: GAIA_DEFAULTS.model,
  baseUrl: GAIA_DEFAULTS.baseUrl,
  apiKey: "",
  hasStoredKey: false,
  enabled: true,
  // The default provider decides the thinking capability; the vision
  // capability mirrors the persistence default (off).
  supportsThinking: PROVIDER_SUPPORTS_THINKING.gaia,
  supportsVision: false,
};

export function modelFormFromModel(model: CustomModel): ModelForm {
  return {
    id: model.id,
    name: model.name,
    provider: model.provider,
    model: model.model,
    baseUrl: model.base_url ?? DEFAULT_BASE_URLS[model.provider],
    apiKey: model.has_api_key ? MASKED_API_KEY : "",
    hasStoredKey: model.has_api_key,
    enabled: model.enabled,
    supportsThinking: model.supports_thinking ?? false,
    supportsVision: model.supports_vision ?? false,
  };
}
