import type { ModelProvider, ThinkingProtocol } from "@/core/models/config-api";

export type ThinkingToggleState = {
  visible: boolean;
  disabled: boolean;
  canSendParams: boolean;
};

export function canSendThinkingParams(
  provider: ModelProvider,
  protocol: ThinkingProtocol,
): boolean {
  return (provider === "gaia" || provider === "openai") && protocol !== "none";
}

/**
 * The thinking switch is always visible and always operable. Whether the
 * provider/protocol can actually send thinking parameters is surfaced as a
 * hint, never by hiding or disabling the switch.
 */
export function getThinkingToggleState(
  provider: ModelProvider,
  protocol: ThinkingProtocol,
): ThinkingToggleState {
  return {
    visible: true,
    disabled: false,
    canSendParams: canSendThinkingParams(provider, protocol),
  };
}

export function getThinkingHint(
  provider: ModelProvider,
  protocol: ThinkingProtocol,
): "provider" | "protocol" | null {
  if (canSendThinkingParams(provider, protocol)) {
    return null;
  }
  return provider === "gaia" || provider === "openai" ? "protocol" : "provider";
}
